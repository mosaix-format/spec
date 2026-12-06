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

    def neighbours(self, start: str, depth: int = 1, via: list[str] | None = None,
                   types: list[str] | None = None, limit: int = 200,
                   include_superseded: bool = False) -> dict:
        """What is reachable from a note or an entity within `depth` hops (1–3, RFC 0002 §4).

        Edges: `relations` (typed), `mentions` (a note names an entity) and `links` (a note links a
        note). A name that is a note (by path, file name, id or unique title) stands for that note,
        so an entity named like a note and the note are one node. `types` keeps only
        those relation types. Each result carries the shortest path that reached it."""
        if not 1 <= int(depth) <= 3:
            raise QueryError("depth must be 1, 2 or 3")
        via_set = set(via or (["relations"] if types else ["relations", "mentions", "links"]))
        bad = via_set - {"relations", "mentions", "links"}
        if bad:
            raise QueryError(f"unknown edge kind(s) {sorted(bad)}; allowed: relations, mentions, links")
        want_types = {t.strip().lower() for t in types} if types else None
        live = {r.path: r for r in self.data if include_superseded or not r.superseded}
        names: dict[str, str] = {}
        adj: dict[tuple, list[tuple]] = {}

        by_title: dict[str, list[str]] = {}
        for p_, r_ in live.items():
            by_title.setdefault(norm_name(r_.title), []).append(p_)

        def node_for(name: str) -> tuple:
            """A name that is a note (path, file name, id, or a title no other note shares) is that
            note; any other name is an entity."""
            rel = self.data.resolve(name)
            if rel not in live:
                cands = by_title.get(norm_name(name), [])
                rel = cands[0] if len(cands) == 1 else None
            if rel is not None:
                return ("note", rel)
            k = norm_name(name)
            names.setdefault(k, name)
            return ("entity", k)

        def edge(a: tuple, b: tuple, label: str, note: str) -> None:
            adj.setdefault(a, []).append((b, label, "out", note))
            adj.setdefault(b, []).append((a, label, "in", note))

        for r in live.values():
            me = ("note", r.path)
            if "mentions" in via_set:
                for e in r.entities:
                    n_ = node_for(e.name)
                    if n_ != me:
                        edge(me, n_, "mentions", r.path)
            if "links" in via_set:
                for d in r.links:
                    if d in live and d != r.path:
                        edge(me, ("note", d), "links", r.path)
            if "relations" in via_set:
                for x in r.relations:
                    if want_types and x.type not in want_types:
                        continue
                    a = me if x.note_level else node_for(x.from_)
                    b = node_for(x.to)
                    if a != b:
                        edge(a, b, x.type, r.path)
        origin = node_for(start)
        if origin[0] == "entity" and origin not in adj:
            raise KeyError(f"no note or entity named {start!r}")

        def label(n: tuple) -> str:
            return live[n[1]].title if n[0] == "note" else names[n[1]]

        seen = {origin: []}
        frontier = [origin]
        for d in range(1, int(depth) + 1):
            nxt = []
            for n in frontier:
                for m, lab, direction, note in adj.get(n, []):
                    if m in seen:
                        continue
                    step = {"from": label(n), "edge": lab, "dir": direction, "to": label(m), "note": note}
                    seen[m] = seen[n] + [step]
                    nxt.append(m)
            frontier = nxt
        results = []
        for n, path in seen.items():
            if n == origin:
                continue
            row = {"kind": n[0], "name": label(n), "depth": len(path), "path": path}
            if n[0] == "note":
                row["note"] = n[1]
            results.append(row)
        results.sort(key=lambda x: (x["depth"], x["kind"], x["name"].casefold()))
        return {"start": {"kind": origin[0], "name": label(origin)}, "total": len(results),
                "results": results[:limit]}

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

    def dossier_members(self, path: str) -> dict:
        """The members a dossier's criterion selects now, against those it stores (§6.1).

        `computed`: notes matching `criterion.filters` (the dossier itself and superseded notes
        left out), as note names. `missing`: computed but not in `members`. `extra`: in `members`
        but no longer matching. `added` and `excluded` are a person's choices and are reported,
        never changed."""
        rel = self.data.resolve(path)
        if rel is None:
            raise KeyError(f"note not found: {path!r}")
        query = self.dossier_query(rel)
        if not query:
            raise QueryError(f"{rel}: the criterion has no filters, so its members cannot be computed")
        fm = self.data.records[rel].frontmatter
        names = lambda k: [str(x).strip() for x in (fm.get(k) or []) if str(x).strip()] \
            if isinstance(fm.get(k), list) else ([str(fm[k]).strip()] if fm.get(k) else [])
        computed = [r.stem for r in self.records(query) if r.path != rel]
        stored = names("members")
        return {"dossier": rel, "query": query, "computed": computed, "stored": stored,
                "missing": [x for x in computed if x not in stored],
                "extra": [x for x in stored if x not in computed],
                "added": names("added"), "excluded": names("excluded")}
