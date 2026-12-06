"""The index (RFC 0002 §5): `.mosaix/index.sqlite`, a disposable cache of the vault.

Delete it and nothing is lost: the Markdown files are the only source of truth. The index keeps

- per file: size, mtime and sha1, the parsed frontmatter and the body, so a refresh re-reads only
  the files that changed;
- the §2 relations as tables (`notes`, `tags`, `keywords`, `fields`, `entities`, `relations`,
  `links`), rebuilt from the cached parse at each refresh, for SQL;
- an FTS5 table over title, summary, keywords and body, for ranked text search.

Filters are still evaluated on the records (`filter.py`): the index changes how fast the vault is
loaded, never which notes a query returns.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from .model import VaultData, norm_name, note_files, read_file

SCHEMA_VERSION = "1"
INDEX_DIR = ".mosaix"
INDEX_FILE = "index.sqlite"

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER, sha1 TEXT,
  is_meta INTEGER, fm_json TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS notes (
  path TEXT PRIMARY KEY, id TEXT, title TEXT, type TEXT, status TEXT, updated TEXT, as_of TEXT,
  origin TEXT, question TEXT, summary TEXT, rev TEXT, rev_ok INTEGER, superseded INTEGER,
  is_meta INTEGER, is_dossier INTEGER, folder TEXT, frontmatter TEXT);
CREATE TABLE IF NOT EXISTS tags (note TEXT, tag TEXT);
CREATE TABLE IF NOT EXISTS keywords (note TEXT, keyword TEXT);
CREATE TABLE IF NOT EXISTS fields (note TEXT, key TEXT, value TEXT);
CREATE TABLE IF NOT EXISTS entities (note TEXT, name TEXT, name_key TEXT, type TEXT);
CREATE TABLE IF NOT EXISTS relations (
  note TEXT, "from" TEXT, type TEXT, "to" TEXT, from_type TEXT, to_type TEXT, to_note TEXT, note_level INTEGER);
CREATE TABLE IF NOT EXISTS links (src TEXT, dst TEXT);
CREATE INDEX IF NOT EXISTS ix_tags ON tags(tag);
CREATE INDEX IF NOT EXISTS ix_fields ON fields(key, value);
CREATE INDEX IF NOT EXISTS ix_entities ON entities(name_key);
CREATE INDEX IF NOT EXISTS ix_relations ON relations(type);
CREATE INDEX IF NOT EXISTS ix_links ON links(dst);
"""
_DERIVED = ("notes", "tags", "keywords", "fields", "entities", "relations", "links")


def _fts_available(con: sqlite3.Connection) -> bool:
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5("
                    "path UNINDEXED, title, summary, keywords, body, tokenize='unicode61 remove_diacritics 2')")
        return True
    except sqlite3.OperationalError:
        return False


def _scalar(v) -> str | None:
    if v is None or isinstance(v, (dict, list)):
        return None
    return str(v)


