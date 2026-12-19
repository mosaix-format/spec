"""A note file as the server reads and writes it: the format's constants and aliases, the
frontmatter parser and serialiser, ULIDs, dossier helpers and the per-note rules of §10.
Split from `vault.py` with no behaviour change."""
from __future__ import annotations

import os
import re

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
