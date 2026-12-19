"""`mosaix resolve`: record a person's decision on a value the sources disagree on.

The tool never decides. A person does, and this writes down who, why, when and which source was
kept, in three places, with one safe write:

- the ledger entry of the conflict gets a `Decided` line; when nothing in it is left open its
  status becomes `resolved`;
- the note loses the attribute from `values_by_source` (and `to-confirm` when it was the last
  one); its body still shows every source's value, with the verdict `decided: <source>` and a
  line under `Decided`;
- the note as it was before the decision is kept as `<stem>_superseded.md`, `status: superseded`,
  `superseded_by` the note's id: the format's own superseding (R7). No new frontmatter field.

`mosaix reconcile` reads the `Decided` lines back from the ledger on every run. A decision holds
while the sources still give the values it was taken on. When one of them changes, the conflict
is open again and the earlier decision is quoted next to it.

Standard library only.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import _audit, crud
from ..safe_io import file_version

DECIDED_LINE = re.compile(r"^- Decided (\d{4}-\d{2}-\d{2}): \[\[([^\]]+)\]\] · (.+?): kept `([^`]*)` = `([^`]*)`;"
                          r" not kept: (.*?); by `([^`]*)`; why: (.*)$")
_PAIR = re.compile(r"`([^`]*)` = `([^`]*)`")
CARRIED = re.compile(r"^- (Decided \d{4}-\d{2}-\d{2}: |\d{4}-\d{2}-\d{2}: reopened)")
VALUE_LINE = re.compile(r"^- \[\[([^\]]+)\]\] · (.+?) = .*; source: .+$")


def _tick(s) -> str:
    return str(s).replace("`", "'").replace("\n", " ").strip()


@dataclass
class Decision:
    date: str
    stem: str
    attribute: str
    kept: str                                   # the source whose value holds
    values: dict[str, str] = field(default_factory=dict)   # every source's value when it was decided
    by: str = ""
    why: str = ""

    def ledger_line(self) -> str:
        others = ", ".join(f"`{_tick(s)}` = `{_tick(v)}`" for s, v in self.values.items() if s != self.kept)
        return (f"- Decided {self.date}: [[{self.stem}]] · {self.attribute}: kept `{_tick(self.kept)}` = "
                f"`{_tick(self.values.get(self.kept, ''))}`; not kept: {others}; by `{_tick(self.by)}`; "
                f"why: {_tick(self.why)}")

    def note_line(self) -> str:
        others = "; ".join(f"{s} {v}" for s, v in self.values.items() if s != self.kept)
        return (f"- {self.attribute}: {self.kept} {self.values.get(self.kept, '')} kept; {others} not kept. "
                f"Decided {self.date} by {self.by}: {self.why}")

    def quote(self) -> str:
        return (f"Decided {self.date} for {self.kept} {self.values.get(self.kept, '')} by {self.by} "
                f"({self.why}); the sources changed since.")


def read_decisions(ledger_body: str | None) -> dict[tuple[str, str], Decision]:
    """(note stem, attribute) → the last decision written in the ledger."""
    out: dict[tuple[str, str], Decision] = {}
    for line in (ledger_body or "").split("\n"):
        m = DECIDED_LINE.match(line.rstrip())
        if not m:
            continue
        date, stem, attr, kept, kept_value, others, by, why = m.groups()
        values = {kept: kept_value, **{s: v for s, v in _PAIR.findall(others)}}
        out[(stem, attr)] = Decision(date, stem, attr, kept, values, by, why)
    return out


def apply_decisions(plan, decisions: dict[tuple[str, str], Decision]) -> dict:
    """Move the decided conflicts of `plan` out of `conflicts`. A decision taken on other values
    than the sources give now does not hold: the conflict stays, with the decision quoted."""
    held = reopened = 0
    for rec in plan.records:
        rec.conflicts += [a for a in rec.decided if a not in rec.conflicts]      # a second call starts clean
        rec.decided, rec.reopened = {}, {}
        for attr in list(rec.conflicts):
            d = decisions.get((rec.stem, attr))
            if d is None:
                continue
            if {s: _tick(v) for s, v in rec.values[attr].items()} == d.values:
                rec.decided[attr] = d
                rec.conflicts.remove(attr)
                held += 1
            else:
                rec.reopened[attr] = d
                reopened += 1
    return {"decisions_held": held, "decisions_reopened": reopened}


# ── the write ───────────────────────────────────────────────────────────────

class ResolveError(ValueError):
    pass


def _split(text: str) -> tuple[str, str]:
    text = text.replace("\r\n", "\n")
    head, _, body = text.partition("\n---\n")
    return head, body


def _find_note(root: Path, note: str) -> str:
    from ..query.model import VaultData
    data = VaultData(root)
    want = note.replace("\\", "/")
    want = want[:-3] if want.endswith(".md") else want
    hits = [rel for rel, r in data.records.items() if not r.superseded
            and (rel[:-3] == want or r.stem == want or r.title == want or (r.id and r.id == want))]
    if len(hits) != 1:
        raise ResolveError(f"{note!r} names {len(hits)} notes" + (": " + ", ".join(sorted(hits)[:5]) if hits else ""))
    return hits[0]


def superseded_copy(root: Path, rel: str, text: str, taken: set[str] = frozenset()) -> tuple[str, str]:
    """(path, text) of the R7 copy of a note about to change: same body, `status: superseded`,
    `superseded_by` the id the note keeps."""
    head, body = _split(text)
    fm = _audit.normalise(dict(_audit.parse_frontmatter(text)[0] or {}))
    target = root / rel
    cand, n = target.with_name(f"{target.stem}_superseded.md"), 1
    while cand.exists() or cand.relative_to(root).as_posix() in taken:
        n += 1
        cand = target.with_name(f"{target.stem}_superseded_{n}.md")
    by = str(fm.get("id") or target.stem)
    head = re.sub(r"(?m)^superseded_by:.*\n?", "", head)
    head, k = re.subn(r"(?m)^status:.*$", f"status: superseded\nsuperseded_by: {by}", head, count=1)
    if not k:
        head += f"\nstatus: superseded\nsuperseded_by: {by}"
    return cand.relative_to(root).as_posix(), head + "\n---\n" + body


def decided_body(body: str, d: Decision) -> str:
    """The note's body after the decision, as `mosaix reconcile` writes it on the next run."""
    from .write import cell
    lines = body.split("\n")
    order: list[str] = []
    for i, line in enumerate(lines):                       # the verdict in the values table
        if line.startswith("| ") and line.rstrip().endswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            if cells and cells[0] not in ("attribute", "field") and not set(cells[0]) <= set("-: "):
                order.append(cells[0])
            if cells and cells[0] == cell(d.attribute) and cells[-1] == "**differs**":
                lines[i] = line.rstrip()[: -len("| **differs** |")] + f"| decided: {cell(d.kept)} |"

    def section(name: str) -> tuple[int, int] | None:
        try:
            a = lines.index(f"## {name}")
        except ValueError:
            return None
        b = next((j for j in range(a + 1, len(lines)) if lines[j].startswith("## ")
                  or lines[j].startswith("Listed in [[")), len(lines))
        return a, b

    sec = section("To confirm")
    if sec:
        a, b = sec
        kept = [x for x in lines[a + 1:b] if x.strip() and not x.startswith(f"- {d.attribute}: ")]
        lines[a:b] = (["## To confirm", ""] + kept + [""]) if kept else []
    sec = section("Decided")
    if sec:
        a, b = sec
        old = [x for x in lines[a + 1:b] if x.strip() and not x.startswith(f"- {d.attribute}: ")]
    else:
        a = b = next((j for j, x in enumerate(lines) if x == "## Sources"), len(lines))
        old = []
    rank = {name: i for i, name in enumerate(order)}
    new = sorted(old + [d.note_line()], key=lambda x: rank.get(cell(x[2:].split(": ", 1)[0]), len(rank)))
    lines[a:b] = ["## Decided", ""] + new + [""]
    return "\n".join(lines)


