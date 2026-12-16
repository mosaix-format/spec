#!/usr/bin/env python3
"""
mosaix_migrate.py — bring existing vaults to Mosaix Format v1.0 conformance.

Standard library only. Reads .md files, infers missing CORE keys from content,
and writes updated frontmatter. Does NOT modify note bodies.

Usage:
    python mosaix_migrate.py <vault_dir> [--dry-run] [--git-dates]
    python mosaix_migrate.py <vault_dir> --to 2.0 [--apply]
    python mosaix_migrate.py <vault_dir> --lite [--apply]

--to 2.0      Move a 1.x vault to Mosaix 2.0 (RFC 0001 §7). Dry run unless --apply:
              adds a ULID `id` to notes without one; gives new ids to duplicates among
              notes that are not superseded (keeping the id on the oldest) and lists the
              links that pointed to the old id; renames `origin` to `basis` inside dossier
              maps; reports what needs a person (E021–E024); and sets `mosaix: "2.0"` in
              the meta note only if the vault then checks clean against 2.0. Also rewrites
              note-to-note relations (see --relations).

--relations   Only rewrite note-to-note relations written `{target, type}` (or `{to, type}`
              without `from`) to the full form `{from: <this note's title>, type, to}`
              (RFC 0002 Q5). Dry run unless --apply. The short form stays readable; the full
              form is what every tool understands.

--lite        The smallest upgrade (#33): what the checker's lite profile needs, nothing else.
              Dry run unless --apply. A note without frontmatter gets one with `title` (its
              file name), `id` and `rev`; a note without `id` gets a ULID right after `title`;
              a note without `rev` gets one at the end of its frontmatter. Keys are never
              reordered or rewritten, the body is never touched (byte for byte, line endings
              included), except a byte order mark before the frontmatter, which is removed:
              the checker cannot see a frontmatter behind it. Invalid or duplicate ids are
              listed for a person. Then reports the verdict of `audit_reference.py --profile=lite`.

--dry-run     Show what would change without writing any files.
--git-dates   Use `git log --format=%aI -1 -- <file>` for the `updated` date.
              Falls back to filesystem mtime if git is unavailable or the file
              is not tracked.

© 2026 Andrea Fiorino — CC BY-SA 4.0 (same licence as the specification).
"""
from __future__ import annotations

import hashlib
import random
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

# ── Constants ──────────────────────────────────────────────────────────────────

CORE_KEYS = ("title", "updated", "tags", "summary", "keywords", "rev")
ALL_INFERRED = ("title", "id", "updated", "tags", "status", "summary",
                "keywords", "entities", "relations", "links", "rev")

EXCLUDED_DIRS = frozenset({
    "_inbox", "_private", ".obsidian", ".git", "node_modules",
    ".trash", "__pycache__", ".vault-ingest",
})

META_DIRS   = frozenset({"_meta", "99-meta", "meta"})
META_NAMES  = frozenset({
    "conventions", "metodo e convenzioni", "claude", "readme",
    "taxonomy", "tag index", "tassonomia", "indice tag",
})
LEDGER_NAMES = frozenset({"open questions", "assunzioni da confermare", "domande aperte"})
MOC_NAMES   = frozenset({"home", "00-index", "index", "00-indice", "indice"})

# Italian → English canonical mapping (§3.1 KEY_ALIASES)
KEY_ALIASES: dict[str, str] = {
    "titolo": "title",
    "aggiornato": "updated",
    "riassunto": "summary",
    "parole_chiave": "keywords",
    "mcp_entita": "entities",
    "mcp_relazioni": "relations",
    "mcp_collegamenti": "links",
    "mcp_rev": "rev",
    "mcp_frammenti": "fragments",
    "mcp_pool": "pool",
    "mcp_layout": "layout",
    "tipo": "type",
    "stato": "status",
}

# ── ULID generation ────────────────────────────────────────────────────────────

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _ulid() -> str:
    """Generate a valid ULID (48-bit ms timestamp + 80-bit random, Crockford Base32)."""
    ms = int(time.time() * 1000)
    rand = random.getrandbits(80)
    # Timestamp: 10 chars (48-bit value encoded in 50 bits → top 2 bits always 0 → first char 0-7)
    ts_chars: list[str] = []
    v = ms & 0xFFFFFFFFFFFF
    for _ in range(10):
        ts_chars.append(_CROCKFORD[v & 0x1F])
        v >>= 5
    ts_chars.reverse()
    # Random: 16 chars (80 bits)
    rand_chars: list[str] = []
    for _ in range(16):
        rand_chars.append(_CROCKFORD[rand & 0x1F])
        rand >>= 5
    rand_chars.reverse()
    return "".join(ts_chars) + "".join(rand_chars)


# ── Stopwords (EN + IT, ~200 words) ───────────────────────────────────────────

