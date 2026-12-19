"""`mosaix export --chunks`: the vault as text chunks for a vector index, one JSON line per note.

Mosaix is the knowledge layer; a RAG pipeline or a vector database reads from it. This export is
that hand-off. It embeds nothing and calls no service: it writes JSONL, and the user's pipeline
embeds it.

    {"id": "01KD…", "rev": "8348367b27b2", "version": "4a39…", "text": "…",
     "metadata": {"title": "HPST18-038", "type": "item", "status": "to-confirm", "has_conflict": true,
                  "sources": ["ERP API", "catalogue 2022"], "path": "notes/item/A2C3N2T.md", …}}

The text is plain lines, as a join script would write them: the note's names first, then one line
per attribute with each source's value.

- A value the sources disagree on is written with both values and their sources, and the line
  says so. A value they agree on says so too: a model does not infer agreement from silence.
- A source that has no row for the record is named as such.
- `status` and `has_conflict` are in the metadata, for filters, not in the text.
- `id` and `version` let an index update note by note: `--changed-since` gives only the chunks
  that are new or changed since an earlier export (or since a date), and lists what is gone.
- Superseded notes (R7), the meta note, the ledger and maps of content are left out by default.
- A long note is split on its sections and paragraphs, the first line repeated on every part.

One-way: the vault stays the source of truth. Standard library only.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any, Iterator

from . import _audit
from .query.model import VaultData
from .reconcile.tables import markdown_tables
from .safe_io import version_of

MAX_CHARS = 6000
_WIKILINK = re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
_CORE = {"title", "id", "type", "updated", "tags", "status", "summary", "keywords", "entities", "relations",
         "links", "rev", "source_ref", "sources", "values_by_source", "superseded_by", "fragments",
         "members", "added", "excluded", "dossier", "mosaix", "question", "origin", "as_of", "codes"}
_STATUS_WORDS = {"**differs**": "the sources differ", "agreed": "the sources agree",
                 "same once rounded": "the same once rounded", "one source": "only source"}


def _plain(text: str) -> str:
    return _WIKILINK.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)


def _values_lines(header: list[str], rows: list[list[str]]) -> list[str]:
    """The `## Values` table `mosaix reconcile` writes (attribute, one column per source, a
    verdict) as one line per attribute."""
    sources = header[1:-1]
    out = []
    for row in rows:
        row = row + [""] * (len(header) - len(row))
        attr, verdict = row[0], row[-1].strip()
        vals = [(s, v) for s, v in zip(sources, row[1:-1]) if v.strip()]
        if not vals:
            continue
        if verdict == "agreed" and len(vals) > 1:
            out.append(f"{attr}: {vals[0][1]} ({' and '.join(s for s, _ in vals)} agree)")
        else:
            said = "; ".join(f"{s} {v}" for s, v in vals)
            word = _STATUS_WORDS.get(verdict, "")
            if verdict.startswith("decided: "):
                word = f"the sources differ; decided: {verdict[9:]} holds"
            out.append(f"{attr}: {said}" + (f" ({word})" if word else ""))
    return out


def note_chunk_text(title: str, ntype: str | None, fm: dict, body: str) -> str:
    """The text of one note: names, then the body as plain lines, then the disagreements."""
    fields = [f"{k} {v}" for k, v in fm.items()
              if k not in _CORE and not isinstance(v, (dict, list)) and str(v).strip()]
    head = title + (f" ({ntype})" if ntype else "") + ("." if fields else "")
    lines = [" ".join([head] + [f + "." for f in fields]).strip()]
    body = body.replace("\r\n", "\n")
    tables = markdown_tables(body)
    values = next((t for t in tables if t.header and t.header[0].casefold() == "attribute"
                   and len(t.header) >= 3 and t.header[-1] == ""), None)
    fields_table = next((t for t in tables if [h.casefold() for h in t.header] == ["field", "value"]), None)
    src = body.split("\n")
    skip: set[int] = set()
    for t in (values, fields_table):
        if t is not None:
            skip.update(range(t.line - 1, t.line + 1 + len(t.rows)))
    out: list[str] = []
    section = ""
    for i, line in enumerate(src):
        s = line.strip()
        if s.startswith("#"):
            section = s.lstrip("#").strip()
            if s.startswith("# ") or section in ("Values", "To confirm"):
                if section == "Values" and values is not None:
                    out += _values_lines(values.header, values.rows)
                continue
            if i not in skip and not (section == "To confirm" and values is not None):
                out.append(f"{_plain(section)}:")          # a heading as a plain line
            continue
        if i in skip or (section == "To confirm" and values is not None):
            continue
        if s.startswith("Listed in [["):
            continue
        out.append(_plain(line.rstrip()))
    text = "\n".join(out)
    lines.append(re.sub(r"\n{3,}", "\n\n", text).strip())
    vbs = fm.get("values_by_source")
    if isinstance(vbs, dict) and vbs and values is None:
        for attr, by in vbs.items():
            if isinstance(by, dict):
                lines.append(f"{attr}: " + "; ".join(f"{s} {v}" for s, v in by.items()) + " (the sources differ)")
    return "\n".join(x for x in lines if x).strip()


def split_long(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """A text over `max_chars` as parts cut on sections, then paragraphs; the first line (the
    note's names) starts every part."""
    if len(text) <= max_chars:
        return [text]
    first, _, rest = text.partition("\n")
    room = max(200, max_chars - len(first) - 1)
    blocks = re.split(r"\n(?=[^\n]{1,80}:\n)", rest)          # a heading is a line ending in a colon
    pieces: list[str] = []
    for b in blocks:
        if len(b) <= room:
            pieces.append(b)
            continue
        cur = ""
        for para in b.split("\n\n"):
            while len(para) > room:
                if cur:
                    pieces.append(cur)
                    cur = ""
                pieces.append(para[:room])
                para = para[room:]
            if cur and len(cur) + 2 + len(para) > room:
                pieces.append(cur)
                cur = para
            else:
                cur = f"{cur}\n\n{para}" if cur else para
        if cur:
            pieces.append(cur)
    parts, cur = [], ""
    for p in pieces:
        if cur and len(cur) + 1 + len(p) > room:
            parts.append(cur)
            cur = p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur:
        parts.append(cur)
    return [f"{first}\n{p.strip()}" for p in parts if p.strip()]


def chunks(vault: Path | str, *, include_superseded: bool = False, all_notes: bool = False,
           max_chars: int = MAX_CHARS) -> Iterator[dict]:
    """One chunk per note (more for a long note), in path order."""
    root = Path(vault)
    data = VaultData(root)
    for rel in sorted(data.records):
        r = data.records[rel]
        if not r.has_frontmatter or (r.superseded and not include_superseded):
            continue
        ledger = r.stem.casefold() in _audit.LEDGER_NAMES or r.type == "ledger"
        if not all_notes and (r.is_meta or ledger or r.type == "moc"):
            continue
        fm = r.frontmatter
        raw = (root / rel).read_bytes()
        vbs = fm.get("values_by_source")
        sources = fm.get("sources")
        if not isinstance(sources, list):
            sources = sorted({s for by in vbs.values() if isinstance(by, dict) for s in by}) \
                if isinstance(vbs, dict) else []
        meta: dict[str, Any] = {"title": r.title, "type": r.type, "status": r.status, "path": rel,
                                "updated": r.updated, "tags": list(r.tags), "sources": [str(s) for s in sources],
                                "has_conflict": bool(isinstance(vbs, dict) and vbs)}
        if r.superseded:
            meta["superseded"] = True
        for k, v in fm.items():
            if k not in _CORE and k not in meta and not isinstance(v, (dict, list)) and str(v).strip():
                meta[k] = str(v)
        text = note_chunk_text(r.title, r.type, fm, r.body)
        parts = split_long(text, max_chars)
        base = {"rev": r.rev, "version": version_of(raw)}
        note_id = r.id or rel
        for i, part in enumerate(parts, 1):
            cid = note_id if len(parts) == 1 else f"{note_id}#{i}"
            m = dict(meta) if len(parts) == 1 else {**meta, "note_id": note_id, "part": i, "parts": len(parts)}
            yield {"id": cid, **base, "text": part, "metadata": m}


def export_chunks(vault: Path | str, out: Path | str, *, changed_since: str | None = None,
                  include_superseded: bool = False, all_notes: bool = False,
                  max_chars: int = MAX_CHARS) -> dict:
    """Write the chunks as JSONL to `out` and return the counts.

    `changed_since` is a date (`YYYY-MM-DD`: notes whose `updated` is that day or later) or the
    path of an earlier export (chunks whose `id` is new or whose `version` changed; the ids that
    are gone are returned in `removed`, for the index to delete)."""
    root, out = Path(vault), Path(out)
    if not root.is_dir():
        raise ValueError(f"not a vault directory: {root}")
    if out.resolve().is_relative_to(root.resolve()) and ".mosaix" not in out.resolve().relative_to(root.resolve()).parts:
        raise ValueError("write the export outside the vault (or under its .mosaix/ folder)")
    rows = list(chunks(root, include_superseded=include_superseded, all_notes=all_notes, max_chars=max_chars))
    total, removed = len(rows), []
    if changed_since:
        prev = Path(changed_since)
        if prev.is_file():
            old = {}
            for line in prev.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    c = json.loads(line)
                    old[c["id"]] = c.get("version")
            removed = sorted(set(old) - {c["id"] for c in rows})
            rows = [c for c in rows if old.get(c["id"]) != c["version"]]
        else:
            try:
                day = datetime.date.fromisoformat(changed_since).isoformat()
            except ValueError:
                raise ValueError(f"--changed-since takes a date YYYY-MM-DD or an earlier export file, "
                                 f"not {changed_since!r}") from None
            rows = [c for c in rows if str(c["metadata"].get("updated") or "") >= day]
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:
        for c in rows:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    return {"out": str(out), "chunks": len(rows), "total": total,
            "notes": len({c["metadata"].get("note_id", c["id"]) for c in rows}),
            "with_conflict": sum(1 for c in rows if c["metadata"]["has_conflict"]),
            "removed": removed, "characters": sum(len(c["text"]) for c in rows)}
