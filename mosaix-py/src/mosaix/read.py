"""What a model reads: text, and the least that answers (issue #60).

The vault keeps everything, and queries and extraction stay structured (`Vault.query` returns
records). These functions turn records into the text a model is sent. Every value sits next to its
field name. What the model did not ask for, or what it can assume, is left out:

- in a note read directly, `status` when it is the vault's default, the first value of the meta
  note's reliability key (`reliability: {key: status, values: [sourced, ...]}`). A field a query
  names is always answered, `none` included;
- in `values_by_source`, the attributes the read did not ask for, when it asked for some;
- when a search names a note exactly (its title or file name), the other notes found come as
  their titles only;
- in the meta note, its own bookkeeping (id, rev, tags, summary...). The values a field allows
  stay, however long: they map the names a person uses to the codes a query needs (a benchmark
  run without them guessed family codes and lost 4 filters of 16, 2026-12-18).

    from mosaix.query import Vault
    from mosaix.read import rows_text, note_text, meta_text
    v = Vault("my-vault")
    rows = v.query({"paths": ["T4F4S7P"]}, fields=["working_pressure_bar", "status"])
    print(rows_text(rows, exact="T4F4S7P"))
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

SEP = " · "
_CORE = {"path", "title", "type", "status", "source_ref", "values_by_source", "summary", "keywords",
         "question", "tags", "links", "relations", "entities", "id", "updated", "rev"}


def key_of(name: str) -> str:
    """A field name as a domain key is written: `Max temperature (°C)` → `max_temperature_c`."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).replace("°", "").lower()).strip("_")


def cell(v: Any) -> str:
    """One value as plain text: lists joined by commas, no quotes or braces."""
    if isinstance(v, dict):
        out = " / ".join(f"{k}: {cell(x)}" if isinstance(x, dict) else f"{k} {cell(x)}" for k, x in v.items())
    elif isinstance(v, (list, tuple)):
        out = ", ".join(cell(x) for x in v)
    else:
        out = str(v)
    return out.replace("|", "/").replace("\n", " ")


def conflicts(vbs: Any, asked: Iterable[str] | None = None) -> str:
    """values_by_source as `attribute — source value; source value`. With `asked` (domain keys),
    only those attributes; '' when none of them disagrees."""
    if not isinstance(vbs, dict):
        return cell(vbs)
    keys = {key_of(a) for a in asked or []}
    parts = []
    for attr, by_src in vbs.items():
        if keys and key_of(attr) not in keys:
            continue
        vals = "; ".join(f"{s} {cell(x)}" for s, x in by_src.items()) if isinstance(by_src, dict) else cell(by_src)
        parts.append(f"{attr} — {vals}")
    return " / ".join(parts)


def default_status(vault) -> str | None:
    """The status a note has when nothing is wrong: the first value of the reliability key."""
    rel = (getattr(vault, "data", vault).meta or {}).get("reliability")
    if isinstance(rel, dict) and rel.get("key") == "status" and rel.get("values"):
        return str(rel["values"][0])
    return None


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _exact(rows: list[dict], name: str | None) -> dict | None:
    """The one row whose title or file name is exactly `name` (case ignored), else None."""
    if not name or not name.strip():
        return None
    n = name.strip().casefold()
    hits = [r for r in rows if str(r.get("title", "")).casefold() == n
            or Path(str(r.get("path", ""))).stem.casefold() == n]
    return hits[0] if len(hits) == 1 else None


def rows_text(rows: list[dict], *, exact: str | None = None) -> str:
    """Query rows as one line per note: `title X · path Y · field value · ...`. Every field the
    read asked for gets an answer: values_by_source with no disagreement on the attributes asked
    is `none` (the sources agree), and status is shown as it is (a benchmark run that left out the
    default status the model had asked for lost 3 source turns of 16, 2026-12-18).

    `exact`: the search text. When it is exactly one row's title or file name, that row is printed
    in full and the others as `title X` only. values_by_source keeps only the attributes asked in
    the same read, when the read asked for any domain key."""
    hit = _exact(rows, exact)
    out = []
    for r in rows:
        if hit is not None and r is not hit:
            out.append(f"title {r.get('title', '')}")
            continue
        asked = [k for k in r if k not in _CORE]
        parts = [f"title {r['title']}"] if r.get("title") else []
        parts += [f"path {r['path']}"] if r.get("path") else []
        for k, v in r.items():
            if k == "values_by_source":
                v = conflicts(v, asked or None) if not _empty(v) else ""
                parts.append(f"{k} {v or 'none'}")
                continue
            if k in ("path", "title") or _empty(v):
                continue
            else:
                parts.append(f"{k} {cell(v)}")
        out.append(SEP.join(parts))
    return "\n".join(out)


def body_of(text: str) -> str:
    """A note's body: what follows the frontmatter."""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def note_text(vault, rels: list[str], *, fields: Iterable[str] = ("status", "source_ref"),
              exact: str | None = None) -> str:
    """Notes read directly: each body as a person reads it, then the few `fields` an answer needs
    that the body does not carry (status only when not the default) and, only when the sources
    disagree, each value with its source. Other metadata are reached by naming them in a query.
    With `exact` naming one of the notes, the others come as their titles only."""
    fields = [f for f in fields if f != "values_by_source"]
    rows = vault.query({"paths": [Path(r).stem for r in rels]}, fields=fields + ["values_by_source"])
    by_stem = {Path(r["path"]).stem: r for r in rows}
    ordered = [by_stem[Path(r).stem] for r in rels if Path(r).stem in by_stem]
    hit = _exact(ordered, exact)
    dflt = default_status(vault)
    out, others = [], []
    for r in ordered:
        if hit is not None and r is not hit:
            others.append(str(r.get("title", "")))
            continue
        body = body_of((Path(vault.root) / r["path"]).read_text(encoding="utf-8"))
        tail = []
        for f in fields:
            v = r.get(f)
            if _empty(v) or (f == "status" and dflt and str(v) == dflt):
                continue
            tail.append(f"{f} {cell(v)}")
        lines = [body, SEP.join(tail)]
        if not _empty(r.get("values_by_source")):
            lines.append("conflict: " + conflicts(r["values_by_source"]))
        out.append("\n".join(x for x in lines if x))
    if others:
        out.append("also found: " + ", ".join(others))
    return "\n\n".join(out)


def meta_text(vault) -> str:
    """The meta note as a model needs it: its body, then the reliability key with its default,
    the domain keys grouped by type and the relation and entity types. Its own bookkeeping (id,
    rev, tags, summary, keywords...) is left out; the values each field allows stay."""
    data = getattr(vault, "data", vault)
    meta = data.meta or {}
    rec = next((r for r in data if r.is_meta and "mosaix" in (r.frontmatter or {})), None)
    body = body_of((Path(data.root) / rec.path).read_text(encoding="utf-8")) if rec is not None else ""
    lines = [body] if body else []
    r = meta.get("reliability")
    if isinstance(r, dict) and r.get("values"):
        vals = [str(x) for x in r["values"]]
        lines.append(f"reliability: {r.get('key')} — {vals[0]} (the default: not shown), " + ", ".join(vals[1:]))
    groups: dict[str, list[str]] = defaultdict(list)
    for k, desc in (meta.get("domain_keys") or {}).items():
        groups[cell(desc)].append(k)
    if groups:
        lines.append("fields: " + "; ".join(f"{', '.join(ks)} ({t})" for t, ks in groups.items()))
    for key, label in (("relation_types", "relation types"), ("entity_types", "entity types")):
        if meta.get(key):
            lines.append(f"{label}: {cell(meta[key])}")
    return "\n".join(lines)
