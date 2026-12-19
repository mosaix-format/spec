"""The control arm's store: plain RAG given the same reconciled table the Mosaix vault holds.

The Mosaix arms read a vault in which each item's ERP record was already matched to its
catalogue row. The RAG arms read the raw documents, where that match is left to the model. A gap
between them mixes two things: the format and the reconciliation. The `rag-joined` arms remove the
second: before indexing, code joins every ERP item record to the catalogue row of its family and
size, and writes one plain-text document per item with each attribute's value from each source:

    Item AV4SH-20 (ERP code Q9R6H5H). Family Arvelo 4SH (AV4SH). Size -20 (1 1/4 in, DN 31).
    Weight (kg/m): ERP API 3.78; catalogue 2022 4.07
    ...

No status, no flag, no Mosaix field: the two values, side by side, under the ERP attribute names.
The join is done here from the raw sources only (ERP records and the catalogue text), not from the
vault, so the control owes nothing to the vault's build. The other ERP records (families, norms,
chapters, applications) and the catalogue chunks stay in the store, as a pipeline keeps its
sources. Chunking, embeddings and retrieval are those of `rag.py`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from rag import split_text

# catalogue column -> ERP attribute name (the reconciliation the vault build does)
COLUMNS = {
    "I.D. (mm)": "Inner diameter (mm)", "O.D. (mm)": "Outer diameter (mm)",
    "W.P. (bar)": "Working pressure (bar)", "W.P. (psi)": "Working pressure (psi)",
    "B.P. (bar)": "Burst pressure (bar)", "Bend radius (mm)": "Min bend radius (mm)",
    "Weight (kg/m)": "Weight (kg/m)", "Vacuum (bar)": "Vacuum (bar)",
}
TEMP = re.compile(r"Temperature range:\s*([-+]?\d+(?:\.\d+)?)\s*°C to\s*([-+]?\d+(?:\.\d+)?)\s*°C")


def _size_key(s: str) -> str:
    """'-20 (1 1/4 in, DN 31)' -> '-20'; '5/8 in (ID 16 mm)' -> '5/8'; table '5/8"' -> '5/8'."""
    s = s.strip().replace('"', "")
    if s.startswith("-"):
        return s.split()[0]
    return s.split(" in")[0].strip()


def catalogue_rows(text: str) -> dict[str, dict]:
    """Family name -> {"temp": (min, max) or None, "rows": {size key: {ERP attribute: value}}}."""
    out: dict[str, dict] = {}
    for part in re.split(r"^# ", text, flags=re.M)[1:]:
        name, _, body = part.partition("\n")
        name = name.strip()
        fam = {"temp": None, "rows": {}}
        if m := TEMP.search(body):
            fam["temp"] = (m.group(1).lstrip("+"), m.group(2).lstrip("+"))
        header = None
        for ln in body.splitlines():
            if not ln.startswith("|"):
                header = None if not ln.strip() else header
                continue
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if cells[0] == "Size":
                header = cells
                continue
            if header is None or set(cells[0]) <= {"-"} and len(cells[0]) >= 3:
                continue
            row = {COLUMNS[h]: v for h, v in zip(header, cells) if h in COLUMNS}
            fam["rows"][_size_key(cells[0])] = row
        if fam["rows"]:
            out[name] = fam
    return out


def joined_chunks(corpus: Path) -> tuple[list[dict], dict]:
    """The store of the control arm, and a count of what was joined."""
    raw = corpus / "raw"
    cat_text = (raw / "catalogue-2022.md").read_text(encoding="utf-8")
    cat = catalogue_rows(cat_text)
    families = {}
    for p in sorted((raw / "erp_api" / "family").glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        families[r["fields"].get("code")] = r.get("name")
    chunks, stats = [], {"items": 0, "joined": 0, "family_not_printed": 0, "size_not_printed": 0}
    for p in sorted((raw / "erp_api").rglob("*.json")):
        rel = p.relative_to(raw).as_posix()
        text = p.read_text(encoding="utf-8")
        r = json.loads(text)
        if r.get("kind") != "item":
            chunks.append({"id": rel, "doc": rel, "source": "ERP API", "text": text})
            continue
        stats["items"] += 1
        f = r.get("fields", {})
        fam_name = families.get(f.get("family"))
        fam = cat.get(fam_name or "")
        row = (fam or {}).get("rows", {}).get(_size_key(f.get("size", "")))
        if fam is None:
            stats["family_not_printed"] += 1
        elif row is None:
            stats["size_not_printed"] += 1
        else:
            stats["joined"] += 1
        cat_vals = dict(row or {})
        if row is not None and fam.get("temp"):
            cat_vals["Min temperature (°C)"], cat_vals["Max temperature (°C)"] = fam["temp"]
        lines = [f"Item {r.get('name')} (ERP code {f.get('code')}). Family {fam_name or f.get('family')} "
                 f"({f.get('family')}). Size {f.get('size')}. Packaging {f.get('packaging', '')}.".strip()]
        if r.get("description"):
            lines.append(r["description"])
        lines.append(f"Sources: ERP API record {r.get('ref')}"
                     + (f"; catalogue 2022, {fam_name}, size {_size_key(f.get('size', ''))}." if row else
                        "; not printed in the catalogue 2022."))
        attrs = list(r.get("attributes", {}))
        attrs += [a for a in cat_vals if a not in attrs]
        for a in attrs:
            parts = []
            if a in r.get("attributes", {}):
                parts.append(f"ERP API {r['attributes'][a]}")
            if a in cat_vals:
                parts.append(f"catalogue 2022 {cat_vals[a]}")
            lines.append(f"{a}: " + "; ".join(parts))
        chunks.append({"id": f"joined/{rel}", "doc": rel, "source": "ERP API + catalogue 2022",
                       "text": "\n".join(lines)})
    for i, c in enumerate(split_text(cat_text)):
        chunks.append({"id": f"catalogue-2022.md#{i:04d}", "doc": "catalogue-2022.md",
                       "source": "catalogue 2022", "text": c})
    return chunks, stats
