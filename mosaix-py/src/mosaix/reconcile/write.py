"""`apply`: write a plan into a vault, through the library's safe writes.

One note per record of the primary source. Where the sources disagree the note keeps both values
in `values_by_source`, shows both in its body, and is `to-confirm`. Each decision (a group of
conflicts) and each join problem becomes an entry of the ledger: the tool records them, a person
decides. Nothing is guessed and nothing is deleted.

A rerun gives the same vault: note ids come from the record's id fields (`crud.stable_id`), the
notes are recomputed from the sources, a note that did not change is not rewritten, and a ledger
entry the plan no longer contains is closed, not removed. Entries a person wrote in the ledger are
left as they are.

All the files of a run are written together or not at all (`crud.write_batch`: vault lock, checks
against the vault, journal), then the reference checker runs on the vault.

Standard library only.
"""
from __future__ import annotations

import datetime
import hashlib
import re
import time
from pathlib import Path

from .. import _audit, crud
from ..safe_io import file_version
from .decide import CARRIED, apply_decisions, read_decisions
from .plan import Plan, Problem, Record, safe_stem
from .values import unitless

LEDGER_REL = "_meta/Open questions.md"
META_REL = "_meta/Conventions.md"
HOME_REL = "Home.md"
TOOL_ENTRY = re.compile(r"\b([gp]-[0-9a-f]{10})\s*$")
CLOSED = {"closed", "resolved", "decided", "done"}
_RESERVED = {"title", "id", "type", "updated", "tags", "status", "summary", "keywords", "entities",
             "relations", "links", "rev", "source_ref", "sources", "values_by_source", "superseded_by",
             "fragments", "members", "dossier", "mosaix", "question", "origin", "as_of"}
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
PAD = "Written by mosaix reconcile: every value is kept with the source that reports it."


# ── text helpers ────────────────────────────────────────────────────────────

def q(s) -> str:
    """A YAML scalar of the Mosaix subset: quoted when it could be read as something else."""
    s = str(s).replace('"', "'").replace("\n", " ")
    if (not s or re.search(r"[:#{}\[\],'&*!|>%@`]", s) or s[0] in "-?" or s != s.strip()
            or s.lower() in ("true", "false", "null", "yes", "no", "~") or re.fullmatch(r"[-+]?[\d.,]+", s)):
        return f'"{s}"'
    return s


def flow(items) -> str:
    return "[" + ", ".join(q(x) for x in items) + "]"


def flow_map(vbs: dict) -> str:
    """`values_by_source` on one line."""
    return "{" + ", ".join(
        f"{q(a)}: {{" + ", ".join(f'{q(s)}: "{str(v).replace(chr(34), chr(39))}"' for s, v in by.items()) + "}"
        for a, by in vbs.items()) + "}"


def cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def fit_summary(s: str) -> str:
    """120 to 240 characters (§3.1): padded with one plain sentence, cut at a word."""
    s = " ".join(str(s).replace('"', "'").split())
    if len(s) < 120:
        s = f"{s} {PAD}"
    while len(s) < 120:
        s += " " + PAD
    if len(s) > 240:
        s = s[:237].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return s


def fit_keywords(candidates: list[str]) -> list[str]:
    """6 to 8 keywords (§3.1), lower case, without commas, no repeats."""
    out: list[str] = []
    for k in candidates + ["reconciled", "values by source", "sources", "record", "import", "to confirm"]:
        k = " ".join(str(k).replace(",", " ").replace('"', "").split()).lower()
        if k and k not in out:
            out.append(k)
        if len(out) == 8:
            break
    return out


def rev_of(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]


def note_text(fm: list[tuple[str, str]], body: str) -> str:
    body = body.rstrip() + "\n"
    lines = ["---"] + [f"{k}: {v}" if not v.startswith("\n") else f"{k}:{v}" for k, v in fm]
    lines.append(f'rev: "{rev_of(body)}"')
    return "\n".join(lines) + "\n---\n" + body


