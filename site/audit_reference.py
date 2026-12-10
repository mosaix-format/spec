#!/usr/bin/env python3
"""
audit_reference.py — reference conformance checker for Mosaix Format v2.0 (§10), with a 1.x mode.

Standard library only. Read-only.

Exit codes:
    0 — fully clean: zero errors AND zero warnings
    1 — broken: at least one error E
    2 — acceptable with warnings: zero errors, at least one warning W

CI can distinguish "clean" (0) from "acceptable but noisy" (2) from "broken" (1).
INFO messages are shown with --verbose and do not affect the exit code.

Usage:
    python audit_reference.py <vault_dir> [--json] [--check-rev] [--verbose] [--exclude=path1,path2] [--target=1.3|2.0]
                              [--profile=lite]

Target version (§11, GOVERNANCE §5): the checker validates against the version the vault declares
in its meta note (`mosaix: "1.3"`). A vault declaring 1.x is checked with the 1.x rules and keeps
its 1.x verdict and exit code; findings that would be errors or warnings under 2.0 are listed as
info I004 and counted in `would_fail_2_0`. A vault declaring 2.x, or nothing, is checked as 2.0.
--target= overrides the declaration.

--check-rev   also compare `rev` with sha256(body)[:12] (warning only; implementations
              may normalise the body differently, so a mismatch is a hint, not a verdict).
--profile=lite  an entry level for a vault on its way to conformance (#33, tooling, not a spec
              level): errors only for a note without frontmatter, a missing, invalid or duplicate
              `id`, and unresolved links (E001, E006, E008, E009, E011, E018–E020); `title` comes
              from the file name when absent. Every other error is reported as a warning with its
              code; the result says `profile: lite` and counts them in `demoted`. Full conformance
              stays the target.
--exclude=    comma-separated relative path prefixes to skip (e.g. content exports that are
              payload for a platform, not notes). Excluded files still resolve links.

Conformance messages are loaded from spec.yaml (same directory as this script) when
available; if spec.yaml is missing the checker falls back to built-in messages.

Canonical vocabulary is English (§3.1). Italian names used by pre-1.1 vaults are accepted
as default aliases (KEY_ALIASES, ITEM_ALIASES, VALUE_ALIASES) and reported by their
canonical name.

`id` (10th CORE key): required and unique from v2.0 (E018, E019, E020). In 1.x mode a missing or
invalid ULID is a warning (W003, W004), as in 1.x.
`links` entries that are valid ULIDs are resolved id-first (against other notes' `id` fields);
plain strings fall back to filename resolution as before.

© 2026 Andrea Fiorino — CC BY-SA 4.0 (same licence as the specification).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

CORE_KEYS = ("title", "updated", "tags", "summary", "keywords", "rev")
ENTITY_TYPES = {"person", "company", "product", "project", "tool", "place", "document", "event"}

# ULID: 26 chars, Crockford Base32, first char 0–7 (48-bit timestamp, no overflow).
# Required on every note (§3.1, 10th CORE key); missing/invalid = warning until v2.0.
ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOTE_ORIGINS = {"human", "distilled", "observed"}
NOTE_ORIGIN_ALIASES = {"umano": "human", "persona": "human", "distillato": "distilled", "osservato": "observed"}

# Default aliases (§3.1, §3.2, §3.4, §6, §6.1). A vault may declare more in its meta note.
KEY_ALIASES = {
    "titolo": "title", "aggiornato": "updated", "riassunto": "summary", "parole_chiave": "keywords",
    "mcp_entita": "entities", "mcp_relazioni": "relations", "mcp_collegamenti": "links", "mcp_rev": "rev",
    "mcp_frammenti": "fragments", "mcp_pool": "pool", "mcp_layout": "layout",
    "tipo": "type", "stato": "status",
    # optional CORE keys (§3.1, 1.2): listed as default aliases in the spec since 1.2, added here in 1.3.1
    "domanda": "question", "origine": "origin", "data_fatto": "as_of",
    # §6.1 dossiers, top level
    "membri": "members", "aggiunte": "added", "esclusioni": "excluded", "link_esterni": "external_links",
}
# §6.1 dossiers: keys inside the `dossier` map, its `criterion` and its `filters`; values of `origin`
DOSSIER_ALIASES = {"tipo": "kind", "criterio": "criterion", "descrizione": "description", "filtri": "filters",
                   "origine": "basis", "origin": "basis", "base": "basis", "cartelle": "folders", "tipi": "types", "entita": "entities",
                   "documenti": "documents"}
DOSSIER_BASES = {"document", "model", "owner"}
DOSSIER_DEPRECATED = {"origin", "origine"}   # 2.0: renamed `basis` (W012)
DOSSIER_BASIS_ALIASES = {"documento": "document", "catalogo": "document", "modello": "model",
                          "proprietario": "owner", "titolare": "owner"}
ITEM_ALIASES = {"nome": "name", "tipo": "type", "da": "from", "a": "to"}
VALUE_ALIASES = {
    # entity types
    "persona": "person", "azienda": "company", "prodotto": "product", "progetto": "project",
    "strumento": "tool", "luogo": "place", "documento": "document", "evento": "event",
    # note types
    "sintesi": "synthesis",
    # status
    "ok": "sourced", "confermare": "to-confirm", "superato": "superseded",
}

EXCLUDED_DIRS = {"_inbox", "_private", ".obsidian", ".git", "node_modules", ".trash", "__pycache__", ".vault-ingest"}
META_NAMES = {"conventions", "metodo e convenzioni", "claude", "readme", "taxonomy", "tag index", "tassonomia", "indice tag"}
META_DIRS = {"_meta", "99-meta", "meta"}
LEDGER_NAMES = {"open questions", "assunzioni da confermare", "domande aperte"}
MOC_NAMES = {"home", "00-index", "index", "00-indice", "indice"}
RELIABILITY_MARKERS = ("✅", "⚠️", "🟢", "🟡", "❌", "status:", "sourced", "to-confirm", "da fonte", "da confermare", "affidabilita", "affidabilità")

WIKILINK = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
EMBED = re.compile(r"!\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
BODY_TAG = re.compile(r"(?<![\w/&])#((?![0-9A-Fa-f]{3,8}\b)[A-Za-z][A-Za-z0-9_/\-]*)")


# ---------- conformance messages ----------
# Hardcoded fallback messages (used when spec.yaml is missing or unreadable).
# Templates use {placeholder} syntax compatible with str.format().

_FALLBACK_E: dict[str, str] = {
    "E001": "{rel}: no frontmatter",
    "E002": "{rel}: missing `{key}`",
    "E003": "{rel}: summary length {len} (120–240)",
    "E004": "{rel}: keywords count {count} (6–8)",
    "E005": "{rel}: entity type `{type}` not allowed",
    "E006": "{rel}: broken link [[{target}]]",
    "E007": "{rel}: orphan (no incoming link)",
    "E008": "{rel}: links id `{ulid}` does not resolve to any note",
    "E009": "{rel}: links target `{target}` does not exist",
    "E010": "{rel}: document with {count} fragments (≥2)",
    "E011": "{rel}: fragment `{fragment}` does not exist",
    "E012": "vault: no MOC note (type: moc, or Home/00-Index)",
    "E013": "vault: no meta note (§5.4)",
    "E014": "vault: no open-questions ledger (§5.3)",
    "E015": "vault: entities coverage {n}/{total} = {pct} (<80%)",
    "E016": "{rel}: dossier without `{key}` (§6.1)",
    "E017": "{rel}: dossier lists excluded note `{note}` in fragments or links (§6.1)",
    "E018": "{rel}: missing `id` (required in 2.0; generate a ULID)",
    "E019": "{rel}: invalid `id` `{value}` (not a ULID)",
    "E020": "{rel}: duplicate `id` {value}, also on {other}",
    "E021": "{rel}: question does not end with `?`",
    "E022": "{rel}: origin `{value}` not one of human, distilled, observed",
    "E023": "{rel}: as_of `{value}` is not a date YYYY-MM-DD",
    "E024": "{rel}: relation type `{type}` not in the declared vocabulary",
}

_FALLBACK_W: dict[str, str] = {
    "W002": "{rel}: relation type `{type}` not in relation_types",
    "W003": "{rel}: missing `id` (required from v2.0; generate a ULID)",
    "W004": "{rel}: `id` is not a valid ULID: `{value}`",
    "W006": "meta note declares no tags: taxonomy check skipped",
    "W008": "{rel}: rev may be stale (hint only)",
    "W009": "{rel}: entity type `{type}` not in base set nor declared in meta note",
    "W010": "{rel}: dossier fragments differ from members + added - excluded (stale dossier)",
    "W011": "{rel}: dossier basis `{value}` not one of document, model, owner",
    "W012": "{rel}: dossier key `origin` is deprecated, write `basis`",
    "W014": "{rel}: updated `{value}` is not a date YYYY-MM-DD",
}

_FALLBACK_I: dict[str, str] = {
    "I001": "{rel}: {count} entities (>12); is this one question? (R1)",
    "I002": "{rel}: no reliability marker",
    "I003": "{rel}: tag #{tag} not declared in meta note",
    "I004": "{rel}: {new} under 2.0 — {detail}",
}


def _parse_conformance(path: Path) -> tuple[dict[str, dict], dict[str, dict], dict[str, dict]]:
    """
    Parse conformance.errors, conformance.warnings and conformance.info from spec.yaml.

    Stdlib-only parser: handles the flat-list structure (list of dicts with scalar
    fields) without any external YAML library. Returns (errors_dict, warnings_dict, info_dict)
    each keyed by id (e.g. "E001", "W002", "I001"). Only extracts id, slug, message, severity, rule;
    skips multi-line block scalars (description:, etc.) and all other fields.
    """
    errors_out: dict[str, dict] = {}
    warnings_out: dict[str, dict] = {}
    info_out: dict[str, dict] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}, {}, {}

    in_conformance = False
    current_section: str | None = None  # "errors" or "warnings"
    current_item: dict | None = None
    in_block_scalar = False
    block_scalar_indent = 0
    _WANTED = frozenset(("id", "slug", "message", "severity", "rule"))

    for raw_line in text.splitlines():
        indent = len(raw_line) - len(raw_line.lstrip())
        stripped = raw_line.strip()

        if not stripped or stripped.startswith("#"):
            continue

        if not in_conformance:
            if stripped == "conformance:":
                in_conformance = True
            continue

        # A top-level (indent=0) key means we've left the conformance section.
        if indent == 0:
            break

        if in_block_scalar:
            # Block scalar content is indented deeper than its key.
            # When we find a line at the same or lower indent, the scalar ended.
            if indent <= block_scalar_indent:
                in_block_scalar = False
                # Fall through to process this line as a regular field.
            else:
                continue

        # Sub-section headers: "  errors:" or "  warnings:" or "  info:" at indent 2
        if indent == 2 and stripped in ("errors:", "warnings:", "info:"):
            current_section = stripped[:-1]  # "errors" → "errors", "warnings" → "warnings", "info" → "info"
            current_item = None
            continue

        if current_section is None:
            continue

        # New list item: "    - id: Exxx" at indent 4
        if indent == 4 and stripped.startswith("- id:"):
            item_id = stripped[5:].strip()
            current_item = {"id": item_id}
            if current_section == "errors":
                target = errors_out
            elif current_section == "warnings":
                target = warnings_out
            else:
                target = info_out
            target[item_id] = current_item
            continue

        if current_item is None:
            continue

        # Item fields at indent 6: "      key: value"
        if indent == 6 and ":" in stripped:
            k, _, v = stripped.partition(":")
            k = k.strip()
            v = v.strip()
            if v in (">", "|"):
                # Block scalar — skip content lines until indent returns to 6 or less.
                in_block_scalar = True
                block_scalar_indent = indent
                continue
            if not v:
                continue
            # Strip surrounding double or single quotes from YAML quoted scalars.
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if k in _WANTED:
                current_item[k] = v

    return errors_out, warnings_out, info_out


def _load_messages() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """
    Load message templates from spec.yaml if available.
    Returns (errors_dict, warnings_dict, info_dict) keyed by id, values are format strings.
    Falls back to _FALLBACK_E / _FALLBACK_W / _FALLBACK_I with a stderr notice when spec.yaml
    is missing, so the checker works standalone without spec.yaml.
    """
    spec_path = Path(__file__).parent / "spec.yaml"
    if spec_path.exists():
        try:
            raw_e, raw_w, raw_i = _parse_conformance(spec_path)
            if raw_e and raw_w:
                return (
                    {eid: d["message"] for eid, d in raw_e.items() if "message" in d},
                    {wid: d["message"] for wid, d in raw_w.items() if "message" in d},
                    {iid: d["message"] for iid, d in raw_i.items() if "message" in d},
                )
        except Exception:
            pass
    if __name__ == "__main__":
        print("audit_reference: spec.yaml not found or unreadable; using built-in messages", file=sys.stderr)
    return dict(_FALLBACK_E), dict(_FALLBACK_W), dict(_FALLBACK_I)


_SPEC_E, _SPEC_W, _SPEC_I = _load_messages()


class Finding(str):
    """A report line that also knows its code (`.code`) and the note it is about (`.rel`, None for the vault).
    It is a str, so the text report and the JSON lists are unchanged; `findings` in the result carries the codes."""
    code: str = ""
    rel: str | None = None


def _fmt(table: dict, fallback: dict, code: str, kw: dict) -> Finding:
    tpl = table.get(code) or fallback.get(code, code)
    try:
        text = tpl.format(**kw)
    except (KeyError, IndexError):
        text = tpl
    f = Finding(text)
    f.code = code
    f.rel = str(kw["rel"]) if "rel" in kw else None
    return f


def _e(code: str, **kw: object) -> Finding:
    """Format an error message template by code, falling back to the hardcoded string."""
    return _fmt(_SPEC_E, _FALLBACK_E, code, kw)


def _w(code: str, **kw: object) -> Finding:
    """Format a warning message template by code, falling back to the hardcoded string."""
    return _fmt(_SPEC_W, _FALLBACK_W, code, kw)


def _i(code: str, **kw: object) -> Finding:
    """Format an info message template by code, falling back to the hardcoded string."""
    return _fmt(_SPEC_I, _FALLBACK_I, code, kw)


# ---------- minimal YAML subset (enough for the CORE keys) ----------

def _split_flow(inner: str) -> list[str]:
    """Split the inside of a flow list or map on the commas at depth 0, outside quotes."""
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
    s = s.strip()
    if not s:
        return ""
    if (s[0] == s[-1]) and s[0] in "\"'" and len(s) > 1:
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_scalar(x) for x in _split_flow(inner)]
    if s.startswith("{") and s.endswith("}"):
        d = {}
        for part in _split_flow(s[1:-1]):
            if ":" in part:
                k, v = part.split(":", 1)
                d[k.strip().strip("\"'")] = _scalar(v)
        return d
    return s


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _block_map(lines: list[str], i: int, indent: int) -> tuple[dict, int]:
    """A nested block mapping (§6.1 `dossier:` written in block style): the lines indented by `indent` or
    more, from line `i`. Returns the map and the index of the first line after it."""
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
                items = []
                j = nxt
                while j < len(lines) and lines[j].lstrip().startswith("- ") and _indent(lines[j]) > _indent(line):
                    items.append(_scalar(lines[j].lstrip()[2:]))
                    j += 1
                d[k] = items
                i = j
            else:
                d[k], i = _block_map(lines, nxt, _indent(lines[nxt]))
            continue
        d[k] = _scalar(v)
        i += 1
    return d, i


def parse_frontmatter(text: str):
    """Returns (frontmatter dict or None, body str)."""
    if not text.startswith("---"):
        return None, text
    end = text.find("\n---", 3)
    if end < 0:
        return None, text
    block = text[3:end].strip("\n")
    body = text[end + 4:]
    fm: dict = {}
    key = None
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
            if val == "" or val in ("|", ">"):
                fm[key] = [] if val == "" else ""
            else:
                fm[key] = _scalar(val)
        elif key is not None and line.lstrip().startswith("- "):
            item = line.lstrip()[2:].strip()
            if not isinstance(fm.get(key), list):
                fm[key] = []
            if item.startswith("{"):
                fm[key].append(_scalar(item))
            elif ":" in item and not item.startswith(("\"", "'", "[")):
                # block mapping item: "- name: X" followed by indented "  type: Y"
                d = {}
                k, _, v = item.partition(":")
                d[k.strip()] = _scalar(v)
                j = i + 1
                while j < len(lines) and lines[j].startswith((" ", "\t")) and not lines[j].lstrip().startswith("- ") and ":" in lines[j]:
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


# ---------- normalisation (aliases → canonical) ----------

def _canon_items(items):
    out = []
    for it in items or []:
        if isinstance(it, dict):
            d = {ITEM_ALIASES.get(k, k): v for k, v in it.items()}
            if "type" in d:
                t = str(d["type"]).lower()
                d["type"] = VALUE_ALIASES.get(t, t)
            out.append(d)
        else:
            out.append(it)
    return out


def normalise(fm: dict, extra_key_aliases: dict | None = None) -> dict:
    """Map aliased keys and values to the canonical vocabulary. Canonical wins if both present."""
    aliases = dict(KEY_ALIASES)
    if extra_key_aliases:
        aliases.update(extra_key_aliases)
    out = {}
    for k, v in fm.items():
        canon = aliases.get(k, k)
        if canon in out and canon != k:
            continue
        out[canon] = v
    for k in ("entities", "relations"):
        if isinstance(out.get(k), list):
            out[k] = _canon_items(out[k])
    for k in ("type", "status"):
        if k in out and isinstance(out[k], str):
            v = out[k].lower()
            out[k] = VALUE_ALIASES.get(v, v)
    if isinstance(out.get("dossier"), dict):
        out["dossier"] = _canon_dossier(out["dossier"])
    return out


def _canon_dossier(d: dict) -> dict:
    """The `dossier` map (§6.1) with its aliased keys and values made canonical, at every level."""
    out = {}
    deprecated = False
    for k, v in d.items():
        canon = DOSSIER_ALIASES.get(k, k)
        if k in DOSSIER_DEPRECATED:
            deprecated = True
        if canon in out and canon != k:
            continue
        out[canon] = _canon_dossier(v) if isinstance(v, dict) else v
    if isinstance(out.get("basis"), str):
        o = out["basis"].lower()
        out["basis"] = DOSSIER_BASIS_ALIASES.get(o, o)
    if deprecated and "basis" in out:
        out["_deprecated_origin"] = True
    return out


# ---------- audit ----------

def target_of(declared) -> str:
    """'1' for a vault declaring any 1.x version, '2' otherwise (2.x or nothing declared)."""
    v = str(declared or "").strip().strip("\"'")
    return "1" if v.startswith("1") else "2"


# --profile=lite (#33): the errors that stay errors; every other error becomes a warning.
PROFILES = ("full", "lite")
LITE_ERRORS = frozenset({"E001", "E006", "E008", "E009", "E011", "E018", "E019", "E020"})


def _lite_keeps(f) -> bool:
    return getattr(f, "code", "") in LITE_ERRORS


def apply_profile(r: dict, profile: str = "full") -> dict:
    """The audit result under a checker profile. `full` changes nothing; `lite` moves the errors
    it does not keep to the warnings, with their codes, and lists them in `demoted`."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}: use one of {', '.join(PROFILES)}")
    if profile == "full":
        return r
    kept = [e for e in r["errors"] if _lite_keeps(e)]
    demoted = [e for e in r["errors"] if not _lite_keeps(e)]
    out = dict(r)
    out.update({"profile": profile, "errors": kept, "warnings": demoted + r["warnings"],
                "demoted": len(demoted), "conformant": not kept})
    out["findings"] = _findings(out["errors"], out["warnings"], out["info"])
    return out


