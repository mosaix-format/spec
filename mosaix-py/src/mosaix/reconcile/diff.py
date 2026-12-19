"""`mosaix diff-source`: what changed in the sources since the vault was written.

It runs the plan again and compares it with the notes, record by record and value by value. It
writes nothing unless asked (`--apply`). What it reports:

- `conflict_new`: the sources now disagree on a value;
- `conflict_closed`: they disagreed, and now agree (or one of them no longer has the value);
- `conflict_changed`: they still disagree, on other values;
- `conflict_reopened`: a person had decided, and a source has changed since: the decision is quoted;
- `value_changed`, `value_added`, `value_removed`: a value changed without a disagreement;
- `new`: a record the vault has no note for;
- `gone`: a note whose record is no longer in the primary source. It is never deleted: it gets a
  ledger entry, for a person to look at.

With `--apply` the notes are rewritten as `mosaix reconcile --out` would, in one safe write, and
every note whose values changed is first kept as it was, as `<stem>_superseded.md` (R7): the vault
remembers what the sources said before.

Standard library only.
"""
from __future__ import annotations

import datetime
import time
from collections import Counter
from pathlib import Path

from .. import crud
from ..safe_io import file_version
from .decide import superseded_copy
from .plan import Plan
from .tables import markdown_tables
from .write import _fm_of, _read, cell, record_rel, render


def note_state(text: str) -> tuple[dict, dict[str, dict[str, str]], dict[str, str]]:
    """(values_by_source, attribute → {source: value}, attribute → verdict) of a note written
    by `mosaix reconcile`."""
    fm = _fm_of(text)
    body = text.split("\n---\n", 1)[1] if "\n---\n" in text else ""
    values: dict[str, dict[str, str]] = {}
    verdicts: dict[str, str] = {}
    for t in markdown_tables(body):
        if t.header and t.header[0].casefold() == "attribute" and len(t.header) >= 3:
            sources = t.header[1:-1]
            for row in t.rows:
                row = row + [""] * (len(t.header) - len(row))
                values[row[0]] = {s: v for s, v in zip(sources, row[1:-1]) if v.strip()}
                verdicts[row[0]] = row[-1].strip()
            break
    vbs = fm.get("values_by_source")
    return (vbs if isinstance(vbs, dict) else {}), values, verdicts


def _changes(rec, old_text: str) -> list[dict]:
    vbs, old, verdicts = note_state(old_text)
    new = {cell(a): {s: cell(v) for s, v in by.items() if str(v).strip()} for a, by in rec.values.items()}
    name = {cell(a): a for a in rec.values}
    out = []
    for a in list(new) + [a for a in old if a not in new]:
        attr = name.get(a, a)
        before, after = old.get(a), new.get(a)
        was = attr in vbs or a in vbs
        now = attr in rec.conflicts
        kind = None
        if now and attr in rec.reopened and not was:
            kind = "conflict_reopened"
        elif now and not was:
            kind = "conflict_new"
        elif was and not now and attr not in rec.decided:
            kind = "conflict_closed"
        elif was and now and before != after:
            kind = "conflict_changed"
        elif before != after:
            kind = "value_added" if before is None else "value_removed" if after is None else "value_changed"
        if kind:
            c = {"attribute": attr, "kind": kind, "before": before or {}, "after": after or {}}
            if kind == "conflict_reopened":
                d = rec.reopened[attr]
                c["decision"] = {"date": d.date, "kept": d.kept, "value": d.values.get(d.kept, ""),
                                 "by": d.by, "why": d.why}
            out.append(c)
    return out


