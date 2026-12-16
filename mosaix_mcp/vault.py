"""Vault operations for Mosaix Format: read, write, search, compose, check, list."""
from __future__ import annotations

import hashlib
import math
import os
import re
from collections import defaultdict
from pathlib import Path

from .safe_io import ConflictError, Transaction, VaultLock, atomic_write, file_version, recover, version_of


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

# ── Search mode ────────────────────────────────────────────────────────────────
# SEARCH_MODE env var: "reference" (default) = original substring count,
# "fusion" = BM25-like scoring on body + metadata field weighting.
# Used by benchmark F3/F4 to measure search quality delta.
SEARCH_MODE = os.environ.get("SEARCH_MODE", "reference")

# ── Mosaix constants (§3, §5, §10) ──────────────────────────────────────────

CORE_KEYS = ("title", "updated", "tags", "summary", "keywords", "rev")
ENTITY_TYPES = {"person", "company", "product", "project", "tool", "place", "document", "event"}
ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
WIKILINK = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
EMBED = re.compile(r"!\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")

KEY_ALIASES: dict[str, str] = {
    "titolo": "title", "aggiornato": "updated", "riassunto": "summary",
    "parole_chiave": "keywords", "mcp_entita": "entities", "mcp_relazioni": "relations",
    "mcp_collegamenti": "links", "mcp_rev": "rev", "mcp_frammenti": "fragments",
    "mcp_pool": "pool", "mcp_layout": "layout", "tipo": "type", "stato": "status",
    # §6.1 dossier, primo livello
    "membri": "members", "aggiunte": "added", "esclusioni": "excluded", "link_esterni": "external_links",
}
# §6.1 dossier: le chiavi dentro la mappa `dossier` (e nel suo `criterion`), i valori di `origin`
DOSSIER_ALIASES: dict[str, str] = {
    "tipo": "kind", "criterio": "criterion", "descrizione": "description", "filtri": "filters",
    "origine": "basis", "origin": "basis", "base": "basis", "cartelle": "folders", "tipi": "types", "entita": "entities", "documenti": "documents",
}
DOSSIER_ORIGINS = {"document", "model", "owner"}
DOSSIER_ORIGIN_ALIASES: dict[str, str] = {"documento": "document", "catalogo": "document", "modello": "model",
                                          "proprietario": "owner", "titolare": "owner"}
ITEM_ALIASES: dict[str, str] = {"nome": "name", "tipo": "type", "da": "from", "a": "to"}
VALUE_ALIASES: dict[str, str] = {
    "persona": "person", "azienda": "company", "prodotto": "product", "progetto": "project",
    "strumento": "tool", "luogo": "place", "documento": "document", "evento": "event",
    "sintesi": "synthesis",
    "ok": "sourced", "confermare": "to-confirm", "superato": "superseded",
}

EXCLUDED_DIRS = {".mosaix", "_inbox", "_private", ".obsidian", ".git", "node_modules", ".trash", "__pycache__", ".vault-ingest"}
META_NAMES = {"conventions", "metodo e convenzioni", "claude", "readme", "taxonomy", "tag index", "tassonomia", "indice tag"}
META_DIRS = {"_meta", "99-meta", "meta"}
LEDGER_NAMES = {"open questions", "assunzioni da confermare", "domande aperte"}
MOC_NAMES = {"home", "00-index", "index", "00-indice", "indice"}
RELIABILITY_MARKERS = ("✅", "⚠️", "🟢", "🟡", "❌", "status:", "sourced", "to-confirm")

# Suffisso che write_note applica alla versione precedente (R7)
SUPERSEDED_SUFFIX = "_superseded"
# Cartella di stato del server e dell'indice (lock, giornale, index.sqlite): mai una nota
STATE_DIR_NAME = ".mosaix"


def is_superseded(stem: str, fm: dict | None) -> bool:
    """Una nota ritirata non e' contenuto vivo.

    R7 prescrive di marcare `status: superseded` (e write_note aggiunge il suffisso
    `_superseded` al nome file). Un documento ritirato non puo' avere link entranti nel
    momento in cui nasce, quindi segnalarlo come orfano (E007) e' un falso positivo:
    il controllo va saltato per queste note.
    """
    if str((fm or {}).get("status", "")).strip().lower() == "superseded":
        return True
    return SUPERSEDED_SUFFIX in stem.lower()

# ── Minimal YAML subset parser ───────────────────────────────────────────────

def _split_flow(inner: str) -> list[str]:
    """Spezza l'interno di una lista o mappa flow sulle virgole a profondita' 0, fuori dalle virgolette."""
    parts, depth, cur, quote = [], 0, "", ""
    for ch in inner:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'" and (not cur.strip() or cur.rstrip().endswith((":", "[", "{", ","))):
            quote = ch
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        if ch == "," and depth == 0 and not quote:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _scalar(s: str):
    """Parse a YAML scalar: quoted string, inline list, inline dict (nested), or plain string."""
    s = s.strip()
    if not s:
        return ""
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_scalar(x) for x in _split_flow(inner)]
    if s.startswith("{") and s.endswith("}"):
        d: dict = {}
        for part in _split_flow(s[1:-1]):
            if ":" in part:
                k, v = part.split(":", 1)
                d[k.strip().strip("\"'")] = _scalar(v)
        return d
    return s


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _block_map(lines: list[str], i: int, indent: int) -> tuple[dict, int]:
    """Una mappa annidata in stile blocco (la `dossier:` del §6.1): le righe rientrate di almeno `indent` a
    partire dalla riga `i`. Restituisce la mappa e l'indice della prima riga dopo."""
    d: dict = {}
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if _indent(line) < indent or ":" not in line or line.lstrip().startswith("- "):
            break
        k, _, v = line.strip().partition(":")
        k, v = k.strip(), v.strip()
        nxt = i + 1
        while nxt < len(lines) and not lines[nxt].strip():
            nxt += 1
        if v == "" and nxt < len(lines) and _indent(lines[nxt]) > _indent(line):
            if lines[nxt].lstrip().startswith("- "):
                items, j = [], nxt
                while j < len(lines) and lines[j].lstrip().startswith("- ") and _indent(lines[j]) > _indent(line):
                    items.append(_scalar(lines[j].lstrip()[2:]))
                    j += 1
                d[k], i = items, j
            else:
                d[k], i = _block_map(lines, nxt, _indent(lines[nxt]))
            continue
        d[k] = _scalar(v)
        i += 1
    return d, i