# ── notes ───────────────────────────────────────────────────────────────────

def record_id(plan: Plan, rec: Record) -> str:
    e = plan.mapping.entity
    return crud.stable_id(e.namespace or f"{e.type}/{plan.mapping.primary.name}", rec.key_id)


def record_rel(plan: Plan, rec: Record) -> str:
    return f"{plan.mapping.entity.folder}/{rec.stem}.md"


def moc_stem(plan: Plan) -> str:
    return safe_stem(f"{plan.mapping.entity.type} records MOC")


def _status_word(rec: Record, attr: str) -> str:
    if attr in rec.conflicts:
        return "**differs**"
    if attr in rec.decided:
        return f"decided: {cell(rec.decided[attr].kept)}"
    if attr in rec.precision_only:
        return "same once rounded"
    if attr in rec.agreed:
        return "agreed"
    return "one source"


def record_note(plan: Plan, rec: Record, updated: str) -> str:
    m, e = plan.mapping, plan.mapping.entity
    names = [s.name for s in m.sources]
    present = [n for n in names if n in rec.sources]
    lines = [f"# {rec.title}", ""]
    desc = rec.fields.get("description") or ""
    if e.description:
        try:
            desc = e.description.format_map({**{k: "" for k in rec.fields}, **rec.fields})
        except (KeyError, IndexError, ValueError):
            desc = ""
    if desc.strip() and desc.strip() != rec.title:
        lines += [desc.strip(), ""]
    shown = [(f, v) for f, v in rec.fields.items() if v and not f.startswith("_") and f != "description"]
    if shown:
        lines += ["| field | value |", "|---|---|"] + [f"| {cell(f)} | {cell(v)} |" for f, v in shown] + [""]
    if rec.values:
        lines += ["## Values", "", "| attribute | " + " | ".join(cell(n) for n in present) + " | |",
                  "|---|" + "---|" * (len(present) + 1)]
        for attr, by in rec.values.items():
            lines.append(f"| {cell(attr)} | " + " | ".join(cell(by.get(n, "")) for n in present)
                         + f" | {_status_word(rec, attr)} |")
        lines.append("")
    if rec.conflicts:
        lines += ["## To confirm", ""]
        for attr in rec.conflicts:
            lines.append(f"- {attr}: " + "; ".join(f"{s} {v}" for s, v in rec.values[attr].items()) + "."
                         + (f" {rec.reopened[attr].quote()}" if attr in rec.reopened else ""))
        lines.append("")
    if rec.decided:
        lines += ["## Decided", ""] + [rec.decided[a].note_line() for a in rec.values if a in rec.decided] + [""]
    lines += ["## Sources", ""]
    for n in names:
        if n in rec.sources:
            ref = f" ({rec.ref})" if rec.ref and n == m.primary.name else ""
            lines.append(f"- {n}: {rec.sources[n]}{ref}.")
        else:
            lines.append(f"- {n}: no row joined ({rec.absent.get(n, 'not found')}).")
    lines += ["", f"Listed in [[{moc_stem(plan)}]]."]
    body = "\n".join(lines) + "\n"

    differing = [a for a in rec.values if a in rec.conflicts or a in rec.decided]
    n_conf = len(differing)
    both = n_conf + len(rec.agreed) + len(rec.precision_only)
    summary = (f"{rec.title}: {e.type} record {rec.key_id} from {m.primary.name}"
               + (f", group {rec.group}" if rec.group else "") + ". "
               + (f"Also in {', '.join(n for n in present if n != m.primary.name)}. " if len(present) > 1
                  else "No other source has it. ")
               + (f"{n_conf} of {both} value(s) both report differ: {', '.join(differing)}."
                  if n_conf else (f"The sources agree on the {both} value(s) they both report." if both else "")))
    kws = fit_keywords([rec.title, *[v for f, v in rec.fields.items() if f in e.id], rec.group, e.type,
                        *present, *[unitless(a) for a in differing]])
    fm: list[tuple[str, str]] = [
        ("title", q(rec.title)), ("id", record_id(plan, rec)), ("type", q(e.type)), ("updated", updated),
        ("tags", flow(e.tags or [e.type])), ("status", "to-confirm" if rec.conflicts else "sourced"),
        ("summary", f'"{fit_summary(summary)}"'), ("keywords", flow(kws)),
        ("entities", f"\n  - {{name: {q(rec.title)}, type: {q(plan.mapping.raw.get('entity', {}).get('entity_type') or 'product')}}}"),
        ("relations", "[]"), ("links", flow([moc_stem(plan)])),
        ("source_ref", q(rec.ref or rec.origin)), ("sources", flow(present)),
    ]
    for f, v in rec.fields.items():
        if v and _KEY.fullmatch(f) and f not in _RESERVED and f != "description":
            fm.append((f, q(v)))
    if rec.conflicts:
        fm.append(("values_by_source", flow_map({a: rec.values[a] for a in rec.conflicts})))
    return note_text(fm, body)


