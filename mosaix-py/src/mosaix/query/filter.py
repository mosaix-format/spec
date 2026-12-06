"""Filter semantics (RFC 0002 §3): a query is a JSON object; every key present must hold (AND),
values listed inside one key are alternatives (OR). Superseded notes (R7) are left out unless
`include_superseded` is true.

The semantics, not the evaluation strategy, is the contract: this module evaluates by scanning
records, and any index must return the same set.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from .model import Record, VaultData, expand_tag, norm_name

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

QUERY_KEYS = {
    "types", "tags", "folders", "entities", "entity_types", "documents", "relations", "where",
    "links_to", "linked_from", "text", "stale", "include_superseded", "paths",
}
# Italian aliases, as in dossier filters (§6.1)
QUERY_ALIASES = {"tipi": "types", "cartelle": "folders", "entita": "entities", "documenti": "documents"}
OPERATORS = {"=", "!=", "<", "<=", ">", ">=", "in", "exists", "contains"}
DATE_COLUMNS = {"updated", "as_of"}


class QueryError(ValueError):
    """A query that cannot be evaluated: unknown key or operator, wrong value shape."""


def _list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple, set)) else [v]


def canonical(query: dict | None) -> dict:
    """Aliases resolved, unknown keys rejected (a typo must not silently match everything)."""
    out: dict = {}
    for k, v in (query or {}).items():
        key = QUERY_ALIASES.get(k, k)
        if key not in QUERY_KEYS:
            raise QueryError(f"unknown query key {k!r}; allowed: {', '.join(sorted(QUERY_KEYS))}")
        out[key] = v
    if "where" in out and not isinstance(out["where"], dict):
        raise QueryError("'where' must be a map of column → value or {operator: value}")
    for rel in _list(out.get("relations")):
        if not isinstance(rel, dict) or not set(rel) <= {"from", "type", "to"}:
            raise QueryError("'relations' items must be maps with any of from, type, to")
    return out


# ── comparisons ─────────────────────────────────────────────────────────────

def _scalar_eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return str(a).lower() == str(b).lower()
    return str(a).strip().casefold() == str(b).strip().casefold()


def _values(v: Any) -> list:
    return v if isinstance(v, list) else ([] if v is None or v == "" else [v])


def _compare(column: str, actual: Any, op: str, expected: Any) -> bool:
    if op not in OPERATORS:
        raise QueryError(f"unknown operator {op!r} on {column!r}; allowed: {', '.join(sorted(OPERATORS))}")
    vals = _values(actual)
    if op == "exists":
        return bool(vals) == bool(expected)
    if op == "=":
        return any(_scalar_eq(x, expected) for x in vals)
    if op == "!=":
        return not any(_scalar_eq(x, expected) for x in vals)
    if op == "in":
        exp = _list(expected)
        return any(_scalar_eq(x, e) for x in vals for e in exp)
    if op == "contains":
        needle = str(expected).casefold()
        return any(needle in str(x).casefold() for x in vals)
    # ordering: dates compare as YYYY-MM-DD strings, a non-date never matches a date comparison;
    # otherwise numbers compare as numbers, everything else as text
    exp = str(expected).strip()
    out = False
    for x in vals:
        s = str(x).strip()
        if column in DATE_COLUMNS or DATE_RE.match(exp):
            if not (DATE_RE.match(s) and DATE_RE.match(exp[:10])):
                continue
            a, b = s, exp[:10] if len(exp) >= 10 else exp
        else:
            try:
                a, b = float(s), float(exp)
            except ValueError:
                a, b = s.casefold(), exp.casefold()
        if (op == "<" and a < b) or (op == "<=" and a <= b) or (op == ">" and a > b) or (op == ">=" and a >= b):
            out = True
    return out


def _where(r: Record, where: dict) -> bool:
    for column, cond in where.items():
        actual = r.get(column)
        if isinstance(cond, dict):
            for op, expected in cond.items():
                if not _compare(column, actual, op, expected):
                    return False
        elif isinstance(cond, list):
            if not _compare(column, actual, "in", cond):
                return False
        elif not _compare(column, actual, "=", cond):
            return False
    return True


# ── single keys ─────────────────────────────────────────────────────────────

def _folder_match(path: str, folders: Iterable[str]) -> bool:
    p = path.casefold()
    for f in folders:
        f = str(f).strip().replace("\\", "/").strip("/").casefold()
        if not f or p.startswith(f + "/"):
            return True
    return False


def _relation_match(r: Record, pattern: dict) -> bool:
    for rel in r.relations:
        if "from" in pattern and norm_name(rel.from_) != norm_name(pattern["from"]):
            continue
        if "to" in pattern and norm_name(rel.to) != norm_name(pattern["to"]):
            continue
        if "type" in pattern and rel.type != str(pattern["type"]).strip().lower():
            continue
        return True
    return False


def _text_match(r: Record, text: str) -> bool:
    hay = " ".join([r.title, r.summary or "", r.question or "", " ".join(r.keywords), r.body]).casefold()
    return all(term in hay for term in str(text).casefold().split())


def matches(r: Record, q: dict, vault: VaultData) -> bool:
    """True when record `r` satisfies canonical query `q`."""
    if r.superseded and not q.get("include_superseded"):
        return False
    if not r.has_frontmatter:
        return False
    if "paths" in q and r.path not in {vault.resolve(x) for x in _list(q["paths"])}:
        return False
    if "types" in q and (r.type or "") not in {str(t).strip().lower() for t in _list(q["types"])}:
        return False
    if "tags" in q:
        want = {x.casefold() for t in _list(q["tags"]) for x in expand_tag(t)[:1]}
        if not (r.tag_set & want):
            return False
    if "folders" in q and not _folder_match(r.path, _list(q["folders"])):
        return False
    if "entities" in q:
        want = {norm_name(e) for e in _list(q["entities"])}
        if not any(norm_name(e.name) in want for e in r.entities):
            return False
    if "entity_types" in q:
        want = {str(t).strip().lower() for t in _list(q["entity_types"])}
        if not any(e.type in want for e in r.entities):
            return False
    if "documents" in q:
        want = {norm_name(e) for e in _list(q["documents"])}
        if not any(e.type == "document" and norm_name(e.name) in want for e in r.entities):
            return False
    if "relations" in q and not any(_relation_match(r, p) for p in _list(q["relations"])):
        return False
    if "links_to" in q:
        targets = {vault.resolve(x) for x in _list(q["links_to"])} - {None}
        if not (set(r.links) & targets):
            return False
    if "linked_from" in q:
        sources = [vault.records[s] for s in {vault.resolve(x) for x in _list(q["linked_from"])} if s]
        if not any(r.path in s.links for s in sources):
            return False
    if "text" in q and not _text_match(r, q["text"]):
        return False
    if "stale" in q and bool(q["stale"]) != (r.rev_ok is False):
        return False
    if "where" in q and not _where(r, q["where"]):
        return False
    return True


def run(vault: VaultData, query: dict | None) -> list[Record]:
    """The records matching `query`, in path order."""
    q = canonical(query)
    return [r for r in sorted(vault, key=lambda r: r.path) if matches(r, q, vault)]