def decided_note(text: str, d: Decision, today: str) -> str:
    from .write import flow_map, rev_of
    head, body = _split(text)
    fm = _audit.normalise(dict(_audit.parse_frontmatter(text)[0] or {}))
    vbs = {a: by for a, by in (fm.get("values_by_source") or {}).items() if a != d.attribute}
    head = re.sub(r"(?m)^values_by_source:.*(\n[ \t]+.*)*\n?", "", head).rstrip("\n")
    if vbs:
        head += "\nvalues_by_source: " + flow_map(vbs)
    else:
        head = re.sub(r"(?m)^status:\s*to-confirm\s*$", "status: sourced", head)
    body = decided_body(body, d)
    head = re.sub(r"(?m)^updated:.*$", f"updated: {today}", head)
    head = re.sub(r"(?m)^rev:.*$", f'rev: "{rev_of(body)}"', head)
    return head + "\n---\n" + body


def decided_maps(root: Path, stem: str, today: str) -> dict[str, str]:
    """The maps of content that mark the note `(to confirm)`, without the mark."""
    from ..query.model import VaultData
    from .write import rev_of
    out = {}
    mark = re.compile(r"(?m)^(- \[\[" + re.escape(stem) + r"(?:\|[^\]]*)?\]\]) \(to confirm\)$")
    for rel, r in VaultData(root).records.items():
        if r.type != "moc" or r.superseded:
            continue
        head, body = _split((root / rel).read_bytes().decode("utf-8"))
        new, k = mark.subn(r"\1", body)
        if not k:
            continue
        new = re.sub(r"(\d+) to confirm\. Decisions", lambda m: f"{max(0, int(m.group(1)) - 1)} to confirm. Decisions",
                     new, count=1)
        head = re.sub(r"(?m)^updated:.*$", f"updated: {today}", head)
        head = re.sub(r"(?m)^rev:.*$", f'rev: "{rev_of(new)}"', head)
        out[rel] = head + "\n---\n" + new
    return out


