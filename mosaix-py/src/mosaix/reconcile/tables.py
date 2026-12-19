"""Tables as sources hold them: Markdown tables in a document, CSV files, JSON records.

The Markdown reader is ported from the owner's slim-synth (`slim_synth/reconcile/tables.py`
@ 9540ff2, function `tables`), with what a join needs added: the heading each table sits under,
and its position. Nothing here uses a model: a table is read as it is written.

Standard library only.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_RULE = re.compile(r"\|(\s*:?-{2,}:?\s*\|)+")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


@dataclass
class MdTable:
    """One Markdown table, with where it was found."""
    header: list[str]
    rows: list[list[str]]
    heading: str = ""                  # the nearest heading above it
    headings: list[str] = field(default_factory=list)   # the path of headings above it
    index: int = 0                     # position among the document's tables, from 0
    line: int = 0                      # line of its header row, from 1
    section: str = ""                  # the text under the same heading (for `section_values`)
    row_line: int = 0                  # line of its first data row, from 1


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def markdown_tables(text: str) -> list[MdTable]:
    """The Markdown tables of a document, in order. A table without header names (a converted
    docx: empty header, names in the first row) takes its first row as the header."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out: list[MdTable] = []
    path: list[tuple[int, str]] = []
    starts: list[tuple[int, int]] = []       # (line index, depth) of each heading, for sections
    in_code = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            i += 1
            continue
        m = _HEADING.match(line)
        if m:
            depth = len(m.group(1))
            path = [(d, t) for d, t in path if d < depth] + [(depth, m.group(2))]
            starts.append((i, depth))
            i += 1
            continue
        a = line.strip()
        b = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if a.startswith("|") and _RULE.fullmatch(b):
            head = _cells(a)
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            first = i + 3
            if not any(head) and rows:
                head, rows, first = rows[0], rows[1:], i + 4
            out.append(MdTable(header=head, rows=rows, heading=path[-1][1] if path else "",
                               headings=[t for _, t in path], index=len(out), line=i + 1,
                               row_line=first))
            out[-1]._start = starts[-1][0] if starts else 0          # type: ignore[attr-defined]
            i = j
        else:
            i += 1
    # the section of a table: from its heading to the next heading of any depth
    bounds = [s for s, _ in starts] + [len(lines)]
    for t in out:
        start = t._start                                             # type: ignore[attr-defined]
        end = next((b for b in bounds if b > start), len(lines))
        t.section = "\n".join(lines[start:end])
        del t._start                                                 # type: ignore[attr-defined]
    return out


def read_csv(path: Path) -> list[dict[str, str]]:
    """A CSV file as rows keyed by its header. The delimiter is detected among `,` `;` tab `|`."""
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for row in csv.DictReader(io.StringIO(text, newline=""), dialect=dialect):
        rows.append({str(k).strip(): (v or "").strip() for k, v in row.items() if k is not None})
    return rows


def read_json(path: Path) -> list[dict]:
    """A JSON file as records: one object, a list of objects, or `{"records": [...]}`.
    A `.jsonl` file is one object per line."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".jsonl":
        return [json.loads(x) for x in text.splitlines() if x.strip()]
    data = json.loads(text)
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict) and isinstance(data.get("records"), list):
        return [x for x in data["records"] if isinstance(x, dict)]
    return [data] if isinstance(data, dict) else []


def dig(obj, path: str):
    """`a.b.c` in nested objects; None when a step is missing. A key that itself holds a dot is
    tried whole first."""
    if isinstance(obj, dict) and path in obj:
        return obj[path]
    cur = obj
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur
