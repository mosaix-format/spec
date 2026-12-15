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

    def __init__(self, vault_dir: Path, kind: str):
        self.kind = kind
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
            seen, out = set(), []
            for r in rows:
                if r["path"] in seen:
                    continue
                seen.add(r["path"])
                vbs = r.get("values_by_source") or {}
                if attr and isinstance(vbs, dict):
                    r["values_by_source"] = {attr: vbs[attr]} if attr in vbs else None
                out.append(json.dumps({k: v for k, v in r.items() if v not in (None, "", [], {})},
                                      ensure_ascii=False))
            return "\n".join(out)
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
