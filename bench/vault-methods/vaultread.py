"""How the vault-methods benchmark reads a vault: what is searched, the attribute a question asks,
and the most selective read each format defines (PROTOCOL.md, section 4).

Shared by dryrun.py (no model) and run_vault.py (the runs).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SEARCHED = ("notes/", "catalogue_pdf/")
# the attributes a question can ask for; the query agent names one, the stand-in finds it in the text
ATTRIBUTES = ["Inner diameter (mm)", "Outer diameter (mm)", "Working pressure (bar)",
              "Working pressure (psi)", "Burst pressure (bar)", "Min bend radius (mm)", "Weight (kg/m)",
              "Min temperature (°C)", "Max temperature (°C)", "Vacuum (bar)"]


def attribute_of(question: str) -> str | None:
    low = question.lower()
    found = [a for a in ATTRIBUTES if a.lower() in low]
    return max(found, key=len) if found else None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _cell(v) -> str:
    """One value as plain text: a list joined by commas, values_by_source as `attr: source value;
    source value`, no quotes or braces."""
    if isinstance(v, dict):
        parts = []
        for k, x in v.items():
            if isinstance(x, dict):
                parts.append(f"{k}: " + "; ".join(f"{src} {val}" for src, val in x.items()))
            else:
                parts.append(f"{k} {x}")
        out = " / ".join(parts)
    elif isinstance(v, (list, tuple)):
        out = ", ".join(_cell(x) for x in v)
    else:
        out = str(v)
    return out.replace("|", "/").replace("\n", " ")


def _conflicts(vbs) -> str:
    """values_by_source as text: `attr — source value · source value`, one attribute after another."""
    if not isinstance(vbs, dict):
        return _cell(vbs)
    return " / ".join(f"{a} — " + "; ".join(f"{src} {val}" for src, val in x.items()) if isinstance(x, dict)
                      else f"{a} {x}" for a, x in vbs.items())


def mx_rows(rows: list[dict], render: str = "lines") -> str:
    """Mosaix records as the answering model reads them. The library returns records (queries and
    extraction stay structured); what is sent to the model is text:
      lines  one line per note, every value next to its field name: `title X · path Y · field value · ...`
      table  one table, field names once (shorter; a small model reads it worse)
      json   one JSON object per note (how the runs before 2026-12-15 printed them)."""
    rows = [{k: v for k, v in r.items() if v not in (None, "", [], {})} for r in rows]
    if render == "json":
        return "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in rows)
    if not rows:
        return ""
    # the file in brackets, with its folder: a stem alone in parentheses reads as a code
    note = lambda r: f"{r.get('title', '')} [{r.get('path', '')}]"
    if render == "lines":
        # every value next to its field name, title and path included, as JSON has them: an
        # unlabelled title next to an ERP code in source_ref is read as "the code" less often
        out = []
        for r in rows:
            head = [f"title {r['title']}"] if r.get("title") else []
            head += [f"path {r['path']}"] if r.get("path") else []
            parts = [f"{k} {_conflicts(v) if k == 'values_by_source' else _cell(v)}"
                     for k, v in r.items() if k not in ("path", "title")]
            out.append(" · ".join(head + parts))
        return "\n".join(out)
    cols = []
    for r in rows:
        cols += [k for k in r if k not in ("path", "title") and k not in cols]
    lines = [" | ".join(["note"] + cols)]
    for r in rows:
        lines.append(" | ".join([note(r)] + [(_conflicts(r[c]) if c == "values_by_source" else _cell(r[c]))
                                         if c in r else "" for c in cols]))
    return "\n".join(lines)


LITE = ("status", "source_ref", "cataloghi", "values_by_source")


def mx_lite(v, vault_dir: Path, stems: list[str]) -> str:
    """A note read directly (no fields asked): its body as a person reads it, then the few fields
    an answer needs and the body does not carry: status, the source, the catalogues and, only if
    the sources disagree, each value with its source. The other metadata (classification, links,
    summary, the domain keys the body's tables already show) are reached only with a query."""
    meta = {Path(r["path"]).stem: r for r in v.query({"paths": stems}, fields=list(LITE))}
    out = []
    for stem in stems:
        r = meta.get(stem)
        if not r:
            continue
        text = (vault_dir / r["path"]).read_text(encoding="utf-8")
        body = text.split("---", 2)[2].strip() if text.startswith("---") else text.strip()
        tail = [f"status: {r['status']}" if r.get("status") else "",
                f"source: {r['source_ref']}" if r.get("source_ref") else "",
                f"catalogues: {_cell(r['cataloghi'])}" if r.get("cataloghi") else ""]
        lines = [body, " · ".join(t for t in tail if t)]
        if r.get("values_by_source"):
            lines.append("conflict: " + _conflicts(r["values_by_source"]))
        out.append("\n".join(x for x in lines if x))
    return "\n\n".join(out)


class FieldAccess:
    """The most selective read each format defines in a standard way (PROTOCOL.md, section 4).

    MX: Mosaix `query` (RFC 0002, mosaix-py) on the notes found, with `fields`: type, status, the
        asked attribute as domain key, values_by_source (all of it if no attribute is named),
        source_ref. Never bodies. A catalogue row
        note found brings, through `linked_from`, the items it links.
    BM: the observations of the asked category, as Basic Memory indexes them (all of them if no
        attribute is named).
    Others: no field access in the format; the whole note.
    """

    def __init__(self, vault_dir: Path, kind: str, render: str = "lines"):
        self.kind = kind
        self.render = render
        self.dir = vault_dir
        if kind == "MX":
            sys.path.insert(0, str(HERE.parent.parent / "mosaix-py" / "src"))
            from mosaix.query import Vault
            self.v = Vault(vault_dir)

    def slice(self, hits: list[dict], attr: str | None, max_chars: int) -> str:
        if self.kind == "MX":
            key = slug((attr or "").replace("°", ""))
            fields = ["type", "status", key, "values_by_source", "source_ref"]
            stems = [Path(h["id"]).stem for h in hits]
            rows = self.v.query({"paths": stems}, fields=fields)
            rows += self.v.query({"linked_from": [s for s in stems if " - size " in s], "types": ["item"]},
                                 fields=fields)
            seen, kept = set(), []
            for r in rows:
                if r["path"] in seen:
                    continue
                seen.add(r["path"])
                vbs = r.get("values_by_source") or {}
                if attr and isinstance(vbs, dict):
                    r["values_by_source"] = {attr: vbs[attr]} if attr in vbs else None
                kept.append(r)
            return mx_rows(kept, self.render)
        if self.kind == "BM":
            cat = slug((attr or "").split(" (")[0])
            out = []
            for h in hits:
                lines = h["text"].splitlines()
                title = next((ln[7:] for ln in lines if ln.startswith("title: ")), h["id"])
                # no attribute named: every observation of the note, never nothing
                obs = [ln for ln in lines if ln.startswith(f"- [{cat}] " if attr else "- [")]
                out.append(f"[note: {title}]" + ("\n" + "\n".join(obs) if obs else ""))
            return "\n".join(out)
        parts = []
        for h in hits:
            text = h["text"] if len(h["text"]) <= max_chars else h["text"][:max_chars] + "\n[cut]"
            parts.append(f"[note: {h['id']}]\n{text}")
        return "\n\n".join(parts)


def vault_notes(vault: Path) -> list[dict]:
    out = []
    for p in sorted(vault.rglob("*.md")):
        rel = p.relative_to(vault).as_posix()
        if rel.startswith(SEARCHED):
            out.append({"id": rel, "doc": rel, "source": "vault",
                        "text": p.read_text(encoding="utf-8", errors="replace")})
    return out


def query_of(q: dict) -> str:
    said = " ".join(m["content"] for m in q.get("history") or [] if m["role"] == "user")
    return f"{said} {q['question']}".strip()