_STOPWORDS = frozenset("""
a about above after again against all also am an and any are arent as at
be because been before being below between both but by cant cannot could
couldnt did didnt do does doesnt doing dont down during each few for from
further get got had hadnt has hasnt have havent having he hed hell hes her
here heres hers herself him himself his how hows i id ill im ive if in
into is isnt it its itself lets me more most mustnt my myself no nor not
of off on once only or other ought our ours ourselves out over own same
shant she shed shell shes should shouldnt so some such than that thats
the their theirs them themselves then there theres these they theyd theyll
theyre theyve this those through to too under until up very was wasnt we
wed well were weve were werent what whats when whens where wheres which
while who whos whom why whys will with wont would wouldnt you youd youll
youre youve your yours yourself yourselves
a ad agli al alla alle allo anche avere avevano aveva avevo
chi ci cio come con cosa cui
da dagli dal dalla dalle dallo degli dei del della dello delle di dove
e ed era erano essere
fa fare fatto fu
gli
ha hanno ho
i il in io
la le li lo loro
ma me mia mio mi
ne nel nella nello nell nelle non
o
per poi pure però
qui
se si sia siamo siete siano sono sua sue sul sulla sulle suo suoi
ti tra tu tua tue tuo tuoi
un una uno uno
vi
""".split())


# ── Regex ──────────────────────────────────────────────────────────────────────

_WIKILINK = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_BODY_TAG  = re.compile(r"(?<![\w/&])#((?![0-9A-Fa-f]{3,8}\b)[A-Za-z][A-Za-z0-9_/\-]*)")
_H1        = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_TOKEN     = re.compile(r"[A-Za-zÀ-ÿ]{3,}")
_ULID_RE   = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")


# ── Frontmatter split ──────────────────────────────────────────────────────────

def _split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """
    Return (raw_fm_block, body, close_pos).
    raw_fm_block is the YAML content between the two --- markers (may start with \\n).
    close_pos is the index in text where \\n--- ends (text[close_pos + 4:] is the body).
    Returns (None, text, -1) when no valid frontmatter is found.
    """
    if not text.startswith("---"):
        return None, text, -1
    end = text.find("\n---", 3)
    if end < 0:
        return None, text, -1
    raw = text[3:end]        # YAML block (starts with \n)
    body = text[end + 4:]    # content after \n---
    return raw, body, end


def _fm_keys(raw: str) -> dict[str, str]:
    """
    Extract top-level YAML keys from a raw frontmatter block.
    Returns {canonical_key: original_key_name}.
    Only processes unindented lines (top-level keys).
    """
    found: dict[str, str] = {}
    for line in raw.splitlines():
        if not line or line[0] in (" ", "\t", "#", "-"):
            continue
        if ":" in line:
            k = line.split(":")[0].strip()
            if k:
                canon = KEY_ALIASES.get(k, k)
                found[canon] = k
    return found


# ── Inference helpers ──────────────────────────────────────────────────────────

def _infer_title(path: Path, body: str) -> str:
    m = _H1.search(body)
    if m:
        return m.group(1).strip()
    stem = re.sub(r"[-_]+", " ", path.stem)
    return stem.title()


def _mtime_date(path: Path) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime))


def _git_date(path: Path) -> str | None:
    try:
        r = subprocess.run(
            ["git", "log", "--format=%aI", "-1", "--", str(path)],
            capture_output=True, text=True, timeout=5,
        )
        out = r.stdout.strip()
        if out:
            return out[:10]
    except Exception:
        pass
    return None


def _infer_updated(path: Path, git_dates: bool) -> str:
    if git_dates:
        d = _git_date(path)
        if d:
            return d
    return _mtime_date(path)


def _extract_body_tags(body: str) -> list[str]:
    """Extract inline Obsidian-style #tags from body, skipping heading lines."""
    seen: set[str] = set()
    result: list[str] = []
    for line in body.splitlines():
        s = line.lstrip()
        # Skip ATX headings: # ... ## ... etc. (# followed by space)
        if s.startswith("#") and (len(s) < 2 or s[1] in (" ", "\t", "#")):
            continue
        for m in _BODY_TAG.finditer(line):
            t = m.group(1)
            if t not in seen:
                seen.add(t)
                result.append(t)
    return result


def _infer_summary(body: str) -> str:
    """
    Extract 120–240 chars of plain text from body, cutting at the last sentence
    boundary (period or semicolon) within that window.
    Uses the full body if shorter than 120 chars.
    Returns empty string if body is essentially empty.
    """
    # Strip wikilink syntax and resolve to display text
    clean = _WIKILINK.sub(lambda m: m.group(1), body)
    # Remove heading markers
    clean = re.sub(r"^#+\s+", "", clean, flags=re.MULTILINE)
    # Collapse whitespace within each paragraph, then join paragraphs with space
    # Collapse all whitespace (including soft line breaks within a paragraph) to single spaces
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n{2,}", clean)]
    text = " ".join(p for p in paras if p)

    if not text:
        return ""
    if len(text) <= 120:
        return text
    if len(text) <= 240:
        return text

    # Find last sentence boundary in 120–240 range (scan backwards from 240)
    window = min(240, len(text) - 1)
    for i in range(window, 119, -1):
        if text[i] in ".;":
            return text[: i + 1]

    # No boundary found — cut at 240, respecting word boundary
    cut = text[:240]
    last_space = cut.rfind(" ")
    return cut[:last_space] if last_space > 120 else cut