def diff(plan: Plan, vault: Path | str, today: str | None = None) -> tuple[dict, dict[str, str]]:
    """(the report, the files `--apply` would write). Writes nothing."""
    root = Path(vault)
    if not root.is_dir():
        raise ValueError(f"not a vault directory: {root}")
    today = today or datetime.date.today().isoformat()
    old = {record_rel(plan, r): _read(root / record_rel(plan, r)) for r in plan.records}
    files, counts = render(plan, root, today)
    new, changed, kinds = [], [], Counter()
    for rec in plan.records:
        rel = record_rel(plan, rec)
        if old[rel] is None:
            new.append({"note": rel, "record": rec.key_id, "conflicts": list(rec.conflicts)})
            continue
        if rel not in files:
            continue
        ch = _changes(rec, old[rel])
        if ch:
            changed.append({"note": rel, "record": rec.key_id, "changes": ch})
            kinds.update(c["kind"] for c in ch)
    history: dict[str, str] = {}
    for c in changed:                                   # the note as it was, kept (R7)
        rel, text = superseded_copy(root, c["note"], old[c["note"]], taken=set(history) | set(files))
        history[rel] = text
        c["previous_version"] = rel
    gone = [{"note": p.key, "detail": p.detail} for p in plan.problems if p.kind == "record_gone"]
    report = {"vault": str(root), "records": len(plan.records), "new": new, "gone": gone, "changed": changed,
              "counts": {"new": len(new), "gone": len(gone), "notes_changed": len(changed), **dict(sorted(kinds.items())),
                         "notes_rewritten": counts["updated"], "decisions_held": counts["decisions_held"],
                         "decisions_reopened": counts["decisions_reopened"]},
              "ledger": counts["ledger"], "files_to_write": len(files) + len(history), "applied": False}
    return report, {**history, **files}


def apply_diff(plan: Plan, vault: Path | str, today: str | None = None, check: bool = True) -> dict:
    """`diff`, then write it: all the files or none."""
    root = Path(vault)
    t0 = time.perf_counter()
    report, files = diff(plan, root, today)
    if files:
        crud.write_batch(root, files, if_versions={rel: file_version(root / rel) for rel in files if (root / rel).exists()})
    report["applied"] = True
    report["files_written"] = len(files)
    if check:
        from ..validator import validate_vault
        rep = validate_vault(root)
        report["checker"] = {"conformant": rep.conformant, "errors": len(rep.errors), "warnings": len(rep.warnings),
                             "first_errors": [f"[{i.code}] {i.message}" for i in rep.errors[:10]]}
    report["seconds"] = round(time.perf_counter() - t0, 3)
    return report


def summary(report: dict) -> str:
    c = report["counts"]
    lines = [f"{report['records']} record(s) in the sources; {c['notes_changed']} note(s) with changed values, "
             f"{c['new']} new, {c['gone']} gone"]
    for kind in ("conflict_new", "conflict_closed", "conflict_changed", "conflict_reopened",
                 "value_changed", "value_added", "value_removed"):
        if c.get(kind):
            lines.append(f"  {kind}: {c[kind]}")
    for ch in report["changed"][:20]:
        for x in ch["changes"]:
            say = lambda by: "; ".join(f"{s} {v}" for s, v in by.items()) or "nothing"
            line = f"  {ch['note']}: {x['attribute']}: {x['kind']} ({say(x['before'])} -> {say(x['after'])})"
            if "decision" in x:
                d = x["decision"]
                line += f"; decided {d['date']} for {d['kept']} {d['value']} by {d['by']}: {d['why']}"
            lines.append(line)
    if len(report["changed"]) > 20:
        lines.append(f"  ... and {len(report['changed']) - 20} more note(s)")
    for n in report["new"][:10]:
        lines.append(f"  new: {n['note']}" + (f" (to confirm: {', '.join(n['conflicts'])})" if n["conflicts"] else ""))
    for g in report["gone"][:10]:
        lines.append(f"  gone, kept for review: {g['note']}")
    if report["applied"]:
        lines.append(f"written: {report['files_written']} file(s)")
        if "checker" in report:
            k = report["checker"]
            lines.append(f"checker: {'CONFORMANT' if k['conformant'] else 'NOT CONFORMANT'} "
                         f"({k['errors']} error(s), {k['warnings']} warning(s))")
    else:
        lines.append(f"nothing written; --apply would write {report['files_to_write']} file(s)")
    return "\n".join(lines)