def moc_note(plan: Plan, updated: str, note_id: str) -> str:
    e = plan.mapping.entity
    by_group: dict[str, list[Record]] = {}
    for r in plan.records:
        by_group.setdefault(r.group or "", []).append(r)
    lines = [f"# {e.type} records", "",
             f"{len(plan.records)} record(s) from {plan.mapping.primary.name}, reconciled with "
             f"{', '.join(s.name for s in plan.mapping.secondary)}. "
             f"{sum(1 for r in plan.records if r.conflicts)} to confirm. Decisions and join problems: [[Open questions]].", ""]
    for g in sorted(by_group, key=str.casefold):
        if g:
            lines += [f"## {g}", ""]
        for r in sorted(by_group[g], key=lambda r: r.title.casefold()):
            link = f"[[{r.stem}|{r.title}]]" if r.title != r.stem else f"[[{r.stem}]]"
            lines.append(f"- {link}" + (" (to confirm)" if r.conflicts else ""))
        lines.append("")
    stems = [r.stem for r in sorted(plan.records, key=lambda r: r.stem.casefold())]
    title = moc_stem(plan)
    fm = [("title", q(title)), ("id", note_id), ("type", "moc"), ("updated", updated),
          ("tags", flow(["moc"])), ("status", "sourced"),
          ("summary", '"' + fit_summary(f"Map of the {len(plan.records)} {e.type} records written by mosaix reconcile "
                                        f"from {plan.mapping.primary.name}" + (f", grouped by {e.group}." if e.group else ".")) + '"'),
          ("keywords", flow(fit_keywords([e.type, "map of content", plan.mapping.primary.name, "records"]))),
          ("entities", f"\n  - {{name: {q(plan.mapping.primary.name)}, type: document}}"),
          ("relations", "[]"), ("links", flow(stems + ["Open questions"]))]
    return note_text(fm, "\n".join(lines))


