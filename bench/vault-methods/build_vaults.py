"""Build the vaults of the vault-methods benchmark from one Mosaix corpus (PROTOCOL.md, section 3).

Every vault is written from the same reconciled records: the Mosaix vault of
`bench/rag-vs-mosaix` (item, attribute, value per source, catalogue page). The join between a
catalogue row and an ERP item is the Mosaix import's and is given to every vault. Only how the
knowledge is written changes.

  M0   plain Markdown, one source per note (Obsidian style): the item note has the ERP value, the
       catalogue value stays on the catalogue page note
  M2   plain Markdown, honest: both values with their source in the item's table, no state
  BM   Basic Memory: observations `- [category] content (context)` and relations
       `- relation_type [[Target]]` (NOTE-FORMAT.md and the knowledge format docs, checked 2026-12-11)
  OKF  Open Knowledge Format v0.3: `type` frontmatter, `sources`, per-claim footnotes, standard
       Markdown links (SPEC.md v0.3, sections 2, 3, 5, 6, checked 2026-12-11)
  MX   Mosaix with atomic notes: each catalogue page split into one note per printed fact
       (construction, standards, temperature, applications, features, one per size row); the page
       becomes a composed document (type: document, fragments); every knowledge note gets
       `question`
  MXp  control: the frozen Mosaix vault, catalogue pages whole, declared a payload folder

Deterministic, no network, no paid calls. Writes `<out>/<vault>/` and `<out>/manifest.json`.

Usage:
  python build_vaults.py --corpus ../rag-vs-mosaix/corpus-synth --out vaults-synth
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))

from mosaix_mcp.vault import parse_frontmatter  # noqa: E402
from synthetic_corpus import fit_keywords, fit_summary, flow, q, ulid  # noqa: E402

VAULTS = ("M0", "M2", "BM", "OKF", "MX", "MXp")
ERP, CAT = "ERP API", "catalogue 2022"
UPDATED = "2026-09-30"
ORDERING = "Catalogue 2022 - ordering and table conventions"
KNOWLEDGE = ("notes/", "catalogue_pdf/")          # what every vault carries
ATOMIC_MAX_CHARS = 1500

WIKI = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]")


# ------------------------------------------------------------------------------------------------
# reading the source vault

def split(text: str) -> tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    return (m.group(1), m.group(2)) if m else ("", text)


class Note:
    def __init__(self, rel: str, text: str):
        self.rel, self.text = rel, text
        self.fm_text, self.body = split(text)
        fm, _ = parse_frontmatter(text)
        self.fm = fm or {}
        self.stem = Path(rel).stem
        self.title = str(self.fm.get("title") or self.stem)
        self.type = str(self.fm.get("type") or "")

    @property
    def folder(self) -> str:
        parts = self.rel.split("/")
        return "/".join(parts[:2]) if parts[0] == "notes" else parts[0]

    @property
    def is_page(self) -> bool:
        return self.rel.startswith("catalogue_pdf/") and "Technical information" not in self.stem

    @property
    def vbs(self) -> dict:
        return self.fm.get("values_by_source") or {}


def load(vault: Path) -> dict[str, Note]:
    notes = {}
    for p in sorted(vault.rglob("*.md")):
        rel = p.relative_to(vault).as_posix()
        if rel.startswith("."):
            continue
        notes[rel] = Note(rel, p.read_text(encoding="utf-8"))
    return notes


def resolver(notes: dict[str, Note]):
    by = {}
    for n in notes.values():
        by.setdefault(n.stem, n)
        by.setdefault(n.title, n)
    return lambda target: by.get(target.strip())


def blocks(body: str) -> list[str]:
    return [b.strip("\n") for b in re.split(r"\n\s*\n", body) if b.strip()]


def is_prose(b: str) -> bool:
    return not b.lstrip().startswith(("#", "|", "-", "!", "*"))


def table_of(block: str) -> list[list[str]]:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in block.splitlines()
            if ln.strip().startswith("|")]
    return [r for r in rows if not all(set(c) <= set("-: ") for c in r)]


def sections(body: str) -> tuple[list[str], dict[str, list[str]]]:
    """Blocks before the first H2, and the bullet lines of each H2 section."""
    head, secs, cur = [], {}, None
    for b in blocks(body):
        m = re.match(r"^## (.+)$", b.splitlines()[0])
        if m:
            cur = m.group(1).strip()
            secs[cur] = [ln for ln in b.splitlines()[1:] if ln.strip()]
            continue
        if cur is None:
            head.append(b)
        else:
            secs[cur] += [ln for ln in b.splitlines() if ln.strip()]
    return head, secs


def unit_split(attr: str) -> tuple[str, str]:
    m = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", attr)
    return (m.group(1), m.group(2)) if m else (attr, "")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def two_col(rows: list[list[str]]) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in rows[1:] if len(r) >= 2]


def values_cell(vals: dict, fmt) -> str:
    return "; ".join(fmt(str(v), src) for src, v in vals.items())


# ------------------------------------------------------------------------------------------------
# M0 and M2: plain Markdown

def plain(n: Note, honest: bool, res) -> str:
    head, secs = sections(n.body)
    out = []
    for b in head:
        rows = table_of(b) if b.startswith("|") else []
        if rows and rows[0][0] == "attributo" and n.vbs:
            seen = set()
            lines = ["| attribute | value |", "|---|---|"]
            for k, v in two_col(rows):
                if k in n.vbs:
                    seen.add(k)
                    v = (values_cell(n.vbs[k], lambda x, s: f"{x} ({s})") if honest
                         else str(n.vbs[k].get(ERP, v)))
                lines.append(f"| {k} | {v} |")
            for k, vals in n.vbs.items():
                if k not in seen:
                    v = (values_cell(vals, lambda x, s: f"{x} ({s})") if honest else vals.get(ERP))
                    if v:
                        lines.append(f"| {k} | {v} |")
            b = "\n".join(lines)
        elif rows and rows[0][0] in ("campo", "attributo"):
            b = "\n".join(["| field | value |" if rows[0][0] == "campo" else "| attribute | value |",
                           "|---|---|"] + [f"| {k} | {v} |" for k, v in two_col(rows)])
        out.append(b)
    names = {"Unione API / catalogo": "Catalogue page", "Collegati": "Links"}
    for h, lines in secs.items():
        out.append(f"## {names.get(h, h)}\n\n" + "\n".join(lines))
    tags = n.fm.get("tags") or []
    fm = f"---\ntags: {flow(tags)}\n---\n" if tags else ""
    return fm + "\n\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------------------------------------------
# BM: Basic Memory

def bm(n: Note, res) -> str:
    head, secs = sections(n.body)
    body, obs = [], []
    for b in head:
        rows = table_of(b) if b.startswith("|") else []
        if rows and rows[0][0] in ("campo", "attributo"):
            seen = set()
            for k, v in two_col(rows):
                name, unit = unit_split(k)
                if k in n.vbs:
                    seen.add(k)
                    for src, sv in n.vbs[k].items():
                        obs.append(f"- [{slug(name)}] {sv} {unit} ({src})".replace("  ", " "))
                else:
                    obs.append(f"- [{slug(name)}] {v} {unit}".rstrip())
            for k, vals in n.vbs.items():
                if k not in seen and rows[0][0] == "attributo":
                    name, unit = unit_split(k)
                    for src, sv in vals.items():
                        obs.append(f"- [{slug(name)}] {sv} {unit} ({src})".replace("  ", " "))
        else:
            body.append(b)
    rels, done = [], set()
    for r in n.fm.get("relations") or []:
        if isinstance(r, dict) and r.get("to"):
            t = res(str(r["to"]))
            title = t.title if t else str(r["to"])
            rels.append(f"- {slug(str(r['type']))} [[{title}]]")
            done.add(title)
    for h, lines in secs.items():
        rtype = "printed_in" if h.startswith("Unione") else "relates_to"
        for ln in lines:
            for m in WIKI.finditer(ln):
                t = res(m.group(1))
                title = t.title if t else (m.group(2) or m.group(1))
                if title not in done:
                    rels.append(f"- {rtype} [[{title}]]")
                    done.add(title)
    if obs:
        body.append("## Observations\n\n" + "\n".join(obs))
    if rels:
        body.append("## Relations\n\n" + "\n".join(rels))
    permalink = slug(n.rel[:-3].replace("/", " ")).replace("_", "-")
    fm = (f"---\ntitle: {q(n.title)}\ntype: {q(n.type or 'note')}\npermalink: {permalink}\n"
          f"tags: {flow(n.fm.get('tags') or [])}\n---\n")
    return fm + "\n\n".join(body).rstrip() + "\n"


# ------------------------------------------------------------------------------------------------
# OKF: Open Knowledge Format v0.3

def ystr(s) -> str:
    return json.dumps(str(s), ensure_ascii=False)   # a JSON string is a YAML 1.2 string


def okf_link(frm: str, to: Note, text: str) -> str:
    depth = frm.count("/")
    rel = "../" * depth + to.rel
    return f"[{text}]({quote(rel)})"


def okf(n: Note, res) -> str:
    head, secs = sections(n.body)
    ids = {ERP: "erp-api", CAT: "catalogue-2022"}
    pages = []
    for ln in secs.get("Unione API / catalogo", []):
        for m in WIKI.finditer(ln):
            t = res(m.group(1))
            if t:
                pages.append(t)
    used = set()
    out = []
    for b in head:
        rows = table_of(b) if b.startswith("|") else []
        if rows and rows[0][0] in ("campo", "attributo"):
            lines = ["| field | value |" if rows[0][0] == "campo" else "| attribute | value |", "|---|---|"]
            seen = set()
            for k, v in two_col(rows):
                if k in n.vbs:
                    seen.add(k)
                    v = values_cell(n.vbs[k], lambda x, s: f"{x}[^{ids[s]}]")
                    used |= set(n.vbs[k])
                lines.append(f"| {k} | {v} |")
            if rows[0][0] == "attributo":
                for k, vals in n.vbs.items():
                    if k not in seen:
                        lines.append(f"| {k} | {values_cell(vals, lambda x, s: f'{x}[^{ids[s]}]')} |")
                        used |= set(vals)
            b = "\n".join(lines)
        out.append(b)
    names = {"Unione API / catalogo": "Catalogue page", "Collegati": "Related"}
    for h, lines in secs.items():
        items = []
        for ln in lines:
            m = WIKI.search(ln)
            t = res(m.group(1)) if m else None
            items.append(f"- {okf_link(n.rel, t, t.title)}" if t else ln)
        out.append(f"## {names.get(h, h)}\n\n" + "\n".join(items))
    sources = []
    if n.fm.get("source_ref"):
        sid = "catalogue-2022" if n.rel.startswith("catalogue_pdf/") else "erp-api"
        sources.append((sid, str(n.fm["source_ref"]), CAT if sid == "catalogue-2022" else ERP))
    for p in pages:
        sources.append(("catalogue-2022", "/" + quote(p.rel), CAT))
    if used:
        notes = []
        for src in (ERP, CAT):
            if src in used:
                where = next((r for i, r, _ in sources if i == ids[src]), "")
                notes.append(f"[^{ids[src]}]: {src}, {where.lstrip('/')}")
        out.append("\n".join(notes))
    prose = next((b for b in head if is_prose(b) and not b.startswith("#")), "")
    desc = re.split(r"(?<=\.)\s", prose.strip(), maxsplit=1)[0] if prose else ""
    fm = [f"type: {ystr(n.type or 'concept')}", f"title: {ystr(n.title)}"]
    if desc:
        fm.append(f"description: {ystr(desc)}")
    if n.fm.get("tags"):
        fm.append("tags: [" + ", ".join(ystr(t) for t in n.fm["tags"]) + "]")
    seen_ids = set()
    if sources:
        fm.append("sources:")
        for sid, r, title in sources:
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
            fm.append(f"  - {{id: {ystr(sid)}, resource: {ystr(r)}, title: {ystr(title)}}}")
    return "---\n" + "\n".join(fm) + "\n---\n" + "\n\n".join(out).rstrip() + "\n"


OKF_INDEX = """---
okf_version: "0.3"
title: "Synthetic hose range"
description: "The synthetic hose range of the vault-methods benchmark: ERP items and the 2022 catalogue."
---
# Synthetic hose range

