"""Build the anonymised benchmark corpus from the private reference vault.

Input: the frozen merged vault of the case (private repository, bench/test_set/vault_fisso/
2026-10-03_r140_r143): ERP API records imported as notes, plus the
2022 catalogue converted to Markdown and split by the import, reconciled by Mosaix
(values_by_source + status to-confirm on every value the two sources disagree on).

Output (folder given with --out, never committed while the data is not cleared for publication):
  raw/erp_api/<kind>/<n>.json   the ERP API records, as the API gives them (no Mosaix metadata)
  raw/catalogue-2022.md         the catalogue as one Markdown document (converted text, no links)
  vault/                        the same knowledge as a Mosaix vault (the RAG arm never sees it)
  gold/conflicts.jsonl          every value the two sources disagree on (the hidden contradictions)
  gold/agreements.jsonl         values both sources state the same way (controls)
  corpus.json                   counts, hashes, leak report
  _private/mapping.json         original -> pseudonym (keep private; delete before sharing)

Both arms start from the same text: the PDF -> Markdown conversion is shared and is not measured.

Usage:
  MOSAIX_BENCH_SALT=... MOSAIX_BENCH_PRIVATE=<private config.json> python build_corpus.py --vault <vault_fisso run> --out corpus
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))          # repo root: mosaix_mcp

from mosaix_mcp.vault import parse_frontmatter       # noqa: E402
# the precision rule lives in the library; the benchmark imports it back (same results)
try:
    from mosaix.reconcile.values import decimals, differs, num  # noqa: E402,F401
except ImportError:      # an older mosaix-format is installed and was imported first: read this clone's file
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "_mosaix_reconcile_values", HERE.parent.parent / "mosaix-py" / "src" / "mosaix" / "reconcile" / "values.py")
    _values = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = _values
    _spec.loader.exec_module(_values)
    decimals, differs, num = _values.decimals, _values.differs, _values.num

from anonymize import Anonymizer, TOKEN_RE, leak_report, load_private  # noqa: E402


# Catalogue pages about the company itself (offices, contacts, warranty, history): out of the corpus.
COMPANY_PAGE = re.compile(
    r"office|headquarters|contact|presence|warranty|in the .* industry|and marine|"
    r"product range|supplier|by division", re.I)
CODE_COLUMNS = re.compile(r"^(item code|product code|code|part number|article|art\.?|ref\.?)$", re.I)
MEASURE = re.compile(r"\((mm|in|bar|psi|kg/m|lb/ft|m)\)", re.I)
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")


def table_rows(body: str, header_first: str):
    """Rows of the first two-column table whose header starts with `header_first`."""
    lines = body.splitlines()
    out = {}
    for i, ln in enumerate(lines):
        if ln.startswith("| ") and ln.lower().startswith(f"| {header_first}"):
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                if len(cells) >= 2:
                    out[cells[0]] = cells[1]
            break
    return out


def section(body: str, heading: str) -> list[str]:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return WIKILINK.findall(m.group(1)) if m else []


def code_cells(body: str):
    """Values of code-like columns in Markdown tables (catalogue)."""
    header = None
    for ln in body.splitlines():
        if not ln.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        for h, c in zip(header, cells):
            if CODE_COLUMNS.match(h):
                yield c


def strip_links_section(body: str) -> str:
    body = re.sub(r"^## (Unione API / catalogo|Collegati)\s*$.*?(?=^## |\Z)", "", body, flags=re.M | re.S)
    return WIKILINK.sub(lambda m: m.group(2) or m.group(1), body).rstrip() + "\n"


def flow_list(items) -> str:
    return "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in items) + "]"


def build(src: Path, out: Path, anon, erp_key: str, cat_key: str, source_name: str | None = None,
          write_private: bool = True) -> dict:
    """Write the corpus from a merged vault; return the manifest (also written to corpus.json).

    `anon` is an `Anonymizer` for the private case, or `anonymize.PassThrough` for a corpus that has
    nothing to hide (the synthetic one, synthetic_corpus.py). `write_private=False` skips `_private/`.
    """
    ERP, CATALOGUE = anon.text(erp_key), anon.text(cat_key)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty: the corpus is built once, into an empty folder")

    notes = {}
    for p in sorted(src.rglob("*.md")):
        rel = p.relative_to(src).as_posix()
        if rel.startswith("RIFERIMENTO"):
            continue
        text = p.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)
        notes[rel] = {"path": p, "rel": rel, "text": text, "fm": fm or {}, "body": body,
                      "stem": p.stem}

    # 1. what goes out: company pages of the catalogue
    dropped = {n["stem"] for n in notes.values()
               if n["rel"].startswith("catalogo_pdf/") and COMPANY_PAGE.search(n["stem"])}
    dropped |= {n["stem"] for n in notes.values()
                if n["rel"].startswith("catalogo_pdf/") and COMPANY_PAGE.search(str(n["fm"].get("title", "")))}

    # 2. collect every article code from both sources
    for n in notes.values():
        fm, body = n["fm"], n["body"]
        if n["rel"].startswith("notes/"):
            anon.add_code(n["stem"])
            for c in fm.get("codes") or []:
                anon.add_code(str(c))
            fields = table_rows(body, "campo")
            for k in ("code", "name", "phantom_code", "techname"):
                if k in fields:
                    anon.add_code(fields[k])
            if "code" in fields:
                anon.add_letter_code(fields["code"])
        if n["rel"].startswith("catalogo_pdf/"):
            anon.add_code(n["stem"])
            for c in code_cells(body):
                anon.add_code(c)
                anon.add_letter_code(c)
            for m in re.finditer(r"^#+ // (\S+)", body, re.M):
                anon.add_code(m.group(1))
    # every other mixed letter+digit token in the text is an article/model code too
    for n in notes.values():
        for ln in n["text"].splitlines():
            if ln.split(":", 1)[0].strip() not in ("id", "rev", "content_hash"):
                anon.add_code(ln)
    originals = set(anon.codes)

    # 3. the Mosaix vault, anonymised
    vault_out = out / "vault"
    texts_out: dict[str, str] = {}
    for n in notes.values():
        if n["stem"] in dropped:
            continue
        lines_out = []
        fm_done = False
        dash = 0
        for ln in n["text"].splitlines():
            if not fm_done:
                if ln.strip() == "---":
                    dash += 1
                    fm_done = dash == 2
                    lines_out.append(ln)
                    continue
                key = ln.split(":", 1)[0].strip()
                if key in ("content_hash",):
                    continue
                if key in ("id", "rev"):
                    lines_out.append(ln)
                    continue
                if key in ("links", "fragments") and ln.lstrip().startswith(f"{key}:"):
                    fm1, _ = parse_frontmatter(f"---\n{ln}\n---\n")
                    vals = [v for v in (fm1 or {}).get(key) or [] if v not in dropped]
                    ln = f"{key}: {anon.text(flow_list(vals))}"
                    lines_out.append(ln)
                    continue
                lines_out.append(anon.text(ln))
            else:
                stripped = ln.strip()
                m = WIKILINK.fullmatch(stripped[2:]) if stripped.startswith("- ") else None
                if m and m.group(1) in dropped:
                    continue
                ln = WIKILINK.sub(lambda mm: mm.group(2) or mm.group(1) if mm.group(1) in dropped else mm.group(0), ln)
                lines_out.append(anon.text(ln))
        text = "\n".join(lines_out) + "\n"
        fm2, body2 = parse_frontmatter(text)
        rev = hashlib.sha256(body2.strip().encode("utf-8")).hexdigest()[:12]
        text = re.sub(r"^rev: .*$", f'rev: "{rev}"', text, count=1, flags=re.M)
        rel_out = "/".join(anon.text(part[:-3]) + ".md" if part.endswith(".md") else part
                           for part in n["rel"].split("/"))
        rel_out = rel_out.replace("catalogo_pdf/", "catalogue_pdf/")
        dst = vault_out / rel_out
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8", newline="\n")
        texts_out[f"vault/{rel_out}"] = text
        n["out_rel"] = rel_out
        n["out_title"] = str((fm2 or {}).get("title", dst.stem))

    # 4. raw sources for the RAG arm
    raw = out / "raw"
    counter: dict[str, int] = {}
    for n in notes.values():
        if not n["rel"].startswith("notes/") or n["stem"] in dropped:
            continue
        kind = n["rel"].split("/")[1]
        fm, body = n["fm"], n["body"]
        desc = ""
        for ln in body.splitlines():
            if ln.strip() and not ln.startswith(("#", "|", "-")):
                desc = ln.strip()
                break
        related = [a or t for t, a in section(body, "Collegati")]
        rec = {
            "source": "ERP API",
            "kind": kind,
            "ref": fm.get("source_ref"),
            "updated": fm.get("updated"),
            "name": fm.get("title"),
            "description": desc or None,
            "fields": table_rows(body, "campo"),
            "attributes": table_rows(body, "attributo"),
            "erp_codes": fm.get("codes") or [],
            "catalogues": [c for c in fm.get("cataloghi") or [] if c != cat_key],
            "related": related,
        }
        rec = {k: v for k, v in rec.items() if v not in (None, [], {})}
        counter[kind] = counter.get(kind, 0) + 1
        dst = raw / "erp_api" / kind / f"{counter[kind]:05d}.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        t = anon.text(json.dumps(rec, ensure_ascii=False, indent=1))
        dst.write_text(t, encoding="utf-8", newline="\n")
        texts_out[f"raw/erp_api/{kind}/{dst.name}"] = t

    dossier = next(n for n in notes.values() if n["rel"].startswith("_dossier/dossier_catalogo_pdf"))
    order = [f for f in dossier["fm"].get("fragments") or []]
    by_stem = {n["stem"]: n for n in notes.values() if n["rel"].startswith("catalogo_pdf/")}
    order += sorted(set(by_stem) - set(order))
    parts = []
    for stem in order:
        if stem in dropped or stem not in by_stem:
            continue
        parts.append(strip_links_section(by_stem[stem]["body"]).strip())
    catalogue = anon.text("\n\n".join(parts)) + "\n"
    (raw / "catalogue-2022.md").write_text(catalogue, encoding="utf-8", newline="\n")
    texts_out["raw/catalogue-2022.md"] = catalogue

    # 5. gold set
    gold = out / "gold"
    gold.mkdir(parents=True, exist_ok=True)
    conflicts, agreements = [], []
    title_to_note = {n["stem"]: n for n in notes.values()}
    title_count: dict[str, int] = {}
    for n in notes.values():
        if n["rel"].startswith("notes/item/") and n["stem"] not in dropped:
            t = n["out_title"].lower()
            title_count[t] = title_count.get(t, 0) + 1
    for n in notes.values():
        if n["stem"] in dropped or not n["rel"].startswith("notes/item/"):
            continue
        fm, body = n["fm"], n["body"]
        pages = [t for t, _ in section(body, "Unione API / catalogo")
                 if t in title_to_note and title_to_note[t]["rel"].startswith("catalogo_pdf/")]
        family = next((t for t in fm.get("links") or [] if t in title_to_note
                       and title_to_note[t]["rel"].startswith("notes/family/")), None)
        vbs = fm.get("values_by_source") or {}
        base = {
            "sku": n["out_title"],
            "note": n["out_rel"],
            "erp_codes": [anon.text(str(c)) for c in fm.get("codes") or []],
            "family": title_to_note[family]["out_title"] if family else None,
            "catalogue_pages": [title_to_note[p]["out_title"] for p in pages],
            # several ERP records share a name: a question about them would be ambiguous
            "unique_name": title_count[n["out_title"].lower()] == 1,
        }
        for attr, vals in vbs.items():
            erp_v = vals.get(erp_key)
            cat_v = vals.get(cat_key)
            if erp_v is None or cat_v is None:
                continue
            if not differs(str(erp_v), str(cat_v)):
                continue          # catalogue rounding: not a contradiction (precision rule)
            conflicts.append({**base, "attribute": anon.text(attr), "values": {ERP: str(erp_v), CATALOGUE: str(cat_v)}})
        if pages and not vbs:
            attrs = table_rows(body, "attributo")
            page_text = " ".join(title_to_note[p]["body"] for p in pages)
            page_nums = set(re.findall(r"\d+(?:[.,]\d+)?", page_text))
            for attr, v in attrs.items():
                if num(v) is None or not MEASURE.search(attr) or ("." not in v and len(v) < 2):
                    continue
                if v in page_nums or v.replace(".", ",") in page_nums:
                    agreements.append({**base, "attribute": anon.text(attr), "value": v})
    conflicts.sort(key=lambda r: (r["sku"], r["attribute"]))
    agreements.sort(key=lambda r: (r["sku"], r["attribute"]))
    for name, rows in (("conflicts.jsonl", conflicts), ("agreements.jsonl", agreements)):
        t = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        (gold / name).write_text(t, encoding="utf-8", newline="\n")
        texts_out[f"gold/{name}"] = t

    # 6. leak report, mapping, manifest
    report = leak_report(texts_out, originals, anon.leak_terms)
    if write_private:
        priv = out / "_private"
        priv.mkdir(parents=True, exist_ok=True)
        (priv / "mapping.json").write_text(json.dumps(anon.mapping, indent=1, sort_keys=True), encoding="utf-8")
        (priv / "dropped_pages.json").write_text(json.dumps(sorted(dropped), indent=1, ensure_ascii=False),
                                                 encoding="utf-8")
        unmapped = sorted({t for txt in texts_out.values() for t in TOKEN_RE.findall(txt)
                           if any(c.isdigit() for c in t) and any(c.isalpha() for c in t)
                           and not re.fullmatch(r"[0-9a-f]{12}|[0-9A-Z]{26}", t)
                           and t.lower() not in anon._used and len(t) >= 4})
        (priv / "unmapped_tokens.txt").write_text("\n".join(unmapped), encoding="utf-8")
    manifest = {
        "source_vault": source_name or src.name,
        "notes_in": len(notes),
        "notes_out": sum(1 for k in texts_out if k.startswith("vault/")),
        "company_pages_dropped": len(dropped),
        "erp_records": sum(counter.values()),
        "catalogue_chars": len(catalogue),
        "codes_remapped": len(anon.mapping),
        "conflicts": len(conflicts),
        "conflict_skus": len({c["sku"] for c in conflicts}),
        "agreements": len(agreements),
        "leaks": report,
        "sha256": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in sorted(texts_out.items())
                   if not k.startswith("vault/")},
        "vault_sha256": hashlib.sha256("".join(texts_out[k] for k in sorted(texts_out)
                                               if k.startswith("vault/")).encode()).hexdigest(),
    }
    (out / "corpus.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8",
                                     newline="\n")
    return manifest


def leaked(report: dict) -> bool:
    return bool(report["brand_hits"] or report["code_hits"] or report["contact_hits"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    private = load_private(os.environ.get("MOSAIX_BENCH_PRIVATE"))
    anon = Anonymizer(os.environ.get("MOSAIX_BENCH_SALT", ""), private)
    manifest = build(args.vault, args.out, anon, private["erp_source_key"], private["catalogue_source_key"])
    print(json.dumps({k: v for k, v in manifest.items() if k != "sha256"}, indent=1, ensure_ascii=False))
    if leaked(manifest["leaks"]):
        print("LEAK: something identifying survived, see corpus.json -> leaks", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
