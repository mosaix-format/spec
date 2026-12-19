"""`mosaix extract-tables`: the Markdown tables of a document as CSV files, with where each row was.

`mosaix reconcile` joins tables. A document converted to Markdown (a catalogue, a price list, a
specification) holds its tables inside the text; this writes each one as a CSV file a mapping can
name as a source. No model reads anything: a table is copied cell by cell, and what is not a table
is not extracted.

Each CSV has the table's own columns and then where the row came from:

    _document, _heading, _table, _line

`_heading` is the path of headings above the table, `_table` its position in the document from 1,
`_line` the line of the row in the Markdown file. A value written once in the section's text
(a temperature range in a sentence above the table) can be added as a column by a declared
regular expression: `--pattern "Max temperature=to \\+?(-?\\d+) °C"`. One pattern, one column, the
first group of the first match in the section; no match, an empty cell.

`--verify-against FILE` checks the digits. A document converted from a scan can hold a misread
digit. Given the text of the same document from another route (the text layer of the PDF), every
number of every cell is looked up in it: found, one digit off from a number the text has, or not
found. The result goes in the report; no cell is changed. The rule is ported from the owner's
slim-synth (`slim_synth/verify_values.py` @ 9540ff2: `values`, `number_key`, `_one_digit_off`),
which also rewrites the page; here it only reports.

Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

from .reconcile.tables import MdTable, markdown_tables

PROVENANCE = ["_document", "_heading", "_table", "_line"]
NUM = re.compile(r"\d+(?:[.,]\d+)*")
_SPLIT = re.compile(r"(?<=\d)([.,]) (?=\d)")          # "1. 5" in a text layer is "1.5"


# ── numbers against a reference text (from slim-synth verify_values.py) ─────

def number_key(token: str) -> str:
    """The same number written with another separator gets the same key: "2,5" = "2.5"."""
    t = token.strip()
    if t[:1] in ".,":
        t = "0" + t
    return re.sub(r"[.,]", "|", t)


def reference_numbers(text: str) -> Counter:
    return Counter(number_key(n) for n in NUM.findall(_SPLIT.sub(r"\1", text or "")))


def _one_digit_off(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def check_number(token: str, reference: Counter) -> tuple[str, str]:
    """("found" | "one_digit_off" | "not_found", the reference's number when one digit off)."""
    key = number_key(token)
    if key in reference:
        return "found", ""
    near = [k for k in reference if _one_digit_off(k, key)]
    if len(near) == 1:
        return "one_digit_off", near[0].replace("|", ".")
    return "not_found", ""


# ── extraction ──────────────────────────────────────────────────────────────

def slug(s: str, limit: int = 48) -> str:
    s = re.sub(r"[^\w]+", "-", s.casefold(), flags=re.UNICODE).strip("-")
    return s[:limit].strip("-")


def parse_patterns(items: list[str] | None) -> list[tuple[str, re.Pattern]]:
    out = []
    for item in items or []:
        name, sep, rx = item.partition("=")
        if not sep or not name.strip() or not rx:
            raise ValueError(f"--pattern takes NAME=REGEX, not {item!r}")
        try:
            pat = re.compile(rx)
        except re.error as exc:
            raise ValueError(f"--pattern {name.strip()}: {exc}") from None
        if pat.groups < 1:
            raise ValueError(f"--pattern {name.strip()}: the expression needs one group, the value")
        out.append((name.strip(), pat))
    return out


def table_rows(t: MdTable, document: str, patterns: list[tuple[str, re.Pattern]] = (),
               provenance: bool = True) -> tuple[list[str], list[list[str]]]:
    """(header, rows) of one table as written to CSV."""
    header, seen = [], Counter()
    for i, h in enumerate(t.header):
        name = h.strip() or f"column {i + 1}"
        seen[name] += 1
        header.append(name if seen[name] == 1 else f"{name} ({seen[name]})")   # a repeated name stays apart
    extra = []
    for name, pat in patterns:
        m = pat.search(t.section)
        extra.append((name, m.group(1).strip() if m else ""))
    head = header + [n for n, _ in extra] + (PROVENANCE if provenance else [])
    rows = []
    for i, row in enumerate(t.rows):
        cells = (row + [""] * len(header))[:max(len(header), len(row))]
        cells = cells[:len(header)] if len(cells) > len(header) and not any(cells[len(header):]) else cells
        if len(cells) > len(header):                       # more cells than names: nothing is dropped
            head_now = len(head) - len(extra) - (len(PROVENANCE) if provenance else 0)
            for k in range(head_now, len(cells)):
                head.insert(k, f"column {k + 1}")
            header = head[:len(cells)]
        rows.append((cells, i))
    width = len(header)
    out = []
    for cells, i in rows:
        line = (cells + [""] * width)[:width] + [v for _, v in extra]
        if provenance:
            line += [document, " > ".join(t.headings), str(t.index + 1), str(t.row_line + i)]
        out.append(line)
    return head, out


def extract(text: str, document: str, patterns: list[tuple[str, re.Pattern]] = (), provenance: bool = True,
            min_rows: int = 1, reference: Counter | None = None) -> list[dict]:
    """Every table of one document: name, header, rows, where it was, and the digit check."""
    out = []
    names: Counter = Counter()
    for t in markdown_tables(text):
        if len(t.rows) < min_rows:
            continue
        head, rows = table_rows(t, document, patterns, provenance)
        base = f"{slug(Path(document).stem)}--{t.index + 1:02d}" + (f"-{slug(t.heading)}" if slug(t.heading) else "")
        names[base] += 1
        item = {"name": base + (f"-{names[base]}" if names[base] > 1 else "") + ".csv", "document": document,
                "table": t.index + 1, "heading": " > ".join(t.headings), "line": t.line,
                "columns": head, "rows": rows}
        if reference is not None:
            data = len(head) - (len(PROVENANCE) if provenance else 0)
            checked, bad = 0, []
            for r, row in enumerate(rows):
                for c, value in enumerate(row[:data]):
                    for tok in NUM.findall(value):
                        checked += 1
                        verdict, near = check_number(tok, reference)
                        if verdict != "found":
                            bad.append({"line": t.row_line + r, "column": head[c], "cell": value, "number": tok,
                                        "verdict": verdict, **({"reference_has": near} if near else {})})
            item["numbers"] = {"checked": checked, "found": checked - len(bad),
                               "one_digit_off": sum(b["verdict"] == "one_digit_off" for b in bad),
                               "not_found": sum(b["verdict"] == "not_found" for b in bad), "to_check": bad}
        out.append(item)
    return out


def to_csv(header: list[str], rows: list[list[str]], delimiter: str = ",") -> str:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def extract_files(inputs: list[Path], out: Path, *, patterns: list[str] | None = None, provenance: bool = True,
                  min_rows: int = 1, verify_against: Path | None = None, delimiter: str = ",") -> dict:
    """Write one CSV per table under `out` and `tables.json`, the index. Returns the index."""
    pats = parse_patterns(patterns)
    files: list[Path] = []
    for p in inputs:
        p = Path(p)
        if p.is_dir():
            files += sorted(x for x in p.rglob("*.md") if ".mosaix" not in x.parts)
        elif p.is_file():
            files.append(p)
        else:
            raise ValueError(f"no such file or folder: {p}")
    reference = None
    if verify_against is not None:
        reference = reference_numbers(Path(verify_against).read_text(encoding="utf-8", errors="replace"))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    index, used = [], set()
    for f in files:
        text = f.read_bytes().decode("utf-8-sig", errors="replace")
        for item in extract(text, f.name, pats, provenance, min_rows, reference):
            name, n = item["name"], 1
            while name in used:                             # two documents with the same file name
                n += 1
                name = item["name"][:-4] + f"-{n}.csv"
            used.add(name)
            with open(out / name, "w", encoding="utf-8", newline="") as fh:
                fh.write(to_csv(item["columns"], item["rows"], delimiter))
            entry = {k: v for k, v in item.items() if k != "rows"}
            entry.update(name=name, path=str(f), rows=len(item["rows"]))
            index.append(entry)
    report = {"documents": len(files), "tables": len(index), "rows": sum(t["rows"] for t in index),
              "out": str(out), "tables_written": index}
    if reference is not None:
        report["numbers"] = {k: sum(t["numbers"][k] for t in index)
                             for k in ("checked", "found", "one_digit_off", "not_found")}
        report["verified_against"] = str(verify_against)
    with open(out / "tables.json", "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


# ── CLI ─────────────────────────────────────────────────────────────────────

def add_parser(sub) -> None:
    et = sub.add_parser("extract-tables", help="Write the Markdown tables of a document as CSV files (no model)")
    et.add_argument("input", type=Path, nargs="+", help="Markdown file(s), or a folder of them")
    et.add_argument("--out", type=Path, required=True, metavar="DIR", help="where the CSV files and tables.json go")
    et.add_argument("--pattern", action="append", default=[], metavar="NAME=REGEX",
                    help="add a column: the first group of the first match in the table's section text")
    et.add_argument("--min-rows", type=int, default=1, help="leave out tables with fewer data rows (default 1)")
    et.add_argument("--no-provenance", action="store_true", help="leave out the _document, _heading, _table, _line columns")
    et.add_argument("--delimiter", default=",", help="the CSV delimiter (default: comma)")
    et.add_argument("--verify-against", type=Path, default=None, metavar="TEXT_FILE",
                    help="look every number up in this text of the same document; report those not found")
    et.add_argument("--json", action="store_true", help="print the index as JSON")


def run(args: argparse.Namespace) -> int:
    try:
        rep = extract_files(args.input, args.out, patterns=args.pattern, provenance=not args.no_provenance,
                            min_rows=args.min_rows, verify_against=args.verify_against, delimiter=args.delimiter)
    except (ValueError, OSError) as exc:
        print(f"mosaix extract-tables: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    print(f"{rep['tables']} table(s), {rep['rows']} row(s) from {rep['documents']} document(s) -> {rep['out']}")
    for t in rep["tables_written"][:30]:
        print(f"  {t['name']}: {t['rows']} row(s), {len(t['columns'])} column(s)"
              + (f"; under \"{t['heading']}\"" if t["heading"] else "") + f"; line {t['line']} of {t['document']}")
    if len(rep["tables_written"]) > 30:
        print(f"  ... and {len(rep['tables_written']) - 30} more (tables.json)")
    if "numbers" in rep:
        n = rep["numbers"]
        print(f"numbers: {n['checked']} checked against {rep['verified_against']}: {n['found']} found, "
              f"{n['one_digit_off']} one digit off, {n['not_found']} not found (tables.json lists them; no cell was changed)")
    return 0
