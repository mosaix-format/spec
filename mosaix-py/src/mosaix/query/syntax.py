"""One-line query syntax for the CLI (RFC 0002 §6). Sugar only: it compiles to the JSON filter.

    type:decision entity:"Northline Foods" status:sourced as_of>=2026-01-01 valvola

- `type:` `tag:` `folder:` `entity:` `etype:` `doc:` `links:` `from:` → the list keys
  (`types`, `tags`, `folders`, `entities`, `entity_types`, `documents`, `links_to`, `linked_from`);
  repeating a key adds an alternative (OR).
- `rel:TYPE`, `rel:TYPE>TO`, `rel:FROM>TYPE>TO` (`*` = any) → `relations`.
- `has:KEY` / `-has:KEY` → `where KEY exists true/false`.
- `stale:true|false`, `superseded:include` → `stale`, `include_superseded`.
- `KEY:VALUE`, `KEY!=VALUE`, `-KEY:VALUE`, `KEY>=VALUE` (also `>`, `<`, `<=`), `KEY~VALUE`
  (contains) → `where`. A repeated `KEY:VALUE` becomes `in`.
- Words without an operator → `text` (all must appear).
"""
from __future__ import annotations

import re
import shlex

from .filter import QueryError

LIST_KEYS = {
    "type": "types", "tag": "tags", "folder": "folders", "entity": "entities", "etype": "entity_types",
    "doc": "documents", "links": "links_to", "from": "linked_from", "path": "paths",
}
_OP = re.compile(r"^(-?)([A-Za-z_][\w.\-]*)(>=|<=|!=|>|<|:|~)(.*)$", re.S)


def parse(text: str) -> dict:
    try:
        tokens = shlex.split(text)
    except ValueError as exc:
        raise QueryError(f"cannot parse query: {exc}") from exc
    q: dict = {}
    words: list[str] = []
    where: dict = {}

    def add_where(key: str, op: str, value):
        cond = where.setdefault(key, {})
        if op == "=" and "=" in cond:
            cond["in"] = [cond.pop("=")] + [value]
        elif op == "=" and "in" in cond:
            cond["in"].append(value)
        else:
            cond[op] = value

    for tok in tokens:
        m = _OP.match(tok)
        if not m or m.group(4) == "":
            words.append(tok)
            continue
        neg, key, op, value = m.groups()
        lkey = key.lower()
        if op == ":" and not neg and lkey in LIST_KEYS:
            q.setdefault(LIST_KEYS[lkey], []).append(value)
        elif op == ":" and lkey == "rel":
            parts = [p.strip() for p in value.split(">")]
            if len(parts) == 1:
                pat = {"type": parts[0]}
            elif len(parts) == 2:
                pat = {"type": parts[0], "to": parts[1]}
            elif len(parts) == 3:
                pat = {"from": parts[0], "type": parts[1], "to": parts[2]}
            else:
                raise QueryError(f"rel: expects TYPE, TYPE>TO or FROM>TYPE>TO, got {value!r}")
            q.setdefault("relations", []).append({k: v for k, v in pat.items() if v and v != "*"})
        elif op == ":" and lkey == "has":
            add_where(value, "exists", not neg)
        elif op == ":" and lkey == "stale" and not neg:
            q["stale"] = value.lower() in ("true", "yes", "1", "si", "sì")
        elif op == ":" and lkey == "superseded" and not neg:
            q["include_superseded"] = value.lower() in ("include", "true", "yes", "1")
        else:
            if op == ":":
                op = "!=" if neg else "="
            elif op == "~":
                op = "contains"
            elif neg:
                raise QueryError(f"'-' only negates KEY:VALUE, not {tok!r}")
            add_where(key, op, value)
    if where:
        q["where"] = {k: (v["="] if list(v) == ["="] else v) for k, v in where.items()}
    if words:
        q["text"] = " ".join(words)
    return q