def scaffold(plan: Plan, updated: str, need: set[str]) -> dict[str, str]:
    """The notes a vault must have (§5): meta note, map of content, ledger. Only those missing."""
    e, m = plan.mapping.entity, plan.mapping
    etype = m.raw.get("entity", {}).get("entity_type") or "product"
    base = {"person", "company", "product", "project", "tool", "place", "document", "event"}
    fields = sorted({f for r in plan.records for f, v in r.fields.items()
                     if v and _KEY.fullmatch(f) and f not in _RESERVED and f != "description"})
    srcs = ", ".join(f"`{s.name}`" for s in m.sources)
    out: dict[str, str] = {}
    ns = f"reconcile/{e.type}/{m.primary.name}"
    if "meta" in need:
        fm = [("title", "Conventions"), ("id", crud.stable_id(ns, "meta")), ("type", "meta"), ("updated", updated),
              ("tags", flow(sorted({"moc", "meta", "ledger", *(e.tags or [e.type])}))), ("status", "sourced"),
              ("summary", f'"{fit_summary(f"Meta note of a vault written by mosaix reconcile: {e.type} records from {len(m.sources)} sources, the reliability key and values_by_source.")}"'),
              ("keywords", flow(fit_keywords(["conventions", "meta note", "reliability", e.type]))),
              ("entities", "".join(f"\n  - {{name: {q(s.name)}, type: document}}" for s in m.sources)),
              ("relations", "[]"), ("links", flow(["Home", "Open questions"])), ("mosaix", '"2.0"'),
              ("reliability", "{key: status, values: [sourced, to-confirm, superseded]}")]
        if etype not in base:
            fm.append(("entity_types", flow([etype])))
        if fields:
            fm.append(("domain_keys", "{" + ", ".join(f"{f}: string" for f in fields) + "}"))
        out[META_REL] = note_text(fm, (
            f"# Conventions\n\nFolders: `{e.folder}/` one note per {e.type} record of `{m.primary.name}`; "
            f"`_meta/` this note and the ledger.\n\nSources: {srcs}. A value both sources report and that "
            "differs is kept under each source in `values_by_source`, and the note is `status: to-confirm`. "
            f"Values are compared with the rule `{m.precision}`: a value that is only less precise "
            "(0.82 for 0.818) is not a disagreement.\n\nA decision is recorded in the ledger; the note it "
            "changes is saved as a new version and the old one stays, marked superseded (R7).\n\n"
            "Map of content: [[Home]]. Ledger: [[Open questions]].\n"))
    if "moc" in need:
        fm = [("title", "Home"), ("id", crud.stable_id(ns, "home")), ("type", "moc"), ("updated", updated),
              ("tags", flow(["moc"])), ("status", "sourced"),
              ("summary", f'"{fit_summary(f"Entry point of the vault: the map of the {e.type} records, the conventions and the ledger of open questions.")}"'),
              ("keywords", flow(fit_keywords(["home", "map of content", e.type, "ledger", "conventions"]))),
              ("entities", f"\n  - {{name: {q(m.primary.name)}, type: document}}"),
              ("relations", "[]"), ("links", flow([moc_stem(plan), "Conventions", "Open questions"]))]
        out[HOME_REL] = note_text(fm, f"# Home\n\n- [[{moc_stem(plan)}]]\n- [[Conventions]]\n- [[Open questions]]\n")
    return out


# ── the ledger ──────────────────────────────────────────────────────────────

def split_ledger(body: str) -> tuple[str, list[tuple[str, str]]]:
    """(text before the first entry, [(heading, text)]) of a ledger body."""
    head, entries, cur, buf = [], [], None, []
    for line in body.split("\n"):
        if line.startswith("## "):
            if cur is not None:
                entries.append((cur, "\n".join(buf).strip("\n")))
            cur, buf = line[3:].strip(), []
        elif cur is None:
            head.append(line)
        else:
            buf.append(line)
    if cur is not None:
        entries.append((cur, "\n".join(buf).strip("\n")))
    return "\n".join(head).strip("\n"), entries


def entry_id(heading: str) -> str | None:
    m = TOOL_ENTRY.search(heading)
    return m.group(1) if m else None


def entry_status(text: str) -> str:
    found = re.findall(r"\bstatus\s*:\s*([\w-]+)", text, re.IGNORECASE)
    return found[-1].casefold() if found else "open"


def problem_id(p: Problem) -> str:
    return "p-" + hashlib.sha1(f"{p.kind}|{p.source}|{p.key}|{p.detail if not p.key else ''}".encode("utf-8")).hexdigest()[:10]


_PROBLEM_TITLES = {
    "ambiguous": "Ambiguous join", "orphan_row": "Row matching no record", "duplicate_id": "Duplicate id",
    "missing_key": "Row without its key", "missing_column": "Missing column",
    "swapped_columns": "Columns that look exchanged", "name_taken": "File name already used",
    "record_gone": "Record no longer in the source",
}