def parse_frontmatter(text: str) -> tuple[dict | None, str]:
    """Extract and parse YAML frontmatter block. Returns (fm_dict or None, body_str)."""
    if not text.startswith("---"):
        return None, text
    end = text.find("\n---", 3)
    if end < 0:
        return None, text
    block = text[3:end].strip("\n")
    body = text[end + 4:]
    fm: dict = {}
    key: str | None = None
    lines = block.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if not line.startswith((" ", "\t")) and ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            nxt = i + 1
            while nxt < len(lines) and not lines[nxt].strip():
                nxt += 1
            if (val == "" and nxt < len(lines) and lines[nxt].startswith((" ", "\t"))
                    and not lines[nxt].lstrip().startswith("- ") and ":" in lines[nxt]):
                fm[key], i = _block_map(lines, nxt, _indent(lines[nxt]))
                continue
            fm[key] = [] if val == "" else ("" if val in ("|", ">") else _scalar(val))
        elif key is not None and line.lstrip().startswith("- "):
            item = line.lstrip()[2:].strip()
            if not isinstance(fm.get(key), list):
                fm[key] = []
            if ":" in item and not item.startswith(("\"", "'", "[", "{")):
                d: dict = {}
                k, _, v = item.partition(":")
                d[k.strip()] = _scalar(v)
                j = i + 1
                while (j < len(lines) and lines[j].startswith((" ", "\t"))
                       and not lines[j].lstrip().startswith("- ") and ":" in lines[j]):
                    k2, _, v2 = lines[j].strip().partition(":")
                    d[k2.strip()] = _scalar(v2)
                    j += 1
                fm[key].append(d)
                i = j
                continue
            else:
                fm[key].append(_scalar(item))
        elif key is not None and isinstance(fm.get(key), str):
            fm[key] = (fm[key] + " " + line.strip()).strip()
        i += 1
    return fm, body


def normalise(fm: dict) -> dict:
    """Map aliased keys/values to the canonical Mosaix vocabulary."""
    out: dict = {}
    for k, v in fm.items():
        canon = KEY_ALIASES.get(k, k)
        if canon in out and canon != k:
            continue
        out[canon] = v
    for key in ("entities", "relations"):
        if isinstance(out.get(key), list):
            items = []
            for it in out[key]:
                if isinstance(it, dict):
                    d = {ITEM_ALIASES.get(ik, ik): iv for ik, iv in it.items()}
                    if "type" in d:
                        t = str(d["type"]).lower()
                        d["type"] = VALUE_ALIASES.get(t, t)
                    items.append(d)
                else:
                    items.append(it)
            out[key] = items
    for key in ("type", "status"):
        if key in out and isinstance(out[key], str):
            v = out[key].lower()
            out[key] = VALUE_ALIASES.get(v, v)
    if isinstance(out.get("dossier"), dict):
        out["dossier"] = _canon_dossier(out["dossier"])
    return out


def _canon_dossier(d: dict) -> dict:
    """La mappa `dossier` (§6.1) con chiavi e valori in alias resi canonici, a ogni livello."""
    out: dict = {}
    for k, v in d.items():
        canon = DOSSIER_ALIASES.get(k, k)
        if canon in out and canon != k:
            continue
        out[canon] = _canon_dossier(v) if isinstance(v, dict) else v
    if isinstance(out.get("basis"), str):   # 2.0: `basis` (1.x `origin`, still read)
        o = out["basis"].lower()
        out["basis"] = DOSSIER_ORIGIN_ALIASES.get(o, o)
    return out


def _names(fm: dict, key: str) -> list[str]:
    v = fm.get(key) or []
    return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()]


def is_dossier(fm: dict | None) -> bool:
    """Un dossier (§6.1): una nota con la mappa `dossier` nel frontmatter."""
    return isinstance((fm or {}).get("dossier"), dict)


def dossier_members(fm: dict, exists) -> list[str]:
    """Le note di un dossier: `members` + `added` - `excluded`, quelle che esistono (`exists(stem)`).
    Senza `members` (un dossier scritto a mano) valgono i suoi `fragments`, tolte le esclusioni."""
    excluded = set(_names(fm, "excluded"))
    base = _names(fm, "members") if "members" in fm else _names(fm, "fragments")
    return [s for s in dict.fromkeys(base + _names(fm, "added")) if s not in excluded and exists(s)]


def _flow(v) -> str:
    """A value inside a flow map or list: maps and lists recurse, strings are quoted when needed."""
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_flow(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ", ".join(_flow(x) for x in v) + "]"
    sv = "~" if v is None else str(v)
    if v is not None and (any(c in sv for c in ':#{}[],"\'') or sv != sv.strip() or not sv):
        sv = '"' + sv.replace('"', '\\"') + '"'
    return sv


def serialize_frontmatter(fm: dict) -> str:
    """Serialize a dict to YAML frontmatter (Mosaix subset). Returns '---\\n...\\n---\\n'.
    A nested map (the §6.1 `dossier` block) is written as a flow map, which every Mosaix reader parses."""
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, dict):
            lines.append(f"{k}: {_flow(v)}")
            continue
        if isinstance(v, list):
            if not v:
                lines.append(f"{k}: []")
            elif isinstance(v[0], dict):
                lines.append(f"{k}:")
                for item in v:
                    parts = ", ".join(f"{ik}: {iv}" for ik, iv in item.items())
                    lines.append(f"  - {{{parts}}}")
            else:
                serialized: list[str] = []
                for x in v:
                    sx = str(x)
                    if any(c in sx for c in ', []{}"\' '):
                        sx = f'"{sx}"'
                    serialized.append(sx)
                lines.append(f"{k}: [{', '.join(serialized)}]")
        else:
            sv = str(v) if v is not None else "~"
            if v is not None and any(c in sv for c in ':#{}[]|>"\'') or (sv and sv[0] in " \t"):
                sv = f'"{sv}"'
            lines.append(f"{k}: {sv}")
    lines.append("---")
    return "\n".join(lines) + "\n"


# ── Note validation ──────────────────────────────────────────────────────────

