"""What to try when a query or a search finds nothing.

An empty answer tells a person or a model nothing about why. These functions read the vault and
say which condition matched no note, and what the vault holds instead: the values a field has,
the closest field name, the closest titles. They only read; they never change what a query
returns.

    from mosaix.query import Vault
    from mosaix.query.suggest import query_hints, search_hints
    v = Vault("my-vault")
    query_hints(v, "type:item family:HPST81")
    # ["no note has family 'HPST81'; closest: HPST18; family has 9 values: ..."]
"""
from __future__ import annotations

import difflib
from typing import Any, Iterable

from .filter import DATE_COLUMNS, DATE_RE, _compare, _list, _text_match, canonical, matches
from .model import expand_tag, norm_name
from .syntax import parse

MAX_VALUES = 8      # values listed per hint
MAX_HINTS = 6       # hints per answer
_SKIP_FIELDS = {"mosaix", "values_by_source", "dossier", "relations", "entities", "links", "fragments",
                "members", "body"}


def _show(values: Iterable[Any], near: str | None = None) -> str:
    """Up to MAX_VALUES values, the closest to `near` first, then how many there are in all."""
    by_fold: dict[str, str] = {}
    for v in values:
        if str(v).strip():
            by_fold.setdefault(str(v).casefold(), str(v))
    vals = sorted(by_fold.values(), key=str.casefold)
    if not vals:
        return "none"
    if near:
        close = difflib.get_close_matches(str(near), vals, n=MAX_VALUES, cutoff=0.0)
        head = close[:MAX_VALUES]
    else:
        head = vals[:MAX_VALUES]
    more = f" (+{len(vals) - len(head)} more)" if len(vals) > len(head) else ""
    return ", ".join(head) + more


def _closest(value: str, candidates: Iterable[Any]) -> list[str]:
    by_fold: dict[str, str] = {}
    for c in candidates:
        by_fold.setdefault(str(c).casefold(), str(c))
    hits = difflib.get_close_matches(str(value).casefold(), list(by_fold), n=3, cutoff=0.6)
    return [by_fold[h] for h in hits]


def _live(vault, q: dict) -> list:
    return [r for r in getattr(vault, "data", vault)
            if r.has_frontmatter and (q.get("include_superseded") or not r.superseded)]


def _field_values(recs: list, column: str) -> list:
    out = []
    for r in recs:
        v = r.get(column)
        out.extend(v if isinstance(v, list) else ([] if v in (None, "") else [v]))
    return [v for v in out if not isinstance(v, (dict, list))]


def _field_names(vault, recs: list) -> list[str]:
    meta = getattr(vault, "data", vault).meta or {}
    names = set(meta.get("domain_keys") or {}) if isinstance(meta.get("domain_keys"), dict) else set()
    for r in recs:
        if not r.is_meta:
            names.update(k for k in r.frontmatter if k not in _SKIP_FIELDS)
    return sorted(names)


def _where_hint(vault, recs: list, column: str, cond: Any) -> str | None:
    """Why `where column cond` matches no note, or None when it matches some."""
    conds = cond if isinstance(cond, dict) else ({"in": cond} if isinstance(cond, list) else {"=": cond})
    if any(all(_compare(column, r.get(column), op, exp) for op, exp in conds.items()) for r in recs):
        return None
    values = _field_values(recs, column)
    if not values:
        if conds == {"exists": False}:
            return None
        near = _closest(column, _field_names(vault, recs))
        tail = f"closest field: {', '.join(near)}" if near else f"fields here: {_show(_field_names(vault, recs))}"
        return f"no note has a field {column!r}; {tail}"
    n = len({str(v).casefold() for v in values})
    for op in ("=", "in", "contains"):
        if op in conds:
            wanted = _list(conds[op])
            near = [c for w in wanted for c in _closest(str(w), values)]
            what = " or ".join(repr(str(w)) for w in wanted)
            close = f"closest: {', '.join(dict.fromkeys(near))}; " if near else ""
            return (f"no note has {column} {'containing ' if op == 'contains' else ''}{what}; {close}"
                    f"{column} has {n} value(s): {_show(values, str(wanted[0]) if wanted else None)}")
    nums = []
    for v in values:
        try:
            nums.append(float(str(v)))
        except ValueError:
            pass
    asked = ", ".join(f"{op} {exp}" for op, exp in conds.items())
    if nums:
        return f"no note has {column} {asked}; {column} goes from {min(nums):g} to {max(nums):g}"
    vals = sorted(str(v) for v in values)
    if column in DATE_COLUMNS:
        vals = [v for v in vals if DATE_RE.match(v)] or vals
    return f"no note has {column} {asked}; {column} goes from {vals[0]} to {vals[-1]}"