def _findings(errors: list, warnings: list, info: list) -> list[dict]:
    return [{"code": getattr(m, "code", "") or None, "severity": sev, "path": getattr(m, "rel", None), "message": str(m)}
            for sev, lst in (("error", errors), ("warning", warnings), ("info", info)) for m in lst]


def audit(vault: Path, check_rev: bool = False, exclude: tuple[str, ...] = (), target: str | None = None,
          profile: str = "full"):
    return apply_profile(_audit(vault, check_rev=check_rev, exclude=exclude, target=target), profile)


def _audit(vault: Path, check_rev: bool = False, exclude: tuple[str, ...] = (), target: str | None = None):
    errors: list[str] = []
    warnings: list[str] = []
    info: list[str] = []
    would_fail = 0  # 1.x mode: findings that are errors under 2.0
    notes: dict[str, dict] = {}       # basename -> info
    all_md: dict[str, Path] = {}      # basename -> path (includes excluded dirs, for link resolution)

    files = []
    for p in vault.rglob("*.md"):
        rel_parts = p.relative_to(vault).parts
        rel = "/".join(rel_parts)
        all_md.setdefault(p.stem, p)
        if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
            continue
        if any(rel.startswith(x) for x in exclude):
            continue
        files.append((p, rel_parts, rel))

    # first pass: find the meta note and read its declarations (§5.4)
    meta_decl: dict = {}
    for p, rel_parts, rel in files:
        is_meta = p.stem.lower() in META_NAMES or any(part.lower() in META_DIRS for part in rel_parts[:-1])
        if not is_meta:
            continue
        fm, _ = parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        if fm and "mosaix" in fm:
            meta_decl = fm
            break
    declared = str(meta_decl.get("mosaix", "")).strip() or None
    mode = target_of(target if target else declared)
    v2 = mode == "2"

    def new_in_2(code: str, rel: str, detail: str, is_error: bool = True) -> None:
        """A check that 2.0 added: reported as-is in 2.0 mode, as info I004 in 1.x mode."""
        nonlocal would_fail
        msg = _e(code, rel=rel, **kw_of[code]) if code.startswith("E") else _w(code, rel=rel, **kw_of[code])
        if v2:
            (errors if code.startswith("E") else warnings).append(msg)
        else:
            info.append(_i("I004", rel=rel, new=code, detail=msg.split(": ", 1)[-1]))
            if is_error:
                would_fail += 1

    kw_of: dict[str, dict] = {}
    extra_aliases = meta_decl.get("aliases") if isinstance(meta_decl.get("aliases"), dict) else {}
    entity_types = set(ENTITY_TYPES) | {str(t).lower() for t in (meta_decl.get("entity_types") or [])}
    # entity_registry: dict[canonical_name → {aliases: [...], ...}] — §5.4
    entity_registry = meta_decl.get("entity_registry")
    if isinstance(entity_registry, dict):
        for canonical, cfg in entity_registry.items():
            entity_types.add(str(canonical).lower())
            if isinstance(cfg, dict):
                for alias in (cfg.get("aliases") or []):
                    entity_types.add(str(alias).lower())
    payload = tuple(str(x) for x in (meta_decl.get("payload") or []))
    relation_types = {str(t).lower() for t in (meta_decl.get("relation_types") or [])}
    # relation_vocabulary: dict[name → {...}] — §5.4; takes priority over relation_types
    relation_vocabulary = meta_decl.get("relation_vocabulary")
    if isinstance(relation_vocabulary, dict):
        relation_types = {str(k).lower() for k in relation_vocabulary}

    for p, rel_parts, rel in files:
        if any(rel.startswith(x) for x in payload):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        fm, body = parse_frontmatter(text)
        if fm is not None:
            fm = normalise(fm, extra_aliases)
        is_meta = p.stem.lower() in META_NAMES or any(part.lower() in META_DIRS for part in rel_parts[:-1])
        notes[p.stem] = {"path": p, "fm": fm, "body": body, "rel": rel, "is_meta": is_meta}

    # id → stem index for id-first link resolution (§3.1 reference resolution rule)
    # An id names a note across its versions: a superseded copy (R7) keeps the id of the note
    # that replaced it, so uniqueness (E020) counts only notes that are not superseded, and an
    # id reference resolves to the current version.
    id_to_stem: dict[str, str] = {}
    duplicate_of: dict[str, str] = {}   # stem -> stem of the current note already carrying the id
    def _superseded(n) -> bool:
        return str((n["fm"] or {}).get("status", "")).lower() == "superseded"
    for name, n in sorted(notes.items(), key=lambda kv: _superseded(kv[1])):
        if n["fm"] and isinstance(n["fm"].get("id"), str) and n["fm"]["id"]:
            nid = n["fm"]["id"]
            if nid not in id_to_stem:
                id_to_stem[nid] = name
            elif not _superseded(n):
                duplicate_of[name] = id_to_stem[nid]

    incoming: dict[str, int] = defaultdict(int)
    declared_tags: set[str] = {str(t) for t in (meta_decl.get("tags") or [])}
    declared_keys: set[str] = set(meta_decl.get("domain_keys") or {}) if isinstance(meta_decl.get("domain_keys"), dict) else set()
    has_moc = has_meta = has_ledger = False
    entity_count = 0
    reliability_missing: list[str] = []

    for name, n in notes.items():
        fm, body, rel = n["fm"], n["body"], n["rel"]
        low = name.lower()
        if n["is_meta"]:
            has_meta = True
            declared_tags |= set(BODY_TAG.findall(body))
            declared_tags |= set(re.findall(r"`#([A-Za-z0-9_/\-]+)`", body))
            declared_keys |= set(re.findall(r"`([a-z_]+)`", body))
        if low in LEDGER_NAMES:
            has_ledger = True

        # links
        for target in set(WIKILINK.findall(body)) | set(EMBED.findall(body)):
            t = target.strip().split("/")[-1]
            if t in all_md:
                incoming[t] += 1
            elif "." not in t:  # non-.md assets are not checked
                errors.append(_e("E006", rel=rel, target=target))

        if fm is None:
            errors.append(_e("E001", rel=rel))
            continue

        ntype = str(fm.get("type", "")).lower()
        if ntype == "moc" or "moc" in low or low in MOC_NAMES:
            has_moc = True

        for k in CORE_KEYS:
            if k not in fm or fm[k] in ("", [], None):
                if k == "title":
                    continue  # derivable from filename
                errors.append(_e("E002", rel=rel, key=k))

        s = str(fm.get("summary", ""))
        if s and not (120 <= len(s) <= 240):
            errors.append(_e("E003", rel=rel, len=len(s)))
        kw = fm.get("keywords", [])
        if isinstance(kw, list) and kw and not (6 <= len(kw) <= 8):
            errors.append(_e("E004", rel=rel, count=len(kw)))

        ents = fm.get("entities", [])
        if isinstance(ents, list) and ents:
            entity_count += 1
            if len(ents) > 12 and ntype != "moc" and not n["is_meta"]:
                info.append(_i("I001", rel=rel, count=len(ents)))
            for e in ents:
                if isinstance(e, dict):
                    etype = e.get("type", "")
                    if not etype or not isinstance(etype, str):
                        # Empty or non-string type is an error
                        errors.append(_e("E005", rel=rel, type=etype))
                    elif str(etype).lower() not in entity_types:
                        # Type not in base set nor declared in meta note is a warning
                        warnings.append(_w("W009", rel=rel, type=etype))

        if relation_types:
            for r in fm.get("relations", []) or []:
                if isinstance(r, dict) and str(r.get("type", "")).lower() not in relation_types:
                    if v2:
                        errors.append(_e("E024", rel=rel, type=r.get("type")))
                    else:
                        warnings.append(_w("W002", rel=rel, type=r.get("type")))
                        would_fail += 1

        # id: required, valid and unique in 2.0 (§3.1); warnings in 1.x mode
        note_id = fm.get("id")
        if not note_id:
            if v2:
                errors.append(_e("E018", rel=rel))
            else:
                warnings.append(_w("W003", rel=rel))
                would_fail += 1
        elif not ULID_RE.match(str(note_id)):
            if v2:
                errors.append(_e("E019", rel=rel, value=note_id))
            else:
                warnings.append(_w("W004", rel=rel, value=note_id))
                would_fail += 1
        if name in duplicate_of:
            kw_of["E020"] = {"value": note_id, "other": notes[duplicate_of[name]]["rel"]}
            new_in_2("E020", rel, "")

        # optional CORE keys, validated when present (§3.1, 2.0)
        q = fm.get("question")
        if isinstance(q, str) and q.strip() and not q.strip().endswith("?"):
            kw_of["E021"] = {}
            new_in_2("E021", rel, "")
        o = fm.get("origin")
        if isinstance(o, str) and o.strip():
            ov = NOTE_ORIGIN_ALIASES.get(o.strip().lower(), o.strip().lower())
            if ov not in NOTE_ORIGINS:
                kw_of["E022"] = {"value": o}
                new_in_2("E022", rel, "")
        a = fm.get("as_of")
        if a not in (None, "", []) and not DATE_RE.match(str(a).strip()):
            kw_of["E023"] = {"value": a}
            new_in_2("E023", rel, "")
        u = fm.get("updated")
        if u not in (None, "", []) and not DATE_RE.match(str(u).strip()):
            kw_of["W014"] = {"value": u}
            new_in_2("W014", rel, "", is_error=False)

        for target in fm.get("links", []) or []:
            t = str(target).strip()
            # id-first resolution: ULID reference → match by id, then filename as fallback
            if ULID_RE.match(t):
                if t in id_to_stem:
                    incoming[id_to_stem[t]] += 1
                else:
                    errors.append(_e("E008", rel=rel, ulid=t))
            elif t in all_md:
                incoming[t] += 1
            else:
                errors.append(_e("E009", rel=rel, target=t))

        if ntype == "document":
            frags = fm.get("fragments", []) or []
            if len(frags) < 2:
                errors.append(_e("E010", rel=rel, count=len(frags)))
            for f in frags:
                if str(f) not in all_md:
                    errors.append(_e("E011", rel=rel, fragment=f))

        if isinstance(fm.get("dossier"), dict):
            dos = fm["dossier"]
            crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
            if not str(dos.get("kind") or "").strip():
                errors.append(_e("E016", rel=rel, key="dossier.kind"))
            if not str(crit.get("description") or "").strip():
                errors.append(_e("E016", rel=rel, key="dossier.criterion.description"))
            basis = str(dos.get("basis") or "").strip()
            if basis and basis not in DOSSIER_BASES:
                warnings.append(_w("W011", rel=rel, value=basis))
            if dos.get("_deprecated_origin"):
                kw_of["W012"] = {}
                new_in_2("W012", rel, "", is_error=False)

            def names(k):
                v = fm.get(k) or []
                return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
            excluded = set(names("excluded"))
            frags, links = names("fragments"), names("links")
            for x in sorted(excluded & (set(frags) | set(links))):
                errors.append(_e("E017", rel=rel, note=x))
            if "members" in fm:
                expected = {x for x in dict.fromkeys(names("members") + names("added"))
                            if x not in excluded and x in all_md}
                if set(frags) != expected:
                    warnings.append(_w("W010", rel=rel))

        if n["is_meta"]:
            declared_tags |= {str(t) for t in (fm.get("tags", []) or [])}
        n["tags"] = set(BODY_TAG.findall(body)) | {str(t) for t in (fm.get("tags", []) or [])}

        if not any(m in text_for_markers(fm, body) for m in RELIABILITY_MARKERS):
            reliability_missing.append(rel)

        if check_rev and fm.get("rev"):
            digest = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]
            if digest != str(fm["rev"]):
                warnings.append(_w("W008", rel=rel))

    # orphans (a MOC / meta / ledger may legitimately have no incoming link, and so may a superseded
    # version: R7 keeps it in place, and the copy a tool makes when it replaces a note has no link by construction)
    for name, n in notes.items():
        low = name.lower()
        superseded = (str((n["fm"] or {}).get("status", "")).lower() == "superseded"
                      or re.search(r"_superseded(_\d+)?$", low) is not None)
        if (incoming.get(name, 0) == 0 and not n["is_meta"] and low not in LEDGER_NAMES and "moc" not in low
                and low not in MOC_NAMES and not superseded):
            errors.append(_e("E007", rel=n["rel"]))

    # taxonomy warnings/info
    if declared_tags:
        for name, n in notes.items():
            for t in n.get("tags", set()):
                if t not in declared_tags and not t.startswith(("type/", "status/", "tipo/", "stato/")):
                    info.append(_i("I003", rel=n["rel"], tag=t))
    else:
        warnings.append(_w("W006"))

    if not has_moc:
        errors.append(_e("E012"))
    if not has_meta:
        errors.append(_e("E013"))
    if not has_ledger:
        errors.append(_e("E014"))
    if notes and entity_count / len(notes) < 0.80:
        errors.append(_e("E015", n=entity_count, total=len(notes), pct=f"{entity_count/len(notes):.0%}"))
    for rel in reliability_missing:
        info.append(_i("I002", rel=rel))

    if not v2 and would_fail:
        f = Finding(f"vault: declares mosaix {declared}; {would_fail} finding(s) would be errors under 2.0")
        f.code = "I004"
        info.append(f)
    findings = _findings(errors, warnings, info)
    return {
        "vault": str(vault),
        "mosaix": declared,
        "target": "2.0" if v2 else "1.x",
        "would_fail_2_0": would_fail if not v2 else None,
        "notes": len(notes),
        "errors": errors,
        "warnings": warnings,
        "info": info,
        "conformant": not errors,
        "findings": findings,
    }