* [Items, families, standards, chapters, applications](notes/) - one concept per item and per family
* [Catalogue 2022](catalogue_pdf/) - the 2022 catalogue, one concept per page
"""


# ------------------------------------------------------------------------------------------------
# MX: Mosaix with atomic catalogue notes

QUESTION = {
    "item": "What are the specifications of the item {t}?",
    "family": "What is the {t} hose family?",
    "norm": "What does the standard {t} cover?",
    "chapter": "Which hose families does the chapter {t} group?",
    "application": "Which hoses are used in {t}?",
    "technical": "What does the 2022 catalogue's page on {t} say?",
}


def rev(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]


def with_question(fm_text: str, question: str) -> str:
    assert question.endswith("?") and '"' not in question
    lines = fm_text.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("summary:"))
    return "\n".join(lines[:i] + [f"question: {q(question)}"] + lines[i:])


def set_rev(fm_text: str, body: str) -> str:
    return re.sub(r'^rev: .*$', f'rev: "{rev(body)}"', fm_text, count=1, flags=re.M)


def mx_note(fm: list[tuple[str, str]], body: str) -> str:
    fm = fm + [("rev", f'"{rev(body)}"')]
    lines = [f"{k}:{v}" if v.startswith("\n") else f"{k}: {v}" for k, v in fm]
    return "---\n" + "\n".join(lines) + "\n---\n" + body.rstrip() + "\n"


def size_key(size_field: str) -> str:
    """Item size field -> the catalogue row's first cell: '-16 (1 in, DN 25)' -> '-16',
    '1 1/2 in (ID 38 mm)' -> '1 1/2"'."""
    s = size_field.strip()
    if s.startswith("-"):
        return s.split()[0]
    return s.split(" in")[0] + '"'


def split_page(n: Note, rnd: random.Random, items_by_row: dict | None = None
               ) -> tuple[list[tuple[str, str]], str, dict[str, str]]:
    """The page's atomic notes [(title, text)], the page rewritten as a composed document, and
    {row size: row note title}. A row note links the ERP items the import matched to it."""
    items_by_row = items_by_row or {}
    head, secs = sections(n.body)
    fam = re.sub(r"^# ", "", head[0]).strip()
    page_no = re.search(r"p(\d+)", n.stem).group(1)
    page = f"p. {int(page_no)}"
    src = str(n.fm.get("source_ref") or f"catalogue-2022#p{page_no}")
    prose = [b for b in head[1:] if is_prose(b) and not b.startswith("Ordering:")]
    bullets = [b for b in head[1:] if b.startswith("- ")]
    tables = [table_of(b) for b in head[1:] if b.startswith("|")]
    what = next((b for b in prose if not re.match(r"^(Tube|Standards|Applications|In this chapter):", b)), "")
    tube = next((b for b in prose if b.startswith("Tube:")), "")
    stds = next((b for b in prose if b.startswith("Standards:")), "")
    apps = next((b for b in prose if b.startswith("Applications:")), "")
    std_part, temp_part = (stds.split(" Temperature range:", 1) + [""])[:2]

    def make(suffix, kind_q, para, summary, kws, items=()):
        title = f"{n.stem} - {suffix}"
        item_lines = "".join(f"- [[{st}|{ti}]]\n" for st, ti in items)
        body = (f"# {fam}: {suffix} (catalogue 2022, {page})\n\n{para.strip()}\n\n## Collegati\n\n"
                f"- [[{fam}]]\n- [[{n.stem}]]\n{item_lines}")
        fm = [("title", q(title)), ("id", ulid(rnd)), ("type", "excerpt"), ("updated", UPDATED),
              ("tags", "[catalogue]"), ("status", "sourced"), ("question", q(kind_q)),
              ("summary", q(fit_summary(summary, "As printed in the 2022 catalogue, converted from the PDF."))),
              ("keywords", flow(fit_keywords(kws, [fam.lower(), "catalogue 2022", "hose", "printed values"]))),
              ("entities", f"\n  - {{name: {q(fam)}, type: product}}\n  - {{name: {CAT}, type: document}}"),
              ("relations", f"\n  - {{from: {q(title)}, type: part of, to: {q(n.stem)}}}"),
              ("links", flow([fam, n.stem] + [st for st, _ in items])), ("source_ref", q(src))]
        return title, mx_note(fm, body)

    out = []
    if what or tube:
        out.append(make("construction", f"How does the 2022 catalogue describe the construction of {fam}?",
                        f"{what.strip()} {tube.strip()}".strip(),
                        f"How the 2022 catalogue describes {fam} ({page}): purpose, tube, reinforcement and cover.",
                        ["construction", "tube", "reinforcement", "cover"]))
    if std_part:
        out.append(make("standards", f"Which standards does the 2022 catalogue print for {fam}?",
                        std_part.strip(),
                        f"Standards printed for {fam} in the 2022 catalogue ({page}).",
                        ["standards", "norms", "compliance"]))
    if temp_part:
        out.append(make("temperature range", f"Which temperature range does the 2022 catalogue print for {fam}?",
                        "Temperature range:" + temp_part.rstrip(),
                        f"Temperature range printed for {fam} in the 2022 catalogue ({page}): minimum and maximum.",
                        ["temperature range", "max temperature", "min temperature"]))
    if apps:
        out.append(make("applications", f"Which applications does the 2022 catalogue print for {fam}?",
                        apps, f"Applications printed for {fam} in the 2022 catalogue ({page}).",
                        ["applications", "uses", "industries"]))
    listing = next((b for b in prose if b.startswith("In this chapter:")), "")
    if listing:
        out.append(make("families in this chapter", f"Which families does the 2022 catalogue print in the chapter {fam}?",
                        listing, f"Hose families printed in the chapter {fam} of the 2022 catalogue ({page}).",
                        ["chapter", "families", "contents"]))
    if bullets:
        out.append(make("features", f"Which features does the 2022 catalogue list for {fam}?",
                        "\n".join(bullets), f"Features listed for {fam} in the 2022 catalogue ({page}).",
                        ["features", "safety factor", "fluids"]))
    rows_map = {}
    for t in tables:
        header = t[0]
        for r in t[1:]:
            size = r[0].replace('"', " in")
            suffix = "size " + size.replace("/", "\u2044")   # fraction slash: "/" cannot be in a file name
            title = f"{n.stem} - {suffix}"
            body_rows = "\n".join(f"| {h} | {v} |" for h, v in zip(header, r))
            para = f"| printed column | value |\n|---|---|\n{body_rows}"
            out.append(make(suffix, f"What does the 2022 catalogue print for {fam} size {size}?", para,
                            f"Values printed for {fam} size {size} in the 2022 catalogue ({page}): "
                            + ", ".join(header[1:6]) + ".",
                            ["size " + size, "printed values", "pressure", "diameter", "weight"],
                            items=items_by_row.get((n.stem, r[0]), [])))
            rows_map[r[0]] = title
    # the page itself: a composed document, links only
    frags = [t for t, _ in out] + ([ORDERING] if "Ordering:" in n.body else [])
    body = (f"# {n.title}\n\nPage {int(page_no)} of the 2022 catalogue as atomic notes, in print order.\n\n"
            + "\n".join(f"- [[{f}]]" for f in frags) + "\n")
    lines = n.fm_text.splitlines()
    keep = []
    for ln in lines:
        k = ln.split(":", 1)[0]
        if k == "type":
            ln = "type: document"
        if k in ("links",):
            ln = f"links: {flow(frags)}"
            keep.append(ln)
            keep.append(f"fragments: {flow(frags)}")
            continue
        keep.append(ln)
    fm_text = set_rev("\n".join(keep), body)
    return out, f"---\n{fm_text}\n---\n{body}", rows_map


def build_mx(src: Path, dst: Path, notes: dict[str, Note]) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".mosaix", "_cache"))
    rnd = random.Random(20261211)
    rows_by_page: dict[str, dict[str, str]] = {}
    ordering_done = False
    unsplit: set[str] = set()
    items_by_row: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for n in notes.values():
        if n.folder != "notes/item":
            continue
        fields = dict(two_col(table_of(next((b for b in blocks(n.body) if b.startswith("| campo")), ""))))
        for page in re.findall(r"\[\[(Catalogue 2022 p\d+[^\]|]*)\]\]", n.body):
            items_by_row.setdefault((page, size_key(fields.get("size", ""))), []).append((n.stem, n.title))
    declared: dict[str, str] = {}
    for n in notes.values():
        if not n.is_page:
            continue
        atoms, page_text, rows_map = split_page(n, rnd, items_by_row)
        if len(atoms) < 2:            # a chapter page: one paragraph, already atomic
            unsplit.add(n.rel)
            continue
        rows_by_page[n.stem] = rows_map
        for title, text in atoms:
            (dst / "catalogue_pdf" / f"{title.replace('/', '-')}.md").write_text(text, encoding="utf-8", newline="\n")
        (dst / n.rel).write_text(page_text, encoding="utf-8", newline="\n")
        if not ordering_done and "Ordering:" in n.body:
            ordering_done = True
            para = next(b for b in blocks(n.body) if b.startswith("Ordering:"))
            title = ORDERING
            body = f"# Ordering and table conventions (catalogue 2022)\n\n{para}\n"
            fm = [("title", q(title)), ("id", ulid(rnd)), ("type", "excerpt"), ("updated", UPDATED),
                  ("tags", "[catalogue]"), ("status", "sourced"),
                  ("question", q("How does the 2022 catalogue say to order a hose and read its tables?")),
                  ("summary", q(fit_summary("Printed on every family page of the 2022 catalogue: how to order "
                                            "a hose and how the values in the tables are measured.",
                                            "Same sentence on every family page."))),
                  ("keywords", flow(fit_keywords(["ordering", "table conventions", "nominal values",
                                                  "bend radius", "catalogue 2022", "hose length"], []))),
                  ("entities", f"\n  - {{name: {CAT}, type: document}}"), ("relations", "[]"),
                  ("links", "[]"), ("source_ref", q("catalogue-2022"))]
            (dst / "catalogue_pdf" / f"{title}.md").write_text(mx_note(fm, body), encoding="utf-8", newline="\n")
    # knowledge notes: question; items link to their catalogue row
    for n in notes.values():
        kind = n.folder.split("/")[-1]
        if n.rel.startswith("catalogue_pdf/") and (not n.is_page or n.rel in unsplit):
            kind = "technical"
        if kind not in QUESTION:
            continue
        fm_text, body = n.fm_text, n.body
        if kind == "item":
            fields = dict(two_col(table_of(next((b for b in blocks(body) if b.startswith("| campo")), ""))))
            key = size_key(fields.get("size", ""))

            swapped = {}

            def to_row(m, key=key):
                rows = rows_by_page.get(m.group(1), {})
                if key not in rows:
                    return m.group(0)
                swapped[m.group(1)] = rows[key]
                return f"[[{rows[key]}]]"
            body = re.sub(r"\[\[(Catalogue 2022 p\d+[^\]|]*)\]\]", to_row, body)
            for page, row in swapped.items():
                fm_text = fm_text.replace(page, row)
        t = (re.sub(r"\s*\(catalogue 2022.*$", "", n.title).replace("Technical information - ", "")
             if kind == "technical" else n.title)
        fm_text = with_question(fm_text, QUESTION[kind].format(t=t))
        fm_text = set_rev(with_domain_keys(fm_text, body, declared), body)
        (dst / n.rel).write_text(f"---\n{fm_text}\n---\n{body}", encoding="utf-8", newline="\n")
    declared.update(declared_values(dst))
    declare_domain_keys(dst / "_meta" / "Conventions.md", declared)


def declared_values(dst: Path) -> dict[str, str]:
    """What spec §3.3 asks the meta note to say beyond a key's type: the allowed values of
    `family` (the family codes, each with the name of the family it `belongs to`) and the
    `cataloghi` key the item notes carry. Read from the notes just written."""
    codes: dict[str, set] = {}
    for p in sorted((dst / "notes" / "item").glob("*.md")):
        fm = split(p.read_text(encoding="utf-8"))[0]
        code = re.search(r'^family: "([^"]+)"$', fm, re.M)
        names = re.findall(r"\{from: [^,]+, type: belongs to, to: ([^}]+)\}", fm)
        if code:
            codes.setdefault(code.group(1), set()).update(n.strip() for n in names)
    bad = {c: n for c, n in codes.items() if len(n) != 1}
    assert not bad, f"family codes without one family: {bad}"
    values = "; ".join(f"{c} = {next(iter(n))}" for c, n in sorted(codes.items()))
    return {"family": f"string, the family code, one of: {values}",
            "cataloghi": "list, the catalogues that print the item (catalogue 2022); absent when only the "
                         "ERP API gives it"}


DOMAIN_SKIP = {"name", "code"}          # already in `title` and `codes`


def domain_key(attr: str) -> str:
    """'Max temperature (°C)' -> 'max_temperature_c', 'Weight (kg/m)' -> 'weight_kg_m'."""
    return slug(attr.replace("°", ""))


def with_domain_keys(fm_text: str, body: str, declared: dict[str, str]) -> str:
    """The note's field and attribute tables as declared domain keys (Mosaix 2.1 §3.3), placed
    before `question` as the canonical order asks. Values are quoted strings, as printed: "0.40"
    stays "0.40". `values_by_source` is left as it is."""
    kv = []
    for b in blocks(body):
        rows = table_of(b) if b.startswith("|") else []
        if rows and rows[0][0] in ("campo", "attributo"):
            for k, v in two_col(rows):
                if rows[0][0] == "campo" and k in DOMAIN_SKIP:
                    continue
                key = domain_key(k)
                assert '"' not in v, v
                kv.append(f'{key}: "{v}"')
                declared.setdefault(key, "number, as printed" if re.fullmatch(r"-?[\d.]+", v) else "string")
    if not kv:
        return fm_text
    lines = fm_text.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("question:"))
    return "\n".join(lines[:i] + kv + lines[i:])


def declare_domain_keys(meta: Path, declared: dict[str, str]) -> None:
    text = meta.read_text(encoding="utf-8")
    fm_text, body = split(text)
    lines = fm_text.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("rev:"))
    lines.insert(i, "domain_keys: {" + ", ".join(f"{k}: {q(v)}" for k, v in sorted(declared.items())) + "}")
    meta.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8", newline="\n")


def declare_payload(meta: Path, folder: str) -> None:
    text = meta.read_text(encoding="utf-8")
    fm_text, body = split(text)
    assert "payload:" not in fm_text
    lines = fm_text.splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.startswith("rev:"))
    lines.insert(i, f"payload: [{folder}]")
    meta.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8", newline="\n")


# ------------------------------------------------------------------------------------------------
# atomicity check (PROTOCOL.md, section 3)

def atomicity(vault: Path, skip: tuple[str, ...]) -> dict:
    bad, checked = [], 0
    for p in sorted(vault.rglob("*.md")):
        rel = p.relative_to(vault).as_posix()
        if rel.startswith(skip) or "/" not in rel or rel == "index.md":
            continue
        fm, body = split(p.read_text(encoding="utf-8"))
        if re.search(r"^type: document$", fm, re.M):
            continue                      # composed document: a view, not a note
        checked += 1
        h1 = len(re.findall(r"^# ", body, re.M))
        prose = sum(1 for b in blocks(body) if is_prose(b))
        why = [w for w, c in (("H1>1", h1 > 1), ("prose paragraphs>1", prose > 1),
                              (f"body>{ATOMIC_MAX_CHARS}", len(body) > ATOMIC_MAX_CHARS)) if c]
        if why:
            bad.append({"note": rel, "why": why})
    return {"checked": checked, "not_atomic": len(bad), "examples": bad[:5]}


# ------------------------------------------------------------------------------------------------

def tree_hash(root: Path) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    for p in sorted(root.rglob("*")):
        if p.is_file():
            n += 1
            h.update(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return n, h.hexdigest()[:16]


def build(corpus: Path, out: Path, which=VAULTS) -> dict:
    src = corpus / "vault"
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty: vaults are built once, into an empty folder")
    out.mkdir(parents=True, exist_ok=True)
    notes = load(src)
    res = resolver(notes)
    knowledge = [n for n in notes.values() if n.rel.startswith(KNOWLEDGE)]
    manifest = {"corpus": str(corpus), "corpus_json_sha256": hashlib.sha256(
        (corpus / "corpus.json").read_bytes()).hexdigest()[:16], "vaults": {}}
    writers = {"M0": lambda n: plain(n, False, res), "M2": lambda n: plain(n, True, res),
               "BM": lambda n: bm(n, res), "OKF": lambda n: okf(n, res)}
    for v in which:
        dst = out / v
        if v in writers:
            for n in knowledge:
                p = dst / n.rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(writers[v](n), encoding="utf-8", newline="\n")
            if v == "OKF":
                (dst / "index.md").write_text(OKF_INDEX, encoding="utf-8", newline="\n")
        elif v == "MXp":
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".mosaix", "_cache"))
            declare_payload(dst / "_meta" / "Conventions.md", "catalogue_pdf/")
        elif v == "MX":
            build_mx(src, dst, notes)
        files, digest = tree_hash(dst)
        skip = ("_meta/", "_dossier/", "catalogue_pdf/") if v != "MX" else ("_meta/", "_dossier/")
        manifest["vaults"][v] = {"files": files, "sha256": digest, "atomicity": atomicity(dst, skip)}
        if v in ("M0", "M2", "BM", "OKF"):
            manifest["vaults"][v]["atomicity"]["catalogue_pages_whole"] = sum(n.is_page for n in knowledge)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", nargs="*", choices=VAULTS, default=list(VAULTS))
    a = ap.parse_args()
    m = build(a.corpus, a.out, a.only)
    print(json.dumps(m, indent=2))
    if m["vaults"].get("MX", {}).get("atomicity", {}).get("not_atomic"):
        raise SystemExit("MX has notes that are not atomic")


if __name__ == "__main__":
    main()