def ledger_entries(plan: Plan, stems: dict[str, str]) -> dict[str, tuple[str, str]]:
    """id → (heading, text) for every decision and join problem of the plan."""
    out: dict[str, tuple[str, str]] = {}
    for g in plan.groups():
        where = f"{g.parent}: " if g.parent else ""
        lines = [f"{len(g.values)} value(s) of {g.quantity} differ between {' and '.join(g.sources)}"
                 + (f" on {g.parent}" if g.parent else "") + ". Both are kept in `values_by_source`; "
                 "decide which holds.", ""]
        for v in g.values:
            for src, val in v["values"].items():
                lines.append(f"- [[{stems.get(v['record'], v['title'])}]] · {v['attribute']} = {val}; source: {src}")
        lines.append("- Status: open")
        out[g.id] = (f"{where}{g.quantity} · {g.id}", "\n".join(lines))
    for p in plan.problems:
        pid = problem_id(p)
        lines = [p.detail + ".", ""]
        if p.kind == "orphan_row" and p.candidates:
            lines.append("- Closest keys, not joined: " + "; ".join(p.candidates))
        elif p.candidates:
            lines += [f"- {c}" for c in p.candidates]
        if p.records:
            lines.append("- Records: " + ", ".join(f"[[{stems.get(r, r)}]]" for r in p.records[:20])
                         + (f" and {len(p.records) - 20} more" if len(p.records) > 20 else ""))
        lines.append(f"- source: {p.source}")
        lines.append("- Status: open")
        key = f" {p.key}" if p.key else ""
        out[pid] = (f"{_PROBLEM_TITLES.get(p.kind, p.kind)}:{key} · {pid}", "\n".join(lines))
    return out


def _with_lines(text: str, lines: list[str]) -> str:
    """An entry's text with `lines` (decisions, reopenings) put back before its status."""
    if not lines:
        return text
    out = text.split("\n")
    at = next((i for i, x in enumerate(out) if re.match(r"(?i)^- Status:", x)), len(out))
    return "\n".join(out[:at] + lines + out[at:])


def merge_ledger(existing_body: str | None, entries: dict[str, tuple[str, str]], today: str) -> tuple[str, dict]:
    """The ledger body after this run, and what changed. Entries without a tool id are a
    person's: kept as they are. A tool entry already closed is kept as it is. An open tool
    entry the plan no longer has is closed with a dated line."""
    head, old = split_ledger(existing_body or "# Open questions\n")
    if not head.strip():
        head = "# Open questions"
    counts = {"opened": 0, "kept": 0, "closed": 0, "decided": 0, "reopened": 0}
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for heading, text in old:
        eid = entry_id(heading)
        if eid is None:
            out.append((heading, text))
            continue
        seen.add(eid)
        carried = [x for x in text.split("\n") if CARRIED.match(x)]
        if entry_status(text) in CLOSED:
            fresh = [x for x in entries.get(eid, ("", ""))[1].split("\n") if x.startswith("- [[")]
            if any(x not in text for x in fresh):      # the sources say something it did not have
                out.append((entries[eid][0], _with_lines(entries[eid][1], carried + [
                    f"- {today}: reopened: the sources give values this entry did not have when it was closed."])))
                counts["reopened"] += 1
            else:
                out.append((heading, text))
                counts["decided"] += 1
        elif eid in entries:
            out.append((entries[eid][0], _with_lines(entries[eid][1], carried)))
            counts["kept"] += 1
        else:
            text = re.sub(r"(?im)^- Status:\s*open\s*$",
                          f"- {today}: no longer in the sources.\n- Status: closed", text)
            out.append((heading, text))
            counts["closed"] += 1
    for eid, entry in entries.items():
        if eid not in seen:
            out.append(entry)
            counts["opened"] += 1
    body = head + "\n\n" + "\n\n".join(f"## {h}\n\n{t}" for h, t in out) + "\n"
    return body, counts