def query_hints(vault, query: dict | str | None) -> list[str]:
    """Hints for a query that matched no note: one line per condition that matches nothing on its
    own; when every condition matches some notes, how many each one matches. [] when the query
    does match, or has no condition."""
    q = canonical(parse(query) if isinstance(query, str) else (query or {}))
    data = getattr(vault, "data", vault)
    if any(matches(r, q, data) for r in data):
        return []
    recs = _live(vault, q)
    base = {"include_superseded": True} if q.get("include_superseded") else {}
    hints: list[str] = []
    counts: list[tuple[str, int]] = []

    def count(part: dict) -> int:
        cq = {**base, **part}
        return sum(1 for r in data if matches(r, cq, data))

    simple = {
        "types": ("type", "types", lambda: [r.type for r in recs if r.type]),
        "tags": ("tag", "tags", lambda: [t for r in recs for t in r.tags]),
        "entities": ("entity", "entities", lambda: [e.name for r in recs for e in r.entities]),
        "entity_types": ("entity type", "entity types", lambda: [e.type for r in recs for e in r.entities if e.type]),
        "folders": ("folder", "folders", lambda: [r.folder for r in recs if r.folder]),
    }
    for key, (label, plural, values) in simple.items():
        if key not in q:
            continue
        n = count({key: q[key]})
        counts.append((f"{label} {', '.join(str(x) for x in _list(q[key]))}", n))
        if n:
            continue
        have = values()
        if key == "tags":
            have = [x for t in have for x in expand_tag(t)]
        wanted = [str(x) for x in _list(q[key])]
        near = [c for w in wanted for c in _closest(norm_name(w) if key == "entities" else w, have)]
        close = f"closest: {', '.join(dict.fromkeys(near))}; " if near else ""
        hints.append(f"no note has {label} {' or '.join(repr(w) for w in wanted)}; {close}"
                     f"{plural} here: {_show(have, wanted[0] if wanted else None)}")
    for column, cond in (q.get("where") or {}).items():
        n = count({"where": {column: cond}})
        counts.append((f"{column}", n))
        if not n:
            hint = _where_hint(vault, recs, column, cond)
            if hint:
                hints.append(hint)
    if "text" in q:
        n = count({"text": q["text"]})
        counts.append((f"text {q['text']!r}", n))
        if not n:
            missing = [w for w in str(q["text"]).split() if not any(_text_match(r, w) for r in recs)]
            hints.append(f"no note contains all of {q['text']!r}"
                         + (f"; in no note at all: {', '.join(missing)}" if missing else
                            "; each word is in some note, but never together"))
    for key in ("paths", "documents", "relations", "links_to", "linked_from", "stale"):
        if key in q:
            n = count({key: q[key]})
            counts.append((key, n))
            if not n:
                hints.append(f"no note matches {key} {q[key]!r}")
    if not hints and len(counts) > 1:
        hints.append("each condition matches some notes, none matches all of them: "
                     + ", ".join(f"{name} ({n})" for name, n in counts))
    if not q.get("include_superseded") and any(matches(r, {**q, "include_superseded": True}, data) for r in data):
        hints.append("superseded notes match: add superseded:include (include_superseded: true)")
    return hints[:MAX_HINTS]


def search_hints(vault, text: str) -> list[str]:
    """Hints for a text search that found nothing: the closest titles, the words no note has, and
    the fields a query can filter on."""
    data = getattr(vault, "data", vault)
    recs = [r for r in data if r.has_frontmatter and not r.superseded and not r.is_meta]
    hints: list[str] = []
    words = str(text or "").split()
    titles: dict[str, str] = {}
    for r in recs:
        titles.setdefault(r.title.casefold(), r.title)
        titles.setdefault(r.stem.casefold(), r.title)
    near = difflib.get_close_matches(str(text).casefold(), list(titles), n=3, cutoff=0.6)
    if not near:
        fold = [w.casefold() for w in words if len(w) >= 3]
        near = [t for t in titles if fold and any(w in t for w in fold)][:3]
    if near:
        hints.append("closest titles: " + ", ".join(dict.fromkeys(titles[t] for t in near)))
    missing = [w for w in words if not any(_text_match(r, w) for r in recs)]
    if missing and len(words) > 1:
        hints.append("in no note at all: " + ", ".join(missing) + "; search again without them")
    fields = [f for f in _field_names(vault, recs)
              if f not in ("id", "rev", "title", "updated", "summary", "keywords", "tags", "source_ref")]
    types = sorted({r.type for r in recs if r.type})
    if fields or types:
        ex = f"{fields[0]}:VALUE" if fields else f"type:{types[0]}"
        hints.append(f"to filter by a field, use a query (for example {ex})"
                     + (f"; types: {_show(types)}" if types else "")
                     + (f"; fields: {_show(fields)}" if fields else ""))
    return hints[:MAX_HINTS]