def _infer_keywords(body: str, title: str) -> list[str]:
    """Top 6–8 significant words by frequency, supplemented from title if needed."""
    tokens = _TOKEN.findall((body + " " + title).lower())
    counts = Counter(
        t for t in tokens
        if t not in _STOPWORDS and len(t) >= 4
    )
    top = [w for w, _ in counts.most_common(8)]
    if len(top) < 6:
        for w in _TOKEN.findall(title.lower()):
            if w not in _STOPWORDS and len(w) >= 4 and w not in top:
                top.append(w)
                if len(top) == 6:
                    break
    return top[:8]


def _extract_links(body: str) -> list[str]:
    """Extract wikilink targets from body, deduplicated, in order of appearance."""
    seen: set[str] = set()
    result: list[str] = []
    for m in _WIKILINK.finditer(body):
        t = m.group(1).strip()
        if t and t not in seen:
            seen.add(t)
            result.append(t)
    return result


def _rev(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]


# ── YAML serialisation (for appended keys only) ────────────────────────────────

def _yaml_str(v: str) -> str:
    """Serialise a string value for YAML, quoting when necessary."""
    special = set(':"\'\n#[]{}|>&*!%@`')
    if not v:
        return '""'
    if any(c in v for c in special) or v[0] == " " or v[-1] == " ":
        escaped = (
            v.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        return f'"{escaped}"'
    return v


def _yaml_list(items: list) -> str:
    """Serialise a list as a YAML flow sequence."""
    if not items:
        return "[]"
    parts = []
    for x in items:
        if isinstance(x, str):
            parts.append(_yaml_str(x) if any(c in x for c in '",[]{}:') else x)
        else:
            parts.append(str(x))
    return "[" + ", ".join(parts) + "]"


def _append_keys(raw_fm: str, additions: dict) -> str:
    """
    Append new key: value lines to a raw frontmatter block.
    Returns the updated block (retains the original content verbatim).
    """
    new_lines: list[str] = []
    for k, v in additions.items():
        if isinstance(v, list):
            new_lines.append(f"{k}: {_yaml_list(v)}")
        elif isinstance(v, str):
            new_lines.append(f"{k}: {_yaml_str(v)}")
        else:
            new_lines.append(f"{k}: {v}")

    if raw_fm.strip():
        # Preserve existing content exactly; append after a single newline
        return raw_fm.rstrip("\n") + "\n" + "\n".join(new_lines) + "\n"
    else:
        # Fresh frontmatter block (no prior content)
        return "\n".join(new_lines) + "\n"


# ── Single-file migration ──────────────────────────────────────────────────────

def migrate_file(
    path: Path,
    vault: Path,
    dry_run: bool,
    git_dates: bool,
) -> tuple[bool, dict]:
    """
    Inspect one .md file and add missing CORE keys + id/status.

    Returns (modified, additions_dict).
    modified=False means the file was already conformant (or unreadable/unparseable).
    In dry_run mode the file is never written; additions_dict still shows what would change.
    """
    try:
        # utf-8-sig strips the BOM that some editors (and PowerShell 5.1) prepend
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        print(f"  ⚠ Cannot read {path.relative_to(vault)}: {exc}", file=sys.stderr)
        return False, {}

    raw_fm, body, close_pos = _split_frontmatter(text)

    # Paranoid guard: if frontmatter marker found but position lost, skip safely
    if raw_fm is not None and close_pos < 0:
        print(
            f"  ⚠ Unclosed frontmatter in {path.relative_to(vault)}, skipping",
            file=sys.stderr,
        )
        return False, {}

    existing = _fm_keys(raw_fm) if raw_fm is not None else {}

    def missing(key: str) -> bool:
        return key not in existing

    # Infer title early (shared by keywords and fallback)
    title = _infer_title(path, body)

    additions: dict = {}

    if missing("title"):
        additions["title"] = title
    if missing("id"):
        additions["id"] = _ulid()
    if missing("updated"):
        additions["updated"] = _infer_updated(path, git_dates)
    if missing("status"):
        additions["status"] = "to-confirm"
    if missing("tags"):
        tags = _extract_body_tags(body)
        additions["tags"] = tags  # may be [] — tells the user to fill it in
    if missing("summary"):
        s = _infer_summary(body)
        if s:
            additions["summary"] = s
    if missing("keywords"):
        kw = _infer_keywords(body, title)
        additions["keywords"] = kw  # may be [] for very short or stop-word-only bodies
    if missing("entities"):
        additions["entities"] = []
    if missing("relations"):
        additions["relations"] = []
    if missing("links"):
        additions["links"] = _extract_links(body)
    if missing("rev"):
        additions["rev"] = _rev(body)

    if not additions:
        return False, {}

    if dry_run:
        return True, additions

    # Reconstruct the file with new keys appended to the frontmatter block
    if raw_fm is not None:
        new_fm = _append_keys(raw_fm, additions)
        new_text = "---" + new_fm + "---" + text[close_pos + 4:]
    else:
        new_fm = _append_keys("", additions)
        new_text = "---\n" + new_fm + "---\n" + text

    path.write_text(new_text, encoding="utf-8")
    return True, additions


# ── Vault structure helpers ────────────────────────────────────────────────────

def _is_meta(path: Path, vault: Path) -> bool:
    rel_parts = path.relative_to(vault).parts
    return (
        path.stem.lower() in META_NAMES
        or any(part.lower() in META_DIRS for part in rel_parts[:-1])
    )


def _collect_all_tags(vault: Path) -> list[str]:
    """Aggregate all tags found across vault: frontmatter tags + inline body #tags."""
    seen: set[str] = set()
    for p in vault.rglob("*.md"):
        rel_parts = p.relative_to(vault).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
            continue
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        raw_fm, body, _ = _split_frontmatter(text)
        # Frontmatter tags (simple extraction: find tags: [...] or tags:\n  - x lines)
        if raw_fm:
            in_tags = False
            for line in raw_fm.splitlines():
                stripped = line.strip()
                if not in_tags:
                    m = re.match(r"^tags\s*:\s*(.*)", stripped)
                    if m:
                        rest = m.group(1).strip()
                        if rest.startswith("[") and rest.endswith("]"):
                            for t in rest[1:-1].split(","):
                                t = t.strip().strip("\"'")
                                if t:
                                    seen.add(t)
                        elif rest:
                            seen.add(rest.strip("\"'"))
                        else:
                            in_tags = True
                else:
                    if stripped.startswith("- "):
                        t = stripped[2:].strip().strip("\"'")
                        if t:
                            seen.add(t)
                    elif stripped and not stripped.startswith("#"):
                        in_tags = False
        # Inline body tags
        for t in _extract_body_tags(body):
            seen.add(t)
    return sorted(seen)


def _normalize_stem(stem: str) -> str:
    """Normalise a file stem for name-based detection (lowercase, hyphens/underscores → spaces)."""
    return re.sub(r"[-_]+", " ", stem).lower()


def _full_fm(
    title: str,
    ntype: str,
    tags: list[str],
    summary: str,
    keywords: list[str],
    body: str,
    extra: dict | None = None,
) -> str:
    """Build a complete Mosaix frontmatter block for a generated vault-structure file."""
    today = time.strftime("%Y-%m-%d")
    note_id = _ulid()
    note_rev = _rev(body)
    lines = [
        f"title: {_yaml_str(title)}",
        f"id: {note_id}",
        f"type: {ntype}",
        f"updated: {today}",
        f"tags: {_yaml_list(tags)}",
        "status: sourced",
        f"summary: {_yaml_str(summary)}",
        f"keywords: {_yaml_list(keywords)}",
        "entities: []",
        "relations: []",
        "links: []",
        f"rev: {note_rev}",
    ]
    if extra:
        for k, v in extra.items():
            lines.append(f"{k}: {_yaml_str(str(v)) if isinstance(v, str) else v}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def _ensure_moc(vault: Path, dry_run: bool, note_stems: list[str]) -> tuple[bool, str]:
    """Create Home.md if no MOC exists. Returns (created, rel_path)."""
    for p in vault.rglob("*.md"):
        low = p.stem.lower()
        if low in MOC_NAMES or "moc" in low:
            return False, str(p.relative_to(vault)).replace("\\", "/")

    moc_path = vault / "Home.md"
    rel = "Home.md"
    links_block = "\n".join(f"- [[{s}]]" for s in sorted(note_stems))
    body = (
        "\n# Home\n\n"
        "Map of content for this vault. "
        "An index of all notes — follow the links to any note.\n\n"
        "## Notes\n\n"
        f"{links_block}\n"
    )
    summary = (
        "Map of content for this vault. "
        "An index of all notes, organized as a starting point for exploration. "
        "Follow the links to any note."
    )
    keywords = ["home", "index", "map", "content", "vault", "notes"]
    fm = _full_fm("Home", "moc", ["moc"], summary, keywords, body)
    content = fm + body
    if not dry_run:
        moc_path.write_text(content, encoding="utf-8")
    return True, rel


def _ensure_meta(
    vault: Path, dry_run: bool, all_tags: list[str]
) -> tuple[bool, str]:
    """Create _meta/meta.md if no meta note exists. Returns (created, rel_path)."""
    for p in vault.rglob("*.md"):
        if _is_meta(p, vault):
            return False, str(p.relative_to(vault)).replace("\\", "/")

    meta_dir = vault / "_meta"
    meta_path = meta_dir / "meta.md"
    rel = "_meta/meta.md"
    # Declare moc and ledger tags in addition to vault-specific ones
    declared_tags = sorted(set(all_tags) | {"moc", "ledger"})
    tag_lines = "\n".join(f"- #{t}" for t in declared_tags) or "(none found)"
    body = (
        "\n# Vault Conventions\n\n"
        "Meta note for Mosaix Format v1.0. "
        "Declare your taxonomy, reliability convention, and domain keys here.\n\n"
        "Reliability: key `status` with values `sourced`, `to-confirm`, `superseded`.\n\n"
        f"## Tags\n\n{tag_lines}\n"
    )
    summary = (
        "Meta note for Mosaix Format v1.0 — declares the vault's tag taxonomy, "
        "reliability convention (status key: sourced, to-confirm, superseded), "
        "domain keys, entity types, and relation types."
    )
    keywords = ["conventions", "meta", "taxonomy", "tags", "reliability", "vault"]
    fm = _full_fm(
        "Vault Conventions", "meta", declared_tags, summary, keywords, body,
        extra={"mosaix": '"1.0"'},
    )
    content = fm + body
    if not dry_run:
        meta_dir.mkdir(exist_ok=True)
        meta_path.write_text(content, encoding="utf-8")
    return True, rel


def _ensure_ledger(vault: Path, dry_run: bool) -> tuple[bool, str]:
    """
    Create _meta/Open questions.md if no ledger exists. Returns (created, rel_path).
    The stem 'Open questions' matches audit_reference's LEDGER_NAMES ('open questions').
    """
    for p in vault.rglob("*.md"):
        # Normalise stem so "open-questions" also matches "open questions"
        if _normalize_stem(p.stem) in LEDGER_NAMES:
            return False, str(p.relative_to(vault)).replace("\\", "/")

    meta_dir = vault / "_meta"
    ledger_path = meta_dir / "Open questions.md"
    rel = "_meta/Open questions.md"
    body = (
        "\n# Open Questions\n\n"
        "Ledger of open questions and unverified assumptions.\n\n"
        "Add one entry per open question or assumption that needs to be resolved.\n"
    )
    summary = (
        "Ledger of open questions, unverified assumptions, and items requiring follow-up. "
        "Each entry records a question or assumption to be resolved or confirmed before "
        "a note can be marked sourced."
    )
    keywords = ["questions", "open", "ledger", "assumptions", "verify", "confirm"]
    fm = _full_fm("Open Questions", "ledger", ["ledger"], summary, keywords, body)
    content = fm + body
    if not dry_run:
        meta_dir.mkdir(exist_ok=True)
        ledger_path.write_text(content, encoding="utf-8")
    return True, rel


# ── Entry point ────────────────────────────────────────────────────────────────

# ── Migration to 2.0 (RFC 0001 §7) ─────────────────────────────────────────────

_FM_ID_RE = re.compile(r"^id:\s*(.*?)\s*$", re.M)
_FM_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):", re.M)


def _load_checker():
    import importlib.util
    spec = importlib.util.spec_from_file_location("audit_reference", Path(__file__).with_name("audit_reference.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _insert_id(raw: str, new_id: str) -> str:
    """Put `id:` right after `title:` (canonical order), or first if there is no title."""
    lines = raw.split("\n")
    for i, line in enumerate(lines):
        if re.match(r"^(title|titolo):", line):
            lines.insert(i + 1, f"id: {new_id}")
            return "\n".join(lines)
    start = 1 if lines and lines[0] == "" else 0
    lines.insert(start, f"id: {new_id}")
    return "\n".join(lines)


def _dossier_basis(raw: str) -> tuple[str, int]:
    """Rename origin/origine to basis/base inside the `dossier` map (flow or block). Returns (raw, count)."""
    out, count, in_block = [], 0, False
    for line in raw.split("\n"):
        m = re.match(r"^(dossier|scheda):\s*(\{.*)$", line)
        if m:
            new = re.sub(r"(?<=[{,\s])origine:", "base:", line)
            new = re.sub(r"(?<=[{,\s])origin:", "basis:", new)
            count += new != line
            out.append(new)
            in_block = False
            continue
        if re.match(r"^dossier:\s*$", line):
            in_block = True
            out.append(line)
            continue
        if in_block:
            if line and not line[0].isspace():
                in_block = False
            else:
                new = re.sub(r"^(\s+)origine:", r"\1base:", line)
                new = re.sub(r"^(\s+)origin:", r"\1basis:", new)
                count += new != line
                line = new
        out.append(line)
    return "\n".join(out), count


_REL_LINE = re.compile(r"^(\s*-\s*)(\{.*\})\s*$")


def _flow_val(v: str) -> str:
    """A value inside a flow map: quoted when it holds flow syntax."""
    v = str(v)
    if not v or any(c in v for c in ',:{}[]#"\'') or v != v.strip():
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return v


def _note_relations(raw: str, title: str, scalar) -> tuple[str, int, int]:
    """Rewrite `{target, type}` relations under `relations:`/`mcp_relazioni:` to
    `{from: title, type, to}`. Returns (raw, rewritten, block-form items left for a person)."""
    out, count, manual, in_rel = [], 0, 0, False
    for line in raw.split("\n"):
        if re.match(r"^(relations|mcp_relazioni):\s*$", line):
            in_rel = True
            out.append(line)
            continue
        if in_rel and line and not line[0].isspace() and not line.lstrip().startswith("-"):
            in_rel = False
        if in_rel:
            m = _REL_LINE.match(line)
            if m:
                d = scalar(m.group(2))
                if isinstance(d, dict) and not any(k in d for k in ("from", "da")):
                    to = d.get("target", d.get("to", d.get("a")))
                    rtype = d.get("type", d.get("tipo"))
                    if to:
                        line = (f"{m.group(1)}{{from: {_flow_val(title)}, type: {_flow_val(rtype or '')}, "
                                f"to: {_flow_val(to)}}}")
                        count += 1
            elif re.match(r"^\s*-\s*target:", line):
                manual += 1
        out.append(line)
    return "\n".join(out), count, manual


def migrate_relations(vault: Path, apply: bool, quiet: bool = False,
                      new_raw: dict | None = None, notes: dict | None = None,
                      changes: dict | None = None) -> int:
    """`--relations`: note-to-note relations to the full form. Standalone, or as a step of --to 2.0."""
    checker = _load_checker()
    standalone = notes is None
    if standalone:
        notes, new_raw, changes = {}, {}, {}
        for p in sorted(vault.rglob("*.md")):
            parts = p.relative_to(vault).parts
            if any(part in EXCLUDED_DIRS for part in parts[:-1]):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            raw, body, _ = _split_frontmatter(text)
            if raw is None:
                continue
            fm = checker.normalise(checker.parse_frontmatter(text)[0] or {})
            notes["/".join(parts)] = {"path": p, "raw": raw, "body": body, "fm": fm}
    total = 0
    for rel, n in notes.items():
        title = str(n["fm"].get("title") or n["path"].stem)
        raw2, cnt, manual = _note_relations(new_raw.get(rel, n["raw"]), title, checker._scalar)
        if cnt:
            new_raw[rel] = raw2
            total += cnt
            changes.setdefault(rel, []).append(f"~ {cnt} note-to-note relation(s) -> {{from: {title}, type, to}}")
        if manual:
            changes.setdefault(rel, []).append(f"! {manual} relation(s) with `target:` in block form: rewrite by hand")
    if standalone:
        for rel in sorted(changes):
            print(rel)
            for c in changes[rel]:
                print("  " + c)
        if apply:
            for rel, raw in new_raw.items():
                n = notes[rel]
                n["path"].write_text("---" + raw + "\n---" + n["body"], encoding="utf-8")
        print()
        print(f"{'Applied' if apply else '[DRY RUN] Would apply'}: {total} relation(s) in {len(new_raw)} note(s).")
        if not apply:
            print("Run again with --apply to write. Bodies are never touched.")
    return total


def migrate_to_2(vault: Path, apply: bool) -> int:
    checker = _load_checker()
    ulid_re = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
    files = []
    for p in sorted(vault.rglob("*.md")):
        parts = p.relative_to(vault).parts
        if any(part in EXCLUDED_DIRS for part in parts[:-1]):
            continue
        files.append(p)
    # payload folders declared in the meta note are not notes
    pre = checker.audit(vault, target="2.0")
    meta = None
    payload: tuple[str, ...] = ()
    for p in files:
        fm, _ = checker.parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        if fm and "mosaix" in fm and (_is_meta(p, vault)):
            meta = p
            payload = tuple(str(x) for x in (fm.get("payload") or []))
            break

    notes = {}
    for p in files:
        rel = str(p.relative_to(vault)).replace("\\", "/")
        if any(rel.startswith(x) for x in payload):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        raw, body, _ = _split_frontmatter(text)
        if raw is None:
            continue
        fm = checker.normalise(checker.parse_frontmatter(text)[0] or {})
        notes[rel] = {"path": p, "text": text, "raw": raw, "body": body, "fm": fm,
                      "superseded": str(fm.get("status", "")).lower() == "superseded"}

    changes: dict[str, list[str]] = {}
    new_raw: dict[str, str] = {}

    # 1. missing or invalid id
    for rel, n in notes.items():
        nid = str(n["fm"].get("id") or "").strip()
        if not nid:
            new_id = _ulid()
            new_raw[rel] = _insert_id(new_raw.get(rel, n["raw"]), new_id)
            changes.setdefault(rel, []).append(f"+ id: {new_id}")
        elif not ulid_re.match(nid):
            changes.setdefault(rel, []).append(f"! id `{nid}` is not a ULID: replace it by hand (links may use it)")

    # 2. duplicate ids among current notes: the oldest keeps it
    by_id: dict[str, list[str]] = {}
    for rel, n in notes.items():
        nid = str(n["fm"].get("id") or "").strip()
        if nid and not n["superseded"]:
            by_id.setdefault(nid, []).append(rel)
    for nid, rels in by_id.items():
        if len(rels) < 2:
            continue
        rels.sort(key=lambda r: (str(notes[r]["fm"].get("updated", "9999")), r))
        users = [r for r, n in notes.items() if nid in [str(x).strip() for x in (n["fm"].get("links") or [])]]
        for rel in rels[1:]:
            new_id = _ulid()
            new_raw[rel] = _FM_ID_RE.sub(f"id: {new_id}", new_raw.get(rel, notes[rel]["raw"]), count=1)
            changes.setdefault(rel, []).append(f"~ id {nid} -> {new_id} (duplicate of {rels[0]})")
            for u in users:
                changes.setdefault(u, []).append(f"? links to {nid}: still {rels[0]}; point it to {new_id} if it meant {rel}")

    # 3. dossier origin -> basis
    for rel, n in notes.items():
        if not isinstance(n["fm"].get("dossier"), dict):
            continue
        raw2, cnt = _dossier_basis(new_raw.get(rel, n["raw"]))
        if cnt:
            new_raw[rel] = raw2
            changes.setdefault(rel, []).append("~ dossier origin -> basis")

    # 3b. note-to-note relations to the full form (RFC 0002 Q5)
    migrate_relations(vault, apply, new_raw=new_raw, notes=notes, changes=changes)

    for rel in sorted(changes):
        print(rel)
        for c in changes[rel]:
            print("  " + c)

    if apply:
        for rel, raw in new_raw.items():
            n = notes[rel]
            n["path"].write_text("---" + raw + "\n---" + n["body"], encoding="utf-8")

    # 4. what needs a person
    post = checker.audit(vault, target="2.0") if apply else pre
    human = [e for e in post["errors"] if any(c in e for c in ("question does not end", "origin `", "as_of `", "not in the declared vocabulary"))]
    print()
    print(f"{'Applied' if apply else '[DRY RUN] Would apply'}: {sum(1 for r in new_raw)} note(s) rewritten.")
    if human:
        print(f"Needs a person ({len(human)}):")
        for e in human:
            print("  " + e)

    # 5. declare 2.0 only when clean
    if apply:
        if not post["errors"] and meta is not None:
            t = meta.read_text(encoding="utf-8")
            t2 = re.sub(r'^mosaix:\s*.*$', 'mosaix: "2.0"', t, count=1, flags=re.M)
            meta.write_text(t2, encoding="utf-8")
            print(f'Meta note {meta.relative_to(vault)}: mosaix: "2.0"')
        else:
            print(f"Not declared 2.0: {len(post['errors'])} error(s) remain under 2.0 "
                  f"(python audit_reference.py {vault} --target=2.0 --verbose).")
    else:
        print("Run again with --apply to write. The meta note is set to 2.0 only if the vault then checks clean.")
    return 0


def _note_files(vault: Path, checker) -> list[tuple[Path, str]]:
    """(path, rel) of the notes: outside EXCLUDED_DIRS and the payload folders the meta note declares."""
    files = []
    for p in sorted(vault.rglob("*.md")):
        parts = p.relative_to(vault).parts
        if not any(part in EXCLUDED_DIRS for part in parts[:-1]):
            files.append((p, "/".join(parts)))
    payload: tuple[str, ...] = ()
    for p, _rel in files:
        if _is_meta(p, vault):
            fm, _ = checker.parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
            if fm and "mosaix" in fm:
                payload = tuple(str(x) for x in (fm.get("payload") or []))
                break
    return [(p, rel) for p, rel in files if not (payload and rel.startswith(payload))]


def migrate_lite(vault: Path, apply: bool) -> int:
    """`--lite`: frontmatter, `id` and `rev` where missing; nothing else changes (see the docstring)."""
    checker = _load_checker()
    ulid_re = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
    bom = "\ufeff"
    changes: dict[str, list[str]] = {}
    writes: dict[Path, bytes] = {}
    ids: dict[str, list[str]] = {}
    for p, rel in _note_files(vault, checker):
        try:
            text = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            changes.setdefault(rel, []).append(f"! not read ({exc.__class__.__name__}): left as is")
            continue
        if text.startswith(bom):   # the checker reads `\ufeff---` as no frontmatter (E001)
            text = text[1:]
            changes.setdefault(rel, []).append("- byte order mark (the frontmatter must start the file)")
            writes[p] = text.encode("utf-8")
        lead = ""
        nl = "\r\n" if "\r\n" in text else "\n"
        raw, body, _ = _split_frontmatter(text)
        if raw is None:
            new_id = _ulid()
            block = nl.join(["---", f"title: {_yaml_str(p.stem)}", f"id: {new_id}", f"rev: {_rev(text)}", "---", ""])
            writes[p] = (lead + block + text).encode("utf-8")
            changes.setdefault(rel, []).append(f"+ frontmatter (title, id: {new_id}, rev)")
            continue
        fm = checker.normalise(checker.parse_frontmatter(text)[0] or {})
        superseded = str(fm.get("status", "")).lower() == "superseded"
        lines = raw.split("\n")
        nid = str(fm.get("id") or "").strip()
        cr = "\r" if nl == "\r\n" else ""
        if not nid:
            nid = _ulid()
            at = next((i + 1 for i, ln in enumerate(lines) if re.match(r"^(title|titolo):", ln)),
                      1 if lines and lines[0] in ("", "\r") else 0)
            lines.insert(at, f"id: {nid}{cr}")
            changes.setdefault(rel, []).append(f"+ id: {nid}")
        elif not ulid_re.match(nid):
            changes.setdefault(rel, []).append(f"! id `{nid}` is not a ULID: replace it by hand (links may use it)")
        if not superseded:
            ids.setdefault(nid, []).append(rel)
        if not fm.get("rev"):
            last = len(lines) - 1 if lines and lines[-1] in ("", "\r") else len(lines)
            lines.insert(last, f"rev: {_rev(body)}{cr}")
            changes.setdefault(rel, []).append("+ rev")
        new_raw = "\n".join(lines)
        if new_raw != raw:
            writes[p] = (lead + "---" + new_raw + "\n---" + body).encode("utf-8")
    for nid, rels in ids.items():
        if len(rels) > 1:
            for rel in rels:
                changes.setdefault(rel, []).append(f"! id {nid} also on {', '.join(r for r in rels if r != rel)}: "
                                                   "give one of them a new id by hand (or --to 2.0)")
    for rel in sorted(changes):
        print(rel)
        for c in changes[rel]:
            print("  " + c)
    if apply:
        for p, data in writes.items():
            p.write_bytes(data)
    print()
    print(f"{'Applied' if apply else '[DRY RUN] Would apply'}: {len(writes)} note(s) rewritten "
          "(frontmatter only; bodies never touched).")
    if apply:
        r = checker.audit(vault, profile="lite")
        print(f"Lite profile: {'CONFORMANT' if r['conformant'] else 'NOT CONFORMANT'} — "
              f"{len(r['errors'])} error(s), {r['demoted']} more for full conformance "
              f"(python audit_reference.py {vault} --profile=lite --verbose).")
    else:
        print("Run again with --apply to write.")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2

    vault = Path(argv[1]).resolve()
    if "--relations" in argv:
        migrate_relations(vault, apply="--apply" in argv)
        return 0
    if "--lite" in argv:
        return migrate_lite(vault, apply="--apply" in argv)
    if "--to" in argv:
        to = argv[argv.index("--to") + 1] if argv.index("--to") + 1 < len(argv) else ""
        if not to.startswith("2"):
            print("Error: --to supports 2.0 only", file=sys.stderr)
            return 2
        return migrate_to_2(vault, apply="--apply" in argv)
    dry_run   = "--dry-run"   in argv
    git_dates = "--git-dates" in argv

    if not vault.is_dir():
        print(f"Error: {vault} is not a directory", file=sys.stderr)
        return 1

    # Collect all .md files (respecting EXCLUDED_DIRS)
    files: list[Path] = []
    for p in vault.rglob("*.md"):
        rel_parts = p.relative_to(vault).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
            continue
        files.append(p)
    files.sort()

    processed = 0
    modified  = 0
    skipped   = 0
    note_stems: list[str] = []

    for p in files:
        rel = str(p.relative_to(vault)).replace("\\", "/")
        processed += 1
        note_stems.append(p.stem)

        changed, additions = migrate_file(p, vault, dry_run, git_dates)

        if changed:
            modified += 1
            if dry_run:
                print(f"[DRY RUN] Would modify: {rel}")
                for k, v in additions.items():
                    if isinstance(v, list):
                        print(f"  + {k}: {_yaml_list(v)}")
                    else:
                        print(f"  + {k}: {_yaml_str(str(v))}")
        else:
            skipped += 1

    # Vault structure
    all_tags = _collect_all_tags(vault)
    moc_created,    moc_path    = _ensure_moc(vault, dry_run, note_stems)
    meta_created,   meta_path   = _ensure_meta(vault, dry_run, all_tags)
    ledger_created, ledger_path = _ensure_ledger(vault, dry_run)

    # ── Report ─────────────────────────────────────────────────────────────────
    prefix = "[DRY RUN] " if dry_run else ""
    print()
    print(f"{prefix}Migration complete.")
    print()
    print(f"  Notes processed:  {processed:6d}")
    print(f"  Notes modified:   {modified:6d}  (frontmatter added/updated)")
    print(f"  Notes skipped:    {skipped:6d}  (already conformant)")
    print()
    print("  Vault structure:")
    moc_label    = "(created)"    if moc_created    else "(existing)"
    meta_label   = f"(created, {len(all_tags)} tags collected)" if meta_created else "(existing)"
    ledger_label = "(created)"    if ledger_created else "(existing)"
    print(f"    MOC:              {moc_path} {moc_label}")
    print(f"    Meta note:        {meta_path} {meta_label}")
    print(f"    Ledger:           {ledger_path} {ledger_label}")
    print()
    if modified:
        print("  ⚠ All migrated notes have status: to-confirm")
        print("    Review each note and change to status: sourced when verified.")
        print()
    print(f"  Next: python audit_reference.py {argv[1]}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