def ledger_note(plan: Plan, existing: str | None, body: str, updated: str) -> str:
    if existing is not None:
        fm_raw = existing.split("\n---", 1)[0]
        fm_raw = re.sub(r"(?m)^updated:.*$", f"updated: {updated}", fm_raw)
        fm_raw = re.sub(r"(?m)^rev:.*$", f'rev: "{rev_of(body)}"', fm_raw)
        return fm_raw + "\n---\n" + body.rstrip() + "\n"
    e, m = plan.mapping.entity, plan.mapping
    fm = [("title", "Open questions"), ("id", crud.stable_id(f"reconcile/{e.type}/{m.primary.name}", "ledger")),
          ("type", "ledger"), ("updated", updated), ("tags", flow(["meta", "ledger"])), ("status", "sourced"),
          ("summary", f'"{fit_summary("Ledger of what the sources leave open: values they report differently, and rows the join could not decide. A person decides; the tool records.")}"'),
          ("keywords", flow(fit_keywords(["open questions", "ledger", "to-confirm", "join problems"]))),
          ("entities", "".join(f"\n  - {{name: {q(s.name)}, type: document}}" for s in m.sources)),
          ("relations", "[]"), ("links", flow(["Conventions", "Home"]))]
    return note_text(fm, body)


# ── apply ───────────────────────────────────────────────────────────────────