def decided_ledger(text: str, d: Decision, today: str) -> tuple[str, str]:
    """(the ledger after the decision, the heading of the entry it went to)."""
    from .write import rev_of, split_ledger
    head, body = _split(text)
    top, entries = split_ledger(body)
    hit = None
    for i, (heading, etext) in enumerate(entries):
        for line in etext.split("\n"):
            m = VALUE_LINE.match(line)
            if m and m.group(1) == d.stem and m.group(2) == d.attribute:
                hit = i
    if hit is None:
        heading = f"{d.stem}: {d.attribute}"
        entries.append((heading, f"Decided without an entry of the tool.\n\n{d.ledger_line()}\n- Status: resolved"))
    else:
        heading, etext = entries[hit]
        keep, left = [], set()
        for line in etext.split("\n"):
            m = VALUE_LINE.match(line)
            if m and m.group(1) == d.stem and m.group(2) == d.attribute:
                continue
            if m:
                left.add((m.group(1), m.group(2)))
            keep.append(line)
        status = next((j for j, x in enumerate(keep) if re.match(r"(?i)^- Status:", x)), len(keep))
        keep[status:status + 1] = [d.ledger_line(), "- Status: open" if left else "- Status: resolved"]
        if left:
            keep[0] = re.sub(r"^\d+ value\(s\)", f"{len(left)} value(s)", keep[0])
        entries[hit] = (heading, "\n".join(keep))
    body = top + "\n\n" + "\n\n".join(f"## {h}\n\n{t}" for h, t in entries) + "\n"
    head = re.sub(r"(?m)^updated:.*$", f"updated: {today}", head)
    head = re.sub(r"(?m)^rev:.*$", f'rev: "{rev_of(body)}"', head)
    return head + "\n---\n" + body, heading


def resolve(vault: Path | str, note: str, attribute: str, keep: str, by: str, why: str,
            today: str | None = None) -> dict:
    """Record that `keep`'s value of `attribute` holds for `note`. One write, all files or none."""
    from .write import find_ledger
    root = Path(vault)
    if not root.is_dir():
        raise ResolveError(f"not a vault directory: {root}")
    if not by.strip() or not why.strip():
        raise ResolveError("a decision needs who took it (--by) and why (--why)")
    today = today or datetime.date.today().isoformat()
    datetime.date.fromisoformat(today)
    rel = _find_note(root, note)
    text = (root / rel).read_bytes().decode("utf-8").replace("\r\n", "\n")
    fm = _audit.normalise(dict(_audit.parse_frontmatter(text)[0] or {}))
    vbs = fm.get("values_by_source") or {}
    if attribute not in vbs:
        raise ResolveError(f"{rel} has no open conflict on {attribute!r}"
                           + (f"; open: {', '.join(vbs)}" if vbs else "; it has none"))
    values = {str(s): _tick(v) for s, v in vbs[attribute].items()}
    if keep not in values:
        raise ResolveError(f"{keep!r} is not a source of {attribute!r}; sources: {', '.join(values)}")
    d = Decision(today, Path(rel).stem, attribute, keep, values, by.strip(), why.strip())
    ledger_rel = find_ledger(root)
    if not (root / ledger_rel).exists():
        raise ResolveError(f"the vault has no ledger ({ledger_rel}): the decision has nowhere to be recorded")
    ledger = (root / ledger_rel).read_bytes().decode("utf-8")
    new_ledger, heading = decided_ledger(ledger, d, today)
    old_rel, old_text = superseded_copy(root, rel, text)
    files = {old_rel: old_text, rel: decided_note(text, d, today), ledger_rel: new_ledger}
    left = [a for a in vbs if a != attribute]
    if not left:
        files.update(decided_maps(root, d.stem, today))
    crud.write_batch(root, files, if_versions={r: file_version(root / r) for r in files if r != old_rel})
    return {"note": rel, "attribute": attribute, "kept": keep, "value": values[keep],
            "not_kept": {s: v for s, v in values.items() if s != keep}, "by": d.by, "why": d.why, "date": today,
            "previous_version": old_rel, "ledger": ledger_rel, "entry": heading,
            "still_open": left, "status": "to-confirm" if left else "sourced"}