class Index:
    """Open (creating if needed) the index of the vault at `root`."""

    def __init__(self, root: Path | str, path: Path | str | None = None) -> None:
        self.root = Path(root)
        self.path = Path(path) if path else self.root / INDEX_DIR / INDEX_FILE
        self.path.parent.mkdir(parents=True, exist_ok=True)
        gi = self.path.parent / ".gitignore"
        if self.path.parent.name == INDEX_DIR and not gi.exists():
            gi.write_text("# Mosaix index: a cache, rebuilt from the notes (RFC 0002 §5)\n*\n", encoding="utf-8")
        self.con = sqlite3.connect(self.path)
        self.con.execute("PRAGMA journal_mode=WAL")
        ver = None
        try:
            ver = self.con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        except sqlite3.OperationalError:
            pass
        if not ver or ver[0] != SCHEMA_VERSION:
            self._reset()
        self.fts = _fts_available(self.con)
        self.stats = {"read": 0, "unchanged": 0, "removed": 0}

    def _reset(self) -> None:
        for (name,) in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            if not name.startswith("sqlite_") and not name.startswith("notes_fts_"):
                self.con.execute(f'DROP TABLE IF EXISTS "{name}"')
        self.con.executescript(_DDL)
        self.con.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (SCHEMA_VERSION,))
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    # ── refresh ────────────────────────────────────────────────────────────
    def refresh(self, rebuild: bool = False) -> VaultData:
        """Bring the index in line with the files and return the vault's records.

        A file is re-read when its size or mtime changed, and re-parsed only when its sha1 did."""
        if rebuild:
            self._reset()
            self.fts = _fts_available(self.con)
        cached = {row[0]: row[1:] for row in
                  self.con.execute("SELECT path, size, mtime_ns, sha1, is_meta, fm_json, body FROM files")}
        seen: set[str] = set()
        raw: dict[str, tuple] = {}
        stats = {"read": 0, "unchanged": 0, "removed": 0}
        cur = self.con.cursor()
        for p, rel, is_meta in note_files(self.root):
            try:
                st = p.stat()
            except OSError:
                continue
            seen.add(rel)
            c = cached.get(rel)
            if c and c[0] == st.st_size and c[1] == st.st_mtime_ns and bool(c[3]) == is_meta:
                raw[rel] = (json.loads(c[4]) if c[4] else None, c[5], is_meta)
                stats["unchanged"] += 1
                continue
            data = p.read_bytes()
            sha = hashlib.sha1(data).hexdigest()
            if c and c[2] == sha and bool(c[3]) == is_meta:
                raw[rel] = (json.loads(c[4]) if c[4] else None, c[5], is_meta)
                cur.execute("UPDATE files SET size=?, mtime_ns=? WHERE path=?", (st.st_size, st.st_mtime_ns, rel))
                stats["unchanged"] += 1
                continue
            parsed = read_file(p)
            if parsed is None:
                continue
            fm, body = parsed
            raw[rel] = (fm, body, is_meta)
            cur.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?)",
                        (rel, st.st_size, st.st_mtime_ns, sha, int(is_meta),
                         json.dumps(fm, ensure_ascii=False) if fm is not None else None, body))
            stats["read"] += 1
        for rel in set(cached) - seen:
            cur.execute("DELETE FROM files WHERE path=?", (rel,))
            stats["removed"] += 1
        data = VaultData(self.root, raw=raw)
        changed = stats["read"] or stats["removed"] or rebuild or not self._has_rows()
        if changed:
            self._write_derived(cur, data)
        self.con.commit()
        self.stats = stats
        return data

    def _has_rows(self) -> bool:
        return self.con.execute("SELECT count(*) FROM notes").fetchone()[0] > 0 or \
            self.con.execute("SELECT count(*) FROM files").fetchone()[0] == 0

    def _write_derived(self, cur: sqlite3.Cursor, data: VaultData) -> None:
        for t in _DERIVED:
            cur.execute(f"DELETE FROM {t}")
        if self.fts:
            cur.execute("DELETE FROM notes_fts")
        for r in data:
            cur.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                r.path, r.id, r.title, r.type, r.status, r.updated, r.as_of, r.origin, r.question, r.summary,
                r.rev, None if r.rev_ok is None else int(r.rev_ok), int(r.superseded), int(r.is_meta),
                int(r.is_dossier), r.folder, json.dumps(r.frontmatter, ensure_ascii=False, default=str)))
            cur.executemany("INSERT INTO tags VALUES (?,?)", [(r.path, t) for t in r.tags])
            cur.executemany("INSERT INTO keywords VALUES (?,?)", [(r.path, k) for k in r.keywords])
            rows = []
            for k, v in r.frontmatter.items():
                for x in (v if isinstance(v, list) else [v]):
                    sv = _scalar(x)
                    if sv is not None:
                        rows.append((r.path, k, sv))
            cur.executemany("INSERT INTO fields VALUES (?,?,?)", rows)
            cur.executemany("INSERT INTO entities VALUES (?,?,?,?)",
                            [(r.path, e.name, norm_name(e.name), e.type) for e in r.entities])
            cur.executemany("INSERT INTO relations VALUES (?,?,?,?,?,?,?,?)",
                            [(r.path, x.from_, x.type, x.to, x.from_type, x.to_type, data.resolve(x.to),
                              int(x.note_level)) for x in r.relations])
            cur.executemany("INSERT INTO links VALUES (?,?)", [(r.path, d) for d in r.links])
            if self.fts:
                cur.execute("INSERT INTO notes_fts VALUES (?,?,?,?,?)",
                            (r.path, r.title, r.summary or "", " ".join(r.keywords), r.body))

    # ── reading ────────────────────────────────────────────────────────────
    def sql(self, statement: str, params: tuple | dict = ()) -> list[dict]:
        """Run a read-only SQL statement on the index. Writes are refused by SQLite itself."""
        ro = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        try:
            ro.execute("PRAGMA query_only = ON")
            cur = ro.execute(statement, params)
            cols = [d[0] for d in cur.description or []]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        finally:
            ro.close()

    def search(self, text: str, limit: int = 20) -> list[tuple[str, float]]:
        """Ranked full-text search (BM25, title and summary weighted up): [(path, score)]."""
        if not self.fts:
            raise RuntimeError("this SQLite build has no FTS5")
        terms = [t.replace('"', '""') for t in text.split() if t.strip()]
        if not terms:
            return []
        match = " ".join(f'"{t}"*' if len(t) > 2 else f'"{t}"' for t in terms)
        rows = self.con.execute(
            "SELECT path, bm25(notes_fts, 0, 4.0, 2.0, 2.0, 1.0) AS s FROM notes_fts WHERE notes_fts MATCH ? "
            "ORDER BY s LIMIT ?", (match, limit)).fetchall()
        return [(p, round(-s, 4)) for p, s in rows]