def text_for_markers(fm: dict, body: str) -> str:
    return body + " " + " ".join(f"{k}:{v}" for k, v in fm.items())


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    vault = Path(argv[1]).resolve()
    as_json = "--json" in argv
    check_rev = "--check-rev" in argv
    verbose = "--verbose" in argv
    exclude: tuple[str, ...] = ()
    target = None
    profile = "full"
    for i, a in enumerate(argv):
        if a.startswith("--profile="):
            profile = a[len("--profile="):].strip().lower()
        elif a == "--profile" and i + 1 < len(argv):
            profile = argv[i + 1].strip().lower()
        if a.startswith("--exclude="):
            exclude = tuple(x.strip() for x in a[len("--exclude="):].split(",") if x.strip())
        if a.startswith("--target="):
            target = a[len("--target="):].strip()
    if profile not in PROFILES:
        print(f"unknown profile {profile!r}: use one of {', '.join(PROFILES)}", file=sys.stderr)
        return 2
    r = audit(vault, check_rev=check_rev, exclude=exclude, target=target, profile=profile)
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"Mosaix {r['target']} audit — {r['vault']}" + (f" (declares {r['mosaix']})" if r["mosaix"] else "")
              + (f" — profile {r['profile']}: {r['demoted']} error(s) reported as warnings" if r.get("profile") else ""))
        print(f"notes: {r['notes']}  errors: {len(r['errors'])}  warnings: {len(r['warnings'])}  info: {len(r['info'])}")
        print(("CONFORMANT" if r["conformant"] else "NOT CONFORMANT")
              + (f" ({r['profile']} profile; full conformance is the target)" if r.get("profile") else ""))
        if r.get("would_fail_2_0"):
            print(f"under 2.0: {r['would_fail_2_0']} finding(s) would be errors (see info I004, or run with --target=2.0)")
        shown = r["errors"] + r["warnings"] if verbose else r["errors"]
        if verbose:
            shown += r["info"]
        for line in shown[:200]:
            print("  " + line)
        if len(shown) > 200:
            print(f"  … {len(shown) - 200} more")
    if r["errors"]:
        return 1
    if r["warnings"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
