"""Vault-level checks: incoming links, wikilink rewriting, the built-in §10 check and the
way to the reference checker. Split from `vault.py` with no behaviour change."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .notefile import (
    CORE_KEYS, DOSSIER_ORIGINS, ENTITY_TYPES, LEDGER_NAMES, MOC_NAMES, ULID_RE,
    WIKILINK, _names, dossier_members, is_dossier, is_superseded,
)


def _reference_checker():
    """The reference checker lives once, in the `mosaix-format` library (`mosaix._audit`, generated
    from audit_reference.py by scripts/sync_checker.py). Installed package first; from a clone of
    the repository, the sibling `mosaix-py/src`."""
    try:
        from mosaix import _audit
        return _audit
    except ImportError:
        import sys
        src = Path(__file__).resolve().parent.parent / "mosaix-py" / "src"
        if (src / "mosaix" / "_audit.py").is_file():
            sys.path.insert(0, str(src))
            from mosaix import _audit
            return _audit
    raise RuntimeError("The check tool needs the mosaix-format library: pip install 'mosaix-format>=2.1'")


def _incoming(notes: dict[str, dict], all_stems: dict[str, Path]) -> dict[str, int]:
    """Link entranti per stem: wikilink nel body piu' voci `links` che esistono davvero.

    Serve sia al controllo degli orfani (E007) sia a `delete_note` (guardia: non si
    cancella una nota che qualcuno linka) e a `move_note` (i link vanno riscritti).
    """
    incoming: dict[str, int] = defaultdict(int)
    for n in notes.values():
        for target in set(WIKILINK.findall(n["body"])):
            incoming[target.strip().split("/")[-1]] += 1
        if n["fm"]:
            for t_raw in (n["fm"].get("links", []) or []):
                t = str(t_raw).strip()
                if not ULID_RE.match(t) and t in all_stems:
                    incoming[t] += 1
    return incoming


def _rewrite_wikilinks(text: str, old_stem: str, new_stem: str) -> tuple[str, int]:
    """Riscrive `[[vecchio]]` in `[[nuovo]]`, anche con alias, ancora o prefisso cartella."""
    count = 0

    def _sub(m: re.Match) -> str:
        nonlocal count
        target = m.group(1)
        prefix, _, last = target.rpartition("/")
        if last != old_stem:
            return m.group(0)
        count += 1
        new_target = f"{prefix}/{new_stem}" if prefix else new_stem
        return m.group(0).replace(target, new_target, 1)

    return WIKILINK.sub(_sub, text), count


# ── Conformance checker (§10 core rules) ────────────────────────────────────
def _check(
    notes: dict[str, dict],
    all_stems: dict[str, Path],
    target_rel: str | None,
) -> dict:
    """Minimal §10 conformance check. Returns errors/warnings dicts."""
    errors: list[dict] = []
    warnings: list[dict] = []

    # Phase 1: incoming link counts across ALL notes (needed for the orphan check)
    incoming = _incoming(notes, all_stems)

    # Phase 2: per-note checks
    checked: dict[str, dict] = {}
    has_moc = has_meta = has_ledger = False
    entity_count = 0

    for rel_key, n in notes.items():
        rel = n["rel"]
        if target_rel and rel != target_rel:
            continue
        checked[rel_key] = n
        fm, body = n["fm"], n["body"]
        stem = n["stem"]
        low = stem.lower()

        if n["is_meta"]:
            has_meta = True
        if low in LEDGER_NAMES:
            has_ledger = True

        if fm is None:
            errors.append({"id": "E001", "message": f"{rel}: no frontmatter"})
            continue

        ntype = str(fm.get("type", "")).lower()
        if ntype == "moc" or "moc" in low or low in MOC_NAMES:
            has_moc = True

        for k in CORE_KEYS:
            if k == "title":
                continue
            if k not in fm or fm[k] in ("", [], None):
                errors.append({"id": "E002", "message": f"{rel}: missing `{k}`"})

        s = str(fm.get("summary", ""))
        if s and not (120 <= len(s) <= 240):
            errors.append({"id": "E003", "message": f"{rel}: summary length {len(s)} (120–240)"})

        kw = fm.get("keywords", [])
        if isinstance(kw, list) and kw and not (6 <= len(kw) <= 8):
            errors.append({"id": "E004", "message": f"{rel}: keywords count {len(kw)} (6–8)"})

        ents = fm.get("entities", [])
        if isinstance(ents, list):
            if ents:
                entity_count += 1
            for e in ents:
                if isinstance(e, dict) and str(e.get("type", "")).lower() not in ENTITY_TYPES:
                    errors.append({"id": "E005", "message": f"{rel}: entity type `{e.get('type')}` not allowed"})

        note_id = fm.get("id")
        if not note_id:
            warnings.append({"id": "W003", "message": f"{rel}: missing `id` (required from v2.0; generate a ULID)"})
        elif not ULID_RE.match(str(note_id)):
            warnings.append({"id": "W004", "message": f"{rel}: `id` is not a valid ULID: `{note_id}`"})

        for t_raw in fm.get("links", []) or []:
            t = str(t_raw).strip()
            if ULID_RE.match(t):
                pass  # id-first resolution: accepted, full resolution skipped in minimal check
            elif t not in all_stems:
                errors.append({"id": "E009", "message": f"{rel}: links target `{t}` does not exist"})

        if ntype == "document":
            frags = fm.get("fragments", []) or []
            if len(frags) < 2:
                errors.append({"id": "E010", "message": f"{rel}: document with {len(frags)} fragments (≥2)"})
            for f in frags:
                if str(f) not in all_stems:
                    errors.append({"id": "E011", "message": f"{rel}: fragment `{f}` does not exist"})

        if is_dossier(fm):
            dos = fm["dossier"]
            crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
            for key, val in (("dossier.kind", dos.get("kind")), ("dossier.criterion.description", crit.get("description"))):
                if not str(val or "").strip():
                    errors.append({"id": "E016", "message": f"{rel}: dossier without `{key}` (§6.1)"})
            excluded = set(_names(fm, "excluded"))
            for x in sorted(excluded & (set(_names(fm, "fragments")) | set(_names(fm, "links")))):
                errors.append({"id": "E017",
                               "message": f"{rel}: dossier lists excluded note `{x}` in fragments or links (§6.1)"})
            if "members" in fm and set(_names(fm, "fragments")) != set(dossier_members(fm, lambda s: s in all_stems)):
                warnings.append({"id": "W010",
                                 "message": f"{rel}: dossier fragments differ from members + added - excluded (stale dossier)"})
            basis = str(dos.get("basis") or "").strip()
            if basis and basis not in DOSSIER_ORIGINS:
                warnings.append({"id": "W011",
                                 "message": f"{rel}: dossier basis `{basis}` not one of document, model, owner"})

    # Phase 3: vault-level checks (only when not checking a single note)
    if not target_rel:
        for _rel_key, n in checked.items():
            stem = n["stem"]
            low = stem.lower()
            if (incoming.get(stem, 0) == 0 and not n["is_meta"]
                    and not is_superseded(stem, n["fm"])
                    and low not in LEDGER_NAMES and "moc" not in low and low not in MOC_NAMES):
                errors.append({"id": "E007", "message": f"{n['rel']}: orphan (no incoming link)"})
        if not has_moc:
            errors.append({"id": "E012", "message": "vault: no MOC note (type: moc, or Home/00-Index)"})
        if not has_meta:
            errors.append({"id": "E013", "message": "vault: no meta note (§5.4)"})
        if not has_ledger:
            errors.append({"id": "E014", "message": "vault: no open-questions ledger (§5.3)"})
        if checked and entity_count / len(checked) < 0.80:
            pct = f"{entity_count / len(checked):.0%}"
            errors.append({
                "id": "E015",
                "message": f"vault: entities coverage {entity_count}/{len(checked)} = {pct} (<80%)",
            })

    return {
        "errors": errors,
        "warnings": warnings,
        "notes_checked": len(checked),
        "conformant": len(errors) == 0,
    }
