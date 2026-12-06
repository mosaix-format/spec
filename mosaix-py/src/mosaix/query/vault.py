"""`Vault`: the public entry point of the query engine."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .filter import QueryError, canonical, matches, run
from .model import Record, VaultData, norm_name
from .syntax import parse


def _sort_key(value: Any):
    if value is None or value == "" or value == []:
        return (1, "")
    if isinstance(value, list):
        value = value[0] if value else ""
    return (0, str(value).casefold())


class Vault:
    """A vault read as a database. Notes are never written.

    `index=True` keeps a cache in `<vault>/.mosaix/index.sqlite` (or at the path given): a refresh
    then re-reads only changed files, and `sql()` / `search()` become available. Without it the
    vault is read from disk; queries return the same notes either way.
    """

    def __init__(self, root: Path | str, index: bool | str | Path = False) -> None:
        self.root = Path(root)
        if not self.root.is_dir():
            raise FileNotFoundError(f"not a vault directory: {self.root}")
        self.index = None
        if index:
            from .index import Index
            self.index = Index(self.root, None if index is True else index)
        self.refresh()

    def refresh(self, rebuild: bool = False) -> None:
        """Re-read the vault (with an index: only the files that changed)."""
        self.data = self.index.refresh(rebuild=rebuild) if self.index else VaultData(self.root)

    def close(self) -> None:
        if self.index:
            self.index.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _need_index(self, what: str):
        if not self.index:
            raise QueryError(f"{what} needs the index: Vault(path, index=True)")
        return self.index

    def sql(self, statement: str, params: tuple | dict = ()) -> list[dict]:
        """Read-only SQL on the index tables (notes, tags, keywords, fields, entities, relations,
        links, notes_fts). A power tool: the table layout is not part of the format."""
        return self._need_index("sql()").sql(statement, params)

    def search(self, text: str, query: dict | str | None = None, *, limit: int = 20,
               fields: list[str] | None = None) -> list[dict]:
        """Ranked full-text search (FTS5, BM25), optionally inside the notes a query selects."""
        ix = self._need_index("search()")
        allowed = None
        if query:
            allowed = {r.path for r in self.records(query)}
        elif not (isinstance(query, dict) and query.get("include_superseded")):
            allowed = {r.path for r in self.records({})}
        out = []
        for path, score in ix.search(text, limit=max(limit * 5, 100)):
            if allowed is not None and path not in allowed:
                continue
            row = self.data.records[path].row(fields)
            row["score"] = score
            out.append(row)
            if len(out) >= limit:
                break
        return out

    def __len__(self) -> int:
        return len(self.data)

    # ── records ────────────────────────────────────────────────────────────
    def records(self, query: dict | str | None = None) -> list[Record]:
        """The matching records. `query` is the JSON filter (a dict) or the one-line syntax."""
        q = parse(query) if isinstance(query, str) else query
        return run(self.data, q)

    def query(self, query: dict | str | None = None, *, fields: list[str] | None = None,
              order_by: str | None = None, limit: int | None = None) -> list[dict]:
        """Matching notes as rows: `path`, `title` and the requested `fields`.

        `order_by` is a column, `-column` for descending (missing values last); default path.
        """
        recs = self.records(query)
        if order_by:
            desc = order_by.startswith("-")
            col = order_by.lstrip("-+")
            present = [r for r in recs if r.get(col) not in (None, "", [])]
            missing = [r for r in recs if r.get(col) in (None, "", [])]
            present.sort(key=lambda r: _sort_key(r.get(col)), reverse=desc)
            recs = present + missing
        if limit is not None:
            if limit < 0:
                raise QueryError("limit must be >= 0")
            recs = recs[:limit]
        return [r.row(fields) for r in recs]

    def count(self, query: dict | str | None = None) -> int:
        return len(self.records(query))

    # ── graph ──────────────────────────────────────────────────────────────
    def triples(self, from_: str | None = None, type: str | None = None, to: str | None = None,
                include_superseded: bool = False) -> list[dict]:
        """Relations as (from, type, to, note) rows, matched like `relations` in a query (§4)."""
        out = []
        for r in sorted(self.data, key=lambda r: r.path):
            if r.superseded and not include_superseded:
                continue
            for rel in r.relations:
                if from_ and norm_name(rel.from_) != norm_name(from_):
                    continue
                if to and norm_name(rel.to) != norm_name(to):
                    continue
                if type and rel.type != type.strip().lower():
                    continue
                out.append({"from": rel.from_, "type": rel.type, "to": rel.to,
                            "from_type": rel.from_type, "to_type": rel.to_type, "note": r.path,
                            "to_note": self.data.resolve(rel.to)})
        return out

    def entities(self, type: str | None = None, include_superseded: bool = False) -> list[dict]:
        """Every entity named in the vault, with the notes that name it (identity by name, §2)."""
        acc: dict[str, dict] = {}
        for r in sorted(self.data, key=lambda r: r.path):
            if r.superseded and not include_superseded:
                continue
            for e in r.entities:
                if type and e.type != type.strip().lower():
                    continue
                k = norm_name(e.name)
                row = acc.setdefault(k, {"name": e.name, "types": [], "notes": []})
                if e.type and e.type not in row["types"]:
                    row["types"].append(e.type)
                if r.path not in row["notes"]:
                    row["notes"].append(r.path)
        return sorted(acc.values(), key=lambda x: (-len(x["notes"]), x["name"].casefold()))

    # ── dossiers ───────────────────────────────────────────────────────────
    def dossier_query(self, path: str) -> dict:
        """The query a dossier's `criterion.filters` stands for (RFC 0002 §3, spec §6.1)."""
        rel = self.data.resolve(path)
        if rel is None:
            raise KeyError(f"note not found: {path!r}")
        d = self.data.records[rel].frontmatter.get("dossier")
        if not isinstance(d, dict):
            raise QueryError(f"{rel} is not a dossier")
        crit = d.get("criterion") if isinstance(d.get("criterion"), dict) else {}
        filters = crit.get("filters") if isinstance(crit.get("filters"), dict) else {}
        return canonical(filters)