def new_ulid() -> str:
    """A new ULID: 48-bit millisecond time + 80 random bits, Crockford Base32."""
    import secrets
    import time
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    n = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "".join(alphabet[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _validate_note(fm: dict) -> list[str]:
    """Return a list of §10 violation strings for a single note's frontmatter (2.0 rules)."""
    nfm = normalise(dict(fm))
    violations: list[str] = []
    nid = str(nfm.get("id") or "").strip()
    if nid and not ULID_RE.match(nid):
        violations.append(f"`id` is not a valid ULID: `{nid}` (E019)")
    q = nfm.get("question")
    if isinstance(q, str) and q.strip() and not q.strip().endswith("?"):
        violations.append("question must end with `?` (E021)")
    o = nfm.get("origin")
    if isinstance(o, str) and o.strip() and o.strip().lower() not in ("human", "distilled", "observed"):
        violations.append(f"origin `{o}` must be human, distilled or observed (E022)")
    a = nfm.get("as_of")
    if a not in (None, "", []) and not DATE_RE.match(str(a).strip()):
        violations.append(f"as_of `{a}` must be a date YYYY-MM-DD (E023)")
    if is_dossier(nfm):
        dos = nfm["dossier"]
        crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
        if not str(dos.get("kind") or "").strip():
            violations.append("dossier without `dossier.kind` (E016)")
        if not str(crit.get("description") or "").strip():
            violations.append("dossier without `dossier.criterion.description` (E016)")
        excluded = set(_names(nfm, "excluded"))
        for x in sorted(excluded & (set(_names(nfm, "fragments")) | set(_names(nfm, "links")))):
            violations.append(f"dossier lists excluded note `{x}` in fragments or links (E017)")
    for k in CORE_KEYS:
        if k == "title":
            continue
        if k not in nfm or nfm[k] in ("", [], None):
            violations.append(f"missing required key: `{k}`")
    s = str(nfm.get("summary", ""))
    if s and not (120 <= len(s) <= 240):
        violations.append(f"summary length {len(s)} must be 120–240 characters")
    kw = nfm.get("keywords", [])
    if isinstance(kw, list) and kw and not (6 <= len(kw) <= 8):
        violations.append(f"keywords count {len(kw)} must be 6–8")
    for e in nfm.get("entities", []) or []:
        if isinstance(e, dict) and str(e.get("type", "")).lower() not in ENTITY_TYPES:
            violations.append(f"entity type `{e.get('type')}` not in allowed types")
    return violations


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


# ── VaultIndex ───────────────────────────────────────────────────────────────

class VaultIndex:
    """In-memory index of all Mosaix notes in a vault directory."""

    def __init__(self, vault_path: Path) -> None:
        self.root = vault_path
        # Chiave = path relativo, NON stem: `README` vive in decine di cartelle, e
        # indicizzare per stem teneva solo l'ultimo file letto — le altre note
        # sparivano da search/list_notes e un path completo ne restituiva un'altra.
        self._notes: dict[str, dict] = {}         # rel → {path, rel, stem, fm, body, is_meta}
        self._by_rel: dict[str, str] = {}         # normalised rel → rel
        self._by_stem: dict[str, list[str]] = {}  # stem → [rel, …]; >1 = ambiguo
        self._all_stems: dict[str, Path] = {}     # all .md stems (incl. excluded dirs)
        self._lock = VaultLock(vault_path)
        # una scrittura a piu' file interrotta (crash a meta') si annulla prima di leggere il vault
        self.recovered: list[str] = []
        if (vault_path / ".mosaix" / "journal.json").exists():
            with self._lock:
                self.recovered = recover(vault_path)
        self._scan()

    def __len__(self) -> int:
        return len(self._notes)

    def _index_rel(self, rel: str) -> None:
        """Registra un path negli indici: per path (con e senza .md) e per stem."""
        low = rel.lower()
        self._by_rel[low] = rel
        self._by_rel[low.removesuffix(".md")] = rel
        stem = Path(rel).stem
        rels = self._by_stem.setdefault(stem, [])
        if rel not in rels:
            rels.append(rel)

    def _unindex_rel(self, rel: str) -> None:
        """Rimuove un path dagli indici.

        Non tocca `_all_stems`: copre anche le directory escluse e, per lo stesso
        stem, puo' puntare a un file diverso da questo.
        """
        for key in [k for k, v in self._by_rel.items() if v == rel]:
            self._by_rel.pop(key, None)
        stem = Path(rel).stem
        rels = self._by_stem.get(stem)
        if rels and rel in rels:
            rels.remove(rel)
            if not rels:
                self._by_stem.pop(stem, None)

    def _scan(self) -> None:
        """Walk vault and build in-memory index."""
        for p in self.root.rglob("*.md"):
            rel_parts = p.relative_to(self.root).parts
            self._all_stems.setdefault(p.stem, p)
            if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
                continue
            rel = "/".join(rel_parts)
            try:
                data = p.read_bytes()
            except OSError:
                continue
            # newlines as read_text gave them before (#35 needs the bytes for the version)
            text = data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            fm, body = parse_frontmatter(text)
            if fm is not None:
                fm = normalise(fm)
            is_meta = (p.stem.lower() in META_NAMES
                       or any(part.lower() in META_DIRS for part in rel_parts[:-1]))
            self._notes[rel] = {"path": p, "rel": rel, "stem": p.stem,
                                "fm": fm, "body": body, "is_meta": is_meta, "version": version_of(data)}
            self._index_rel(rel)

    def _resolve_ref(self, path: str) -> str | None:
        """Risolve path o stem a un rel. None se non esiste; ValueError se ambiguo."""
        key = str(path).strip().lower().rstrip("/").replace("\\", "/")
        if key in self._by_rel:
            return self._by_rel[key]
        rels = self._by_stem.get(str(path).strip(), [])
        if len(rels) == 1:
            return rels[0]
        if len(rels) > 1:
            raise ValueError(
                f"Ambiguous note name {str(path)!r}: {len(rels)} notes share it "
                f"({', '.join(sorted(rels)[:6])}{' …' if len(rels) > 6 else ''}). "
                f"Use the relative path."
            )
        return None

    def _resolve(self, path: str) -> tuple[str, dict]:
        """Resolve a user path to (rel, note_info). Raises KeyError if not found."""
        try:
            rel = self._resolve_ref(path)
        except ValueError as exc:
            raise KeyError(str(exc)) from exc
        if rel is None:
            raise KeyError(f"Note not found: {path!r}")
        return rel, self._notes[rel]

    # ── public tools ────────────────────────────────────────────────────────

    def read_note(self, path: str) -> dict:
        """Read a note. Returns {frontmatter, body, path}."""
        rel, n = self._resolve(path)
        # dal disco, non dalla cache: il `version` restituito deve essere quello del testo letto
        try:
            data = n["path"].read_bytes()
        except FileNotFoundError:
            raise KeyError(f"Note not found on disk: {rel!r}") from None
        if version_of(data) != n.get("version"):
            self._reload(rel, data)
            n = self._notes[rel]
        return {"frontmatter": n["fm"] or {}, "body": n["body"], "path": n["rel"],
                "version": version_of(data)}

    def _search_fusion(self, query: str,
                       include_superseded: bool = False) -> list[dict]:
        """BM25-like fusion search: body + metadata field weighting.

        Three-branch scoring (approximation of production weights):
          - body:     BM25(body_text)        weight 0.55
          - meta:     BM25(summary+keywords) weight 0.25
          - title:    exact/partial match    weight 0.20

        BM25 params: k1=1.5, b=0.75 (standard).
        """
        k1, b = 1.5, 0.75
        q_terms = query.lower().split()
        if not q_terms:
            return []

        # Pre-compute average doc lengths
        body_lengths: list[int] = []
        meta_lengths: list[int] = []
        active_notes: list[tuple[str, dict]] = []

        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            active_notes.append((_rel, n))
            body_lengths.append(len(n["body"].split()))
            fm = n["fm"] or {}
            meta_text = " ".join([
                str(fm.get("summary", "")),
                " ".join(str(k) for k in fm.get("keywords", []) if isinstance(fm.get("keywords"), list)),
                " ".join(str(e.get("name", "")) for e in fm.get("entities", [])
                         if isinstance(e, dict) and isinstance(fm.get("entities"), list)),
            ])
            meta_lengths.append(len(meta_text.split()))

        if not active_notes:
            return []

        N = len(active_notes)
        avgdl_body = sum(body_lengths) / N if N else 1
        avgdl_meta = sum(meta_lengths) / N if N else 1

        def bm25_score(text: str, dl: int, avgdl: float) -> float:
            """BM25 score for all query terms against a text."""
            words = text.lower().split()
            if not words:
                return 0.0
            score = 0.0
            for term in q_terms:
                tf = words.count(term) if len(term) >= 3 else text.lower().count(term)
                if tf == 0:
                    continue
                # IDF approximation: log(N / (df + 0.5)) — estimate df from tf presence
                # Since we compute per-document, use a simplified IDF
                idf = math.log(N + 1)  # constant boost, varies by corpus size
                numerator = tf * (k1 + 1)
                denominator = tf + k1 * (1 - b + b * dl / avgdl)
                score += idf * numerator / denominator
            return score

        results: list[dict] = []
        for idx, (_rel, n) in enumerate(active_notes):
            fm = n["fm"] or {}

            # Branch 1: body (weight 0.55)
            body_score = bm25_score(n["body"], body_lengths[idx], avgdl_body)

            # Branch 2: metadata (weight 0.25)
            meta_text = " ".join([
                str(fm.get("summary", "")),
                " ".join(str(k) for k in fm.get("keywords", []) if isinstance(fm.get("keywords"), list)),
                " ".join(str(e.get("name", "")) for e in fm.get("entities", [])
                         if isinstance(e, dict) and isinstance(fm.get("entities"), list)),
            ])
            meta_score = bm25_score(meta_text, meta_lengths[idx], avgdl_meta)

            # Branch 3: title (weight 0.20)
            title = str(fm.get("title", n["stem"])).lower()
            title_score = 0.0
            for term in q_terms:
                if term in title:
                    title_score += 2.0  # exact substring bonus
                    if title.startswith(term) or f" {term}" in title:
                        title_score += 1.0  # prefix/word-boundary bonus

            # Fusion
            total = body_score * 0.55 + meta_score * 0.25 + title_score * 0.20

            if total > 0:
                results.append({
                    "path": n["rel"],
                    "title": fm.get("title", n["stem"]),
                    "summary": fm.get("summary", ""),
                    "score": round(total, 4),
                    "version": n.get("version"),
                })

        results.sort(key=lambda x: -x["score"])
        return results

    def search(self, query: str, field: str | None = None,
               include_superseded: bool = False) -> list[dict]:
        """Search notes: first the notes the question names by title, `id` or code (step 0, #33,
        `match` says which), then the text ranking of `_search_ranked`. ≤20 results."""
        ranked = self._search_ranked(query, field, include_superseded)
        if field is not None:
            return ranked
        from .resolve import resolve
        named = resolve(self._notes, query, include_superseded, is_superseded)
        if not named:
            return ranked
        by_path = {r["path"]: r for r in ranked}
        first = []
        for rel, how in named:
            n = self._notes[rel]
            fm = n["fm"] or {}
            hit = by_path.pop(rel, None) or {"path": rel, "title": fm.get("title", n["stem"]),
                                             "summary": fm.get("summary", ""), "score": None}
            first.append({**hit, "match": how})
        return (first + [r for r in ranked if r["path"] in by_path])[:20]

    def _search_ranked(self, query: str, field: str | None = None,
                       include_superseded: bool = False) -> list[dict]:
        """Rank notes by text. Mode depends on SEARCH_MODE env var:
          - "reference": substring count across frontmatter fields (original)
          - "fusion": BM25 body + metadata field weighting (Mnemora approximation)

        Returns ≤20 results by score.
        """
        if SEARCH_MODE == "fusion" and field is None:
            return self._search_fusion(query, include_superseded)

        # Original reference search (substring count)
        q = query.lower()
        fields = [field] if field else ["summary", "keywords", "title"]
        results: list[dict] = []

        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            fm = n["fm"] or {}
            score = 0
            for f in fields:
                if f == "title":
                    score += str(fm.get("title", n["stem"])).lower().count(q)
                elif f == "summary":
                    score += str(fm.get("summary", "")).lower().count(q)
                elif f == "keywords":
                    kw = fm.get("keywords", [])
                    if isinstance(kw, list):
                        score += sum(q in str(k).lower() for k in kw)
                elif f == "entities":
                    ents = fm.get("entities", [])
                    if isinstance(ents, list):
                        score += sum(q in str(e.get("name", "")).lower()
                                     for e in ents if isinstance(e, dict))
                elif f == "body":
                    score += n["body"].lower().count(q)
            if score > 0:
                results.append({
                    "path": n["rel"],
                    "title": fm.get("title", n["stem"]),
                    "summary": fm.get("summary", ""),
                    "score": score,
                    "version": n.get("version"),
                })

        results.sort(key=lambda x: -x["score"])
        return results

    def list_notes(self, tag: str | None = None, note_type: str | None = None,
                   include_superseded: bool = False) -> list[dict]:
        """List notes with optional tag/type filter, sorted by updated descending.

        Le note ritirate (R7) restano fuori dal catalogo di default: sono storia. Si
        includono con `include_superseded=True`.
        """
        out: list[dict] = []
        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            fm = n["fm"] or {}
            if note_type and str(fm.get("type", "")).lower() != note_type.lower():
                continue
            tags = fm.get("tags", [])
            if isinstance(tags, str):
                tags = [tags]
            if tag and tag not in [str(t) for t in (tags or [])]:
                continue
            out.append({
                "path": n["rel"],
                "title": fm.get("title", n["stem"]),
                "type": fm.get("type", ""),
                "tags": tags or [],
                "updated": str(fm.get("updated", "")),
                "summary": fm.get("summary", ""),
                "version": n.get("version"),
            })
        out.sort(key=lambda x: x["updated"] or "", reverse=True)
        return out

    def compose(self, path: str, mode: str = "text", fragments: list[str] | None = None) -> dict:
        _rel, n = self._resolve(path)
        stem = n["stem"]
        fm = n["fm"] or {}
        dossier = is_dossier(fm)
        if str(fm.get("type", "")).lower() != "document" and not dossier:
            raise ValueError(f"{n['rel']!r} is not type: document nor a dossier")
        # un dossier si compone dai suoi membri risolti (§6.1), non da `fragments` che puo' essere vecchio
        frags = (dossier_members(fm, lambda s: s in self._by_stem) if dossier
                 else fm.get("fragments", []) or [])
        if not frags:
            raise ValueError(f"{n['rel']}: no fragments declared")
        if fragments is not None:
            for f in fragments:
                if f not in frags:
                    raise ValueError(f"Fragment not requested by document: {f!r}")
        target_frags = fragments if fragments is not None else frags
        parts: list[str] = []
        frag_paths: list[str] = []
        frag_meta: list[dict] = []
        total_bytes = 0
        total_words = 0
        for frag_name in target_frags:
            frag_stem = str(frag_name).strip()
            frag_rel = self._resolve_ref(frag_stem)   # ValueError se lo stem e' ambiguo
            if frag_rel is not None:
                frag_n = self._notes[frag_rel]
                frag_paths.append(frag_n["rel"])
                body = frag_n["body"].strip()
                parts.append(body)
                b = len(body.encode("utf-8"))
                w = len(body.split())
                total_bytes += b
                total_words += w
                frag_meta.append({
                    "stem": frag_n["stem"],
                    "rel": frag_n["rel"],
                    "title": (frag_n["fm"] or {}).get("title", frag_n["stem"]),
                    "bytes": b,
                    "words": w,
                })
            elif frag_stem in self._all_stems:
                raise ValueError(f"Fragment {frag_name!r} exists but is in an excluded directory")
            else:
                raise ValueError(f"Fragment not found: {frag_name!r}")
        composed_text = "\n\n---\n\n".join(parts)
        if mode == "text":
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_paths, "composed_text": composed_text}
        if mode == "structure":
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_meta, "total_bytes": total_bytes,
                    "total_words": total_words}
        if mode == "file":
            out_dir = self.root / "_composed"
            out_dir.mkdir(parents=True, exist_ok=True)
            file_path = out_dir / f"{n['stem']}.txt"
            atomic_write(file_path, composed_text)
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_paths, "composed_path": str(file_path),
                    "bytes": len(composed_text.encode("utf-8")),
                    "sha256": hashlib.sha256(composed_text.encode("utf-8")).hexdigest()}
        raise ValueError(f"unknown mode: {mode!r}")

    def list_dossiers(self, kind: str | None = None) -> list[dict]:
        """I dossier del vault (§6.1): titolo, tipo, criterio, origine, quante note raccolgono, se sono vecchi."""
        out: list[dict] = []
        for _rel, n in self._notes.items():
            fm = n["fm"] or {}
            if not is_dossier(fm) or is_superseded(n["stem"], fm):
                continue
            dos = fm["dossier"]
            if kind and str(dos.get("kind", "")).lower() != kind.lower():
                continue
            crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
            members = dossier_members(fm, lambda s: s in self._by_stem)
            out.append({
                "path": n["rel"], "title": fm.get("title", n["stem"]), "kind": dos.get("kind", ""),
                "basis": dos.get("basis", ""), "origin": dos.get("basis", ""),  # `origin`: 1.x name, kept for clients
                "criterion": crit.get("description", ""),
                "notes": len(members), "stale": set(_names(fm, "fragments")) != set(members),
                "updated": str(fm.get("updated", "")),
            })
        out.sort(key=lambda x: (str(x["kind"]).lower(), str(x["title"]).lower()))
        return out

    def read_dossier(self, path: str) -> dict:
        """Un dossier (§6.1) con le sue note risolte: per ciascuna titolo, path e summary, cosi' una domanda che
        attraversa molte note parte da un gruppo gia' fatto senza leggere i corpi."""
        _rel, n = self._resolve(path)
        fm = n["fm"] or {}
        if not is_dossier(fm):
            raise ValueError(f"{n['rel']!r} is not a dossier (no `dossier` map, §6.1)")
        dos = fm["dossier"]
        members = dossier_members(fm, lambda s: s in self._by_stem)
        notes: list[dict] = []
        for stem in members:
            try:
                rel = self._resolve_ref(stem)
            except ValueError:
                rel = None
            m = self._notes.get(rel) if rel else None
            mfm = (m or {}).get("fm") or {}
            notes.append({"stem": stem, "path": rel, "title": mfm.get("title", stem),
                          "summary": mfm.get("summary", ""), "status": mfm.get("status", "")})
        return {
            "path": n["rel"], "title": fm.get("title", n["stem"]), "summary": fm.get("summary", ""),
            "kind": dos.get("kind", ""), "basis": dos.get("basis", ""), "origin": dos.get("basis", ""), "criterion": dos.get("criterion", {}),
            "added": _names(fm, "added"), "excluded": _names(fm, "excluded"),
            "external_links": _names(fm, "external_links"), "notes": notes,
            "stale": set(_names(fm, "fragments")) != set(members),
        }

    def check(self, path: str | None = None, target: str | None = None) -> dict:
        """Run the §10 conformance check with the reference checker (the library's `mosaix._audit`,
        generated from audit_reference.py): same codes and verdict, 1.x/2.0 by the version the vault
        declares (or `target`). With `path`, only that note's findings (vault-level ones are left out)."""
        _audit = _reference_checker()
        target_rel: str | None = None
        if path:
            try:
                _, n = self._resolve(path)
                target_rel = n["rel"]
            except KeyError:
                raise ValueError(f"Note not found: {path!r}")
        r = _audit.audit(self.root, target=target)
        out: dict[str, list] = {"errors": [], "warnings": [], "info": []}
        for f in r["findings"]:
            if target_rel and f["path"] != target_rel:
                continue
            out[{"error": "errors", "warning": "warnings", "info": "info"}[f["severity"]]].append(
                {"id": f["code"], "message": f["message"]})
        return {**out, "notes_checked": 1 if target_rel else r["notes"], "target": r["target"],
                "declared": r["mosaix"], "would_fail_2_0": r["would_fail_2_0"],
                "conformant": not out["errors"]}

    def update_dossier(self, path: str, add: list[str] | None = None, exclude: list[str] | None = None,
                       members: list[str] | None = None, unexclude: list[str] | None = None,
                       remove_added: list[str] | None = None, criterion: str | None = None,
                       basis: str | None = None, supersede: bool = True,
                       recompute: bool = False, if_version: str | None = None) -> dict:
        """Change a dossier (§6.1) and write it as a new version (R7: the previous one is kept as
        `*_superseded.md`, with the same id). `members` replaces the computed list; `add` / `exclude`
        are a person's choices. An exclusion is a decision: `unexclude` exists only for a person's
        explicit request, never for an automated step. `fragments` and `links` are recomputed as
        members + added - excluded, restricted to existing notes, and `members_rev` is refreshed.
        The body is not touched. `recompute=True` sets `members` to the notes that match the
        criterion's `filters` now (RFC 0002 §6), with the query engine; `added` and `excluded`
        are left as they are."""
        with self._lock:
            return self._update_dossier(path, add, exclude, members, unexclude, remove_added,
                                        criterion, basis, supersede, recompute, if_version)

    def _update_dossier(self, path, add, exclude, members, unexclude, remove_added,
                        criterion, basis, supersede, recompute, if_version) -> dict:
        import datetime
        self._begin_write()
        rel, n = self._resolve(path)
        self._check_version(n["path"], rel, if_version)
        if recompute:
            if members is not None:
                raise ValueError("give either members or recompute, not both")
            from .server import _query_engine
            engine = _query_engine()
            try:
                members = engine.Vault(self.root).dossier_members(rel)["computed"]
            except engine.QueryError as exc:
                raise ValueError(str(exc)) from exc
        text = n["path"].read_text(encoding="utf-8")
        raw, body = parse_frontmatter(text)
        if not is_dossier(normalise(dict(raw or {}))):
            raise ValueError(f"{rel!r} is not a dossier (no `dossier` map, §6.1)")
        fm = normalise(dict(raw))
        dos = dict(fm["dossier"])
        dos.pop("_deprecated_origin", None)
        exists = lambda s: s in self._by_stem or s in self._all_stems
        def resolve(names):
            out = []
            for x in names or []:
                x = str(x).strip()
                if x.endswith(".md"):
                    x = Path(x).stem
                if not exists(x):
                    raise ValueError(f"no note named {x!r}")
                out.append(x)
            return out
        cur_members = _names(fm, "members") if "members" in fm else []
        cur_added, cur_excl = _names(fm, "added"), _names(fm, "excluded")
        if members is not None:
            cur_members = resolve(members)
        cur_added = [x for x in dict.fromkeys(cur_added + resolve(add)) if x not in set(remove_added or [])]
        cur_excl = list(dict.fromkeys(cur_excl + resolve(exclude)))
        if unexclude:
            cur_excl = [x for x in cur_excl if x not in set(unexclude)]
        if criterion is not None:
            crit = dict(dos.get("criterion") or {}) if isinstance(dos.get("criterion"), dict) else {}
            crit["description"] = criterion
            dos["criterion"] = crit
        if basis is not None:
            if basis not in ("document", "model", "owner"):
                raise ValueError("basis must be document, model or owner")
            dos["basis"] = basis
        excluded = set(cur_excl)
        resolved = [s for s in dict.fromkeys(cur_members + cur_added) if s not in excluded and exists(s)]
        new = {}
        for k, v in fm.items():
            new[k] = v
        new["dossier"] = dos
        new["members"], new["added"], new["excluded"] = cur_members, cur_added, cur_excl
        new["fragments"] = resolved
        new["links"] = resolved
        new["members_rev"] = hashlib.sha256("\n".join(sorted(resolved)).encode("utf-8")).hexdigest()[:12]
        new["updated"] = datetime.date.today().isoformat()
        res = self.write_note(rel, new, body, supersede=supersede, if_version=if_version)
        return {**res, "notes": len(resolved), "fragments": resolved, "excluded": cur_excl}

    # ── safe writes ─────────────────────────────────────────────────────────
    #
    # Ogni scrittura passa da qui: lock sul vault (piu' processi server sullo stesso vault non
    # si accavallano), recupero di un giornale lasciato da un crash, controllo di versione
    # (`if_version`), validazione completa PRIMA di toccare il disco, scrittura atomica
    # (file temporaneo + rename) e, se i file sono piu' di uno, transazione con giornale.

    def _target(self, path: str) -> tuple[str, Path]:
        """Un path dato dal client, reso relativo e tenuto dentro il vault."""
        rel = str(path).strip().lstrip("/").replace("\\", "/")
        if not rel or rel.startswith("../") or "/../" in f"/{rel}/" or Path(rel).is_absolute():
            raise ValueError(f"VALIDATION_ERROR: path {path!r} is outside the vault")
        target = (self.root / rel)
        try:
            target.resolve().relative_to(self.root.resolve())
        except ValueError:
            raise ValueError(f"VALIDATION_ERROR: path {path!r} is outside the vault") from None
        if any(part == ".mosaix" for part in Path(rel).parts):
            raise ValueError(f"VALIDATION_ERROR: {path!r} is inside the server's state folder")
        return rel, target

    def _begin_write(self) -> None:
        """Dentro il lock: annulla una scrittura a meta' lasciata da un altro processo."""
        restored = recover(self.root)
        for rel in restored:
            self._reload(rel)

    def _reload(self, rel: str, data: bytes | None = None) -> None:
        """Rilegge un file dal disco nell'indice (o lo toglie, se non c'e' piu')."""
        p = self.root / rel
        rel_parts = Path(rel).parts
        if not p.exists():
            self._notes.pop(rel, None)
            self._unindex_rel(rel)
            if self._all_stems.get(p.stem) == p:
                self._all_stems.pop(p.stem, None)
            return
        self._all_stems.setdefault(p.stem, p)
        if p.suffix != ".md" or any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
            return
        if data is None:
            data = p.read_bytes()
        fm, body = parse_frontmatter(data.decode("utf-8", errors="replace"))
        if fm is not None:
            fm = normalise(fm)
        is_meta = (p.stem.lower() in META_NAMES
                   or any(part.lower() in META_DIRS for part in rel_parts[:-1]))
        self._notes[rel] = {"path": p, "rel": rel, "stem": p.stem,
                            "fm": fm, "body": body, "is_meta": is_meta, "version": version_of(data)}
        self._index_rel(rel)
        self._all_stems[p.stem] = p

    @staticmethod
    def _check_version(target: Path, rel: str, if_version: str | None) -> None:
        """`if_version` e' il `version` che il client ha letto (read_note): se il file e' cambiato
        da allora, la scrittura si rifiuta invece di cancellare il lavoro di un altro."""
        if if_version is None:
            return
        current = file_version(target)
        if current != str(if_version).strip():
            what = "was deleted" if current is None else f"is now at version {current}"
            raise ConflictError(
                f"CONFLICT: {rel!r} changed since you read it (you had {if_version}, it {what}). "
                f"Read it again, merge, and retry with the new version.")

    def _graph_violations(self, rel: str, fm: dict, body: str, check_links: bool = True) -> list[str]:
        """Le regole che dipendono dal resto del vault, controllate prima di scrivere (le stesse
        del checker): `id` unico tra le note vive (E020), `links` che risolvono (E008, E009),
        wikilink del body che risolvono (E006), frammenti di un documento che esistono (E011)."""
        nfm = normalise(dict(fm))
        out: list[str] = []
        stem = Path(rel).stem
        nid = str(nfm.get("id") or "").strip()
        live_new = not is_superseded(stem, nfm)
        if nid and live_new:
            for other_rel, o in self._notes.items():
                if other_rel == rel or is_superseded(o["stem"], o["fm"]):
                    continue
                if str((o["fm"] or {}).get("id") or "").strip() == nid:
                    out.append(f"duplicate `id` {nid}, already on {other_rel} (E020)")
        if not check_links:
            return out
        stems = set(self._all_stems) | {stem}
        ids = {str((o["fm"] or {}).get("id") or "").strip() for o in self._notes.values()} | {nid}
        for t_raw in nfm.get("links", []) or []:
            t = str(t_raw).strip()
            if not t:
                continue
            if ULID_RE.match(t):
                if t not in ids:
                    out.append(f"links id `{t}` does not resolve to any note (E008)")
            elif t not in stems:
                out.append(f"links target `{t}` does not exist (E009)")
        for target in sorted(set(WIKILINK.findall(body)) | set(EMBED.findall(body))):
            t = target.strip().split("/")[-1]
            if t not in stems and "." not in t:
                out.append(f"broken link [[{target.strip()}]] (E006)")
        if str(nfm.get("type", "")).lower() == "document":
            for f in nfm.get("fragments", []) or []:
                if str(f).strip() not in stems:
                    out.append(f"fragment `{f}` does not exist (E011)")
        return out

    def delete_note(self, path: str, force: bool = False, if_version: str | None = None,
                    dry_run: bool = False) -> dict:
        """Rimuovi una nota dal vault, con guardia sui link entranti (MCP-TOOL-SURFACE).

        Se altre note la linkano il server rifiuta, a meno di `force: true`. La via
        preferibile resta comunque R7: marcare `status: superseded` invece di cancellare.
        Il file viene rimosso dal disco, quindi non e' recuperabile.
        """
        with self._lock:
            self._begin_write()
            rel, n = self._resolve(path)
            target = n["path"]
            if not target.exists():
                raise ValueError(f"Note not found on disk: {n['rel']!r}")
            self._check_version(target, rel, if_version)

            incoming = _incoming(self._notes, self._all_stems).get(n["stem"], 0)
            if dry_run:
                # what the call would do, nothing written (MCP-TOOL-SURFACE: confirmation step)
                return {"path": rel, "dry_run": True, "would_delete": not incoming or force,
                        "incoming_refs": incoming, "needs_force": bool(incoming),
                        "version": file_version(target)}
            if incoming and not force:
                raise ValueError(
                    f"PERMISSION_DENIED: {n['rel']!r} has {incoming} incoming link(s). "
                    f"Pass force: true to delete anyway, or prefer R7: mark it "
                    f"`status: superseded` and keep the history."
                )

            target.unlink()
            self._notes.pop(rel, None)
            if self._all_stems.get(n["stem"]) == target:
                self._all_stems.pop(n["stem"], None)
            self._unindex_rel(rel)
            return {"path": rel, "deleted": True, "incoming_refs": incoming}

    # le chiavi del frontmatter che nominano altre note per stem (con i loro alias)
    NOTE_REF_KEYS = ("links", "mcp_collegamenti", "fragments", "mcp_frammenti", "members", "membri",
                     "added", "aggiunte", "excluded", "esclusioni")

    @classmethod
    def _rewrite_links_key(cls, fm: dict, old_stem: str, new_stem: str) -> int:
        """Riscrive i riferimenti al vecchio stem nel frontmatter: `links`, `fragments`, le liste
        di un dossier (`members`, `added`, `excluded`) e le relazioni nota→nota `{target, type}`.
        Restituisce quanti riferimenti ha cambiato."""
        changed = 0
        for key in cls.NOTE_REF_KEYS:
            vals = fm.get(key)
            if isinstance(vals, list):
                new_vals = [new_stem if isinstance(t, str) and t.strip() == old_stem else t for t in vals]
                changed += sum(1 for x, y in zip(vals, new_vals) if x is not y)
                fm[key] = new_vals
        for key in ("relations", "mcp_relazioni"):
            for item in fm.get(key) or []:
                if isinstance(item, dict) and str(item.get("target", "")).strip() == old_stem:
                    item["target"] = new_stem
                    changed += 1
        return changed

    def move_note(self, src: str, dst: str, if_version: str | None = None,
                  dry_run: bool = False, _fail_after: int | None = None) -> dict:
        """Sposta o rinomina una nota riscrivendo i wikilink entranti (MCP-TOOL-SURFACE).

        La destinazione non deve esistere. I riferimenti `[[stem]]` nel body e le voci
        `links:` vengono aggiornati in tutte le note che puntavano al vecchio nome, insieme
        agli archi `superseded_by` scritti per stem o path.

        Tutto o niente: le modifiche si calcolano prima, leggendo ogni file dal disco (non
        dall'indice, che un altro processo puo' aver reso vecchio), e si applicano in una
        transazione con giornale. Se un passo fallisce, o il processo muore a meta', ogni file
        torna com'era.
        """
        with self._lock:
            self._begin_write()
            old_rel, n = self._resolve(src)
            old_stem = n["stem"]
            rel_dst, target = self._target(dst)
            if not rel_dst.endswith(".md"):
                rel_dst += ".md"
                target = self.root / rel_dst
            new_stem = Path(rel_dst).stem
            old_path = n["path"]
            self._check_version(old_path, old_rel, if_version)
            if target.exists():
                raise ValueError(f"{rel_dst!r} already exists")
            if rel_dst.lower() in self._by_rel:
                raise ValueError(f"PERMISSION_DENIED: {rel_dst!r} is already indexed")
            if new_stem != old_stem and new_stem in self._all_stems:
                raise ValueError(
                    f"VALIDATION_ERROR: another note is already named {new_stem!r} "
                    f"({self._all_stems[new_stem].relative_to(self.root).as_posix()}): "
                    f"links to it would become ambiguous")

            txn = Transaction(self.root)
            updated = 0
            touched: list[str] = []
            for p in sorted(self.root.rglob("*.md")):
                rel_parts = p.relative_to(self.root).parts
                if STATE_DIR_NAME in rel_parts[:-1]:
                    continue
                rel_p = "/".join(rel_parts)
                try:
                    text = p.read_text(encoding="utf-8")
                except OSError:
                    continue
                fm_raw, body = parse_frontmatter(text)
                prefix = text[: len(text) - len(body)]
                changes = 0
                fm_changed = False
                if rel_p in self._notes or p == old_path:
                    body, k = _rewrite_wikilinks(body, old_stem, new_stem)
                    changes += k
                    k_fm = self._rewrite_links_key(fm_raw, old_stem, new_stem) if fm_raw else 0
                    if k_fm:
                        changes += k_fm
                        fm_changed = True
                sb = (fm_raw or {}).get("superseded_by")
                if isinstance(sb, str) and sb.strip() and not ULID_RE.match(sb.strip()) \
                        and self._key_of(sb) == old_rel:
                    fm_raw["superseded_by"] = rel_dst if ("/" in sb or sb.endswith(".md")) else new_stem
                    changes += 1
                    fm_changed = True
                if fm_changed:
                    prefix = serialize_frontmatter(fm_raw)
                new_text = prefix + body
                if p == old_path:
                    txn.write(target, new_text)
                    txn.delete(old_path)
                    updated += changes
                elif changes:
                    txn.write(p, new_text)
                    touched.append(rel_p)
                    updated += changes

            if dry_run:
                # what the call would do, nothing written (MCP-TOOL-SURFACE: confirmation step)
                return {"from": old_rel, "to": rel_dst, "dry_run": True, "would_update_refs": updated,
                        "files_changed": touched, "version": file_version(old_path)}
            if old_path not in txn.changes:     # rglob non l'ha vista (non dovrebbe succedere)
                txn.write(target, old_path.read_bytes())
                txn.delete(old_path)
            txn.commit(_fail_after=_fail_after)

            self._notes.pop(old_rel, None)
            self._unindex_rel(old_rel)
            if self._all_stems.get(old_stem) == old_path:
                self._all_stems.pop(old_stem, None)
            self._reload(rel_dst)
            for rel_p in touched:
                self._reload(rel_p)
            return {"from": old_rel, "to": rel_dst, "updated_refs": updated,
                    "version": file_version(target)}

    def _key_of(self, target: str) -> str:
        """Risolve un riferimento a nota nella chiave d'indice (il rel): `id` ULID,
        stem, path o path senza .md.

        Gli archi R7 in circolazione usano entrambe le forme (`write_note` scrive il path
        relativo, i fixture della spec usano lo stem), quindi la risoluzione le accetta
        tutte. Se il riferimento non e' risolvibile torna la stringa grezza: l'arco resta
        nel grafo ma non entra nella catena, invece di puntare a una nota a caso.
        """
        t = target.strip()
        if ULID_RE.match(t):
            candidati = [rel for rel, x in self._notes.items()
                         if str((x["fm"] or {}).get("id", "")) == t]
            # una versione nuova e' una nota nuova e porta un id nuovo, ma se due note
            # condividono l'id (R7 copia il frontmatter verbatim) l'arco deve puntare
            # alla versione viva, non alla copia ritirata
            for rel in candidati:
                if not is_superseded(self._notes[rel].get("stem", ""), self._notes[rel]["fm"]):
                    return rel
            return candidati[0] if candidati else t
        try:
            rel = self._resolve_ref(t)
        except ValueError:
            return t          # stem ambiguo: non si sceglie a caso
        return rel if rel is not None else t

    def history(self, path: str) -> dict:
        """Catena delle versioni di una nota, percorrendo gli archi R7.

        Segue `superseded_by` in avanti e all'indietro (chi punta a questa nota), risolvendo
        ogni arco per stem o per `id`. Restituisce SOLO i metadati: id, updated, status,
        titolo. I corpi si leggono a parte, con `read_note`, se servono. E' il grafo di
        supersessione reso leggibile a costo di poche centinaia di byte.
        """
        start_rel, n = self._resolve(path)
        preds: dict[str, list[str]] = defaultdict(list)
        for s, x in self._notes.items():
            t = str((x["fm"] or {}).get("superseded_by", "")).strip()
            if t:
                preds[self._key_of(t)].append(s)

        seen = {start_rel}
        stack = [start_rel]
        while stack and len(seen) < 50:
            cur = stack.pop()
            nxt = list(preds.get(cur, []))
            t = str((self._notes[cur]["fm"] or {}).get("superseded_by", "")).strip()
            if t:
                k = self._key_of(t)
                if k in self._notes:
                    nxt.append(k)
            for x in nxt:
                if x not in seen:
                    seen.add(x)
                    stack.append(x)

        chain = []
        for s in seen:
            fm = self._notes[s]["fm"] or {}
            status = str(fm.get("status", "")).strip().lower()
            chain.append({"stem": self._notes[s]["stem"], "rel": self._notes[s]["rel"],
                          "id": str(fm.get("id", "")),
                          "title": str(fm.get("title", self._notes[s]["stem"])),
                          "updated": str(fm.get("updated", "")),
                          "status": status,
                          "superseded_by": str(fm.get("superseded_by", "")),
                          "current": status != "superseded"})
        chain.sort(key=lambda c: (c["updated"], c["stem"]))
        return {"path": self._notes[start_rel]["rel"], "chain_length": len(chain), "chain": chain}

    def write_note(self, path: str, frontmatter: dict, body: str,
                   supersede: bool = True, if_version: str | None = None,
                   allow_unresolved_links: bool = False,
                   _fail_after: int | None = None) -> dict:
        """Validate and write a note.

        Con `supersede=True` (default) la versione precedente viene conservata secondo R7;
        con `supersede=False` il file viene sovrascritto in place, senza copie: serve per le
        correzioni che non meritano una versione (refusi, formattazione).

        Prima di toccare il disco la nota si valida da sola (§10) e contro il vault: `id`
        unico (E020), `links`, wikilink e frammenti che esistono (E006, E008, E009, E011).
        `allow_unresolved_links=True` lascia passare i link a note non ancora scritte (una
        bozza a piu' passi); l'`id` duplicato si rifiuta sempre. `if_version` e' il `version`
        letto con read_note: se il file e' cambiato nel frattempo, CONFLICT e niente scritto.
        La nuova versione e la copia R7 si scrivono insieme o per niente.
        """
        with self._lock:
            self._begin_write()
            rel, target = self._target(path)
            frontmatter = dict(frontmatter)
            if not any(k in frontmatter for k in ("id",)) or not str(frontmatter.get("id") or "").strip():
                # 2.0: every note carries an id. A new note gets one; a new version keeps the id of the
                # note it replaces, so that links by id keep pointing at the current version.
                prev = self._notes.get(rel)
                prev_id = str(((prev or {}).get("fm") or {}).get("id") or "").strip()
                if not prev_id and target.exists():
                    disk_fm, _ = parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
                    prev_id = str(normalise(disk_fm or {}).get("id") or "").strip()
                frontmatter = {**{k: v for k, v in frontmatter.items() if k == "title"},
                               "id": prev_id if ULID_RE.match(prev_id) else new_ulid(),
                               **{k: v for k, v in frontmatter.items() if k not in ("title", "id")}}
            violations = _validate_note(frontmatter)
            violations += self._graph_violations(rel, frontmatter, body,
                                                 check_links=not allow_unresolved_links)
            if violations:
                raise ValueError("VALIDATION_ERROR: validation failed, nothing written:\n"
                                 + "\n".join(f"  - {v}" for v in violations))

            self._check_version(target, rel, if_version)
            existed = target.exists()
            txn = Transaction(self.root)
            superseded_path: str | None = None
            if existed and supersede:
                # R7: rename old with _superseded suffix
                old_stem = target.stem
                candidate = target.with_name(f"{old_stem}_superseded.md")
                counter = 1
                while candidate.exists():
                    candidate = target.with_name(f"{old_stem}_superseded_{counter}.md")
                    counter += 1
                old_text = target.read_text(encoding="utf-8")
                old_fm, old_body = parse_frontmatter(old_text)
                old_fm = old_fm or {}
                old_fm["status"] = "superseded"
                # Forma canonica dell'arco: l'id ULID del successore, che sopravvive ai rename
                # per costruzione. Fallback allo stem se il successore non porta id.
                new_id = str(normalise(dict(frontmatter)).get("id", "")).strip()
                old_fm["superseded_by"] = new_id if ULID_RE.match(new_id) else target.stem
                txn.write(candidate, serialize_frontmatter(old_fm) + old_body)
                superseded_path = "/".join(candidate.relative_to(self.root).parts)
            new_text = serialize_frontmatter(frontmatter) + body
            txn.write(target, new_text)
            txn.commit(_fail_after=_fail_after)

            # il server ha appena creato questi file: l'indice deve saperlo, altrimenti
            # `history` non vede la versione precedente finche' non si chiama reindex
            if superseded_path:
                self._reload(superseded_path)
            self._reload(rel)
            return {"path": rel, "created": not existed, "superseded": superseded_path,
                    "overwritten": existed and superseded_path is None,
                    "version": version_of(new_text.encode("utf-8"))}