def _read(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except FileNotFoundError:
        return None


def _fm_of(text: str) -> dict:
    fm, _ = _audit.parse_frontmatter(text)
    return _audit.normalise(dict(fm or {}))


def _same_but_date(a: str, b: str) -> bool:
    strip = lambda t: re.sub(r"(?m)^updated:.*$", "", t, count=1)
    return strip(a) == strip(b)


def _vault_needs(root: Path) -> set[str]:
    """Which of the notes a vault must have are missing: meta, moc, ledger."""
    need = {"meta", "moc", "ledger"}
    if not root.is_dir():
        return need
    from ..query.model import VaultData
    data = VaultData(root)
    if data.meta:
        need.discard("meta")
    for r in data.records.values():
        if r.type == "moc" and r.stem.casefold() in _audit.MOC_NAMES or r.stem.casefold() in _audit.MOC_NAMES:
            need.discard("moc")
        if r.stem.casefold() in _audit.LEDGER_NAMES or r.type == "ledger":
            need.discard("ledger")
    return need


def find_ledger(root: Path) -> str:
    """The ledger of a vault, as a vault-relative path; the default path when there is none."""
    if root.is_dir():
        from ..query.model import VaultData
        for rel, r in sorted(VaultData(root).records.items()):
            if not r.superseded and (r.stem.casefold() in _audit.LEDGER_NAMES or r.type == "ledger"):
                return rel
    return LEDGER_REL


def _gone(plan: Plan, root: Path) -> list[Problem]:
    """Notes written from the primary source whose record is no longer in it. They are kept."""
    e, primary = plan.mapping.entity, plan.mapping.primary.name
    folder = root / e.folder
    if not folder.is_dir():
        return []
    mine = {record_rel(plan, r) for r in plan.records}
    out = []
    for p in sorted(folder.glob("*.md")):
        rel = p.relative_to(root).as_posix()
        if rel in mine or re.search(r"_superseded(_\d+)?$", p.stem):
            continue
        fm = _fm_of(_read(p) or "")
        srcs = fm.get("sources")
        if str(fm.get("type")) != e.type or str(fm.get("status")) == "superseded" \
                or not isinstance(srcs, list) or primary not in [str(s) for s in srcs]:
            continue
        out.append(Problem("record_gone", primary, key=p.stem, records=[p.stem],
                           detail=f"{rel} was written from {primary}, and no record there has its id now: "
                                  f"the note is kept, not deleted"))
    return out


def render(plan: Plan, vault: Path | str, today: str | None = None) -> tuple[dict[str, str], dict]:
    """The files a run would write (path → text) and the counts, without writing anything."""
    root = Path(vault)
    today = today or datetime.date.today().isoformat()
    files: dict[str, str] = {}
    ledger_rel = find_ledger(root)
    old_ledger = _read(root / ledger_rel)
    old_body = old_ledger.split("\n---\n", 1)[1] if old_ledger and "\n---\n" in old_ledger else None
    decisions = apply_decisions(plan, read_decisions(old_body))     # what a person already decided holds
    counts = {"created": 0, "updated": 0, "unchanged": 0, "name_taken": 0}
    taken: list[Problem] = []
    stems = {r.key_id: r.stem for r in plan.records}
    written: list[Record] = []
    for rec in plan.records:
        rel = record_rel(plan, rec)
        old = _read(root / rel)
        if old is None:
            files[rel] = record_note(plan, rec, today)
            counts["created"] += 1
            written.append(rec)
            continue
        old_fm = _fm_of(old)
        if str(old_fm.get("id") or "") != record_id(plan, rec):
            taken.append(Problem("name_taken", plan.mapping.primary.name, key=rel, records=[rec.key_id],
                                 detail=f"{rel} exists and is another note (id {old_fm.get('id')}): "
                                        f"the record {rec.key_id} was not written"))
            counts["name_taken"] += 1
            continue
        written.append(rec)
        new = record_note(plan, rec, str(old_fm.get("updated") or today))
        if new == old:
            counts["unchanged"] += 1
        else:
            files[rel] = record_note(plan, rec, today)
            counts["updated"] += 1
    plan.problems.extend(taken)
    plan.problems.extend(_gone(plan, root))

    def keep_date(rel: str, make) -> None:
        old = _read(root / rel)
        if old is not None:
            same = make(str(_fm_of(old).get("updated") or today))
            if same == old:
                return
        files[rel] = make(today)

    need = _vault_needs(root)
    moc_rel = f"{moc_stem(plan)}.md"
    old_moc = _read(root / moc_rel)
    moc_id = str(_fm_of(old_moc).get("id")) if old_moc else crud.stable_id(
        f"reconcile/{plan.mapping.entity.type}/{plan.mapping.primary.name}", "moc")
    shown = Plan(plan.mapping, written, plan.problems, plan.stats, plan.unmapped)
    keep_date(moc_rel, lambda d: moc_note(shown, d, moc_id))
    for rel, text in scaffold(plan, today, need - {"ledger"}).items():
        files[rel] = text
    body, lcounts = merge_ledger(old_body, ledger_entries(plan, stems), today)
    if old_ledger is None or body.rstrip() != (old_body or "").rstrip():
        files[ledger_rel] = ledger_note(plan, old_ledger, body, today)
    return files, {**counts, **decisions, "ledger": lcounts, "ledger_path": ledger_rel, "files_written": len(files)}


def apply(plan: Plan, vault: Path | str, today: str | None = None, check: bool = True) -> dict:
    """Write the plan into `vault` and return the report. All the files or none.

    `today` is the date written in `updated` of the notes that change (default: today). With
    `check` the reference checker runs on the vault afterwards and its verdict is in the report
    (`conformant`, `errors`, `warnings`)."""
    root = Path(vault)
    t0 = time.perf_counter()
    files, counts = render(plan, root, today)
    t1 = time.perf_counter()
    root.mkdir(parents=True, exist_ok=True)
    if files:
        versions = {rel: file_version(root / rel) for rel in files if (root / rel).exists()}
        crud.write_batch(root, files, if_versions=versions)
    t2 = time.perf_counter()
    report = {**plan.report(), "vault": str(root), "notes": counts,
              "seconds": {"render": round(t1 - t0, 3), "write": round(t2 - t1, 3)}}
    report["counts"]["problems"] = len(plan.problems)
    if check:
        from ..validator import validate_vault
        rep = validate_vault(root)
        report["checker"] = {"conformant": rep.conformant, "errors": len(rep.errors), "warnings": len(rep.warnings),
                             "first_errors": [f"[{i.code}] {i.message}" for i in rep.errors[:10]]}
        report["seconds"]["check"] = round(time.perf_counter() - t2, 3)
    return report
