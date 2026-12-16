"""The rules a write must keep, checked against the rest of the vault before anything is written.

One implementation for every writer (#27): `mosaix.crud` and the reference MCP server call these
functions. They are the checker's rules that depend on other notes:

- E020: an `id` already used by another note that is not superseded (R7);
- E008 / E009: a `links` entry (by `id` or by name) that resolves to no note;
- E006: a wikilink or embed in the body that resolves to no note;
- E011: a fragment of a `type: document` note that does not exist.

Standard library only. Notes are read with the reference checker's parser (`mosaix._audit`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, NamedTuple

from . import _audit
from .safe_io import STATE_DIR, ConflictError, file_version

SUPERSEDED_SUFFIX = "_superseded"


class NoteRef(NamedTuple):
    """What the vault-level rules need to know about one existing note."""
    rel: str    # path relative to the vault root, with `/`
    stem: str   # file name without `.md`
    fm: dict    # frontmatter, normalised (canonical keys)


def is_superseded(stem: str, fm: dict | None) -> bool:
    """A superseded note (R7: `status: superseded`, or the `_superseded` name a writer gives the
    old version) is not live content: it keeps the `id` of the note that replaced it."""
    if str((fm or {}).get("status", "")).strip().lower() == "superseded":
        return True
    return SUPERSEDED_SUFFIX in stem.lower()


def find_vault_root(path: Path | str) -> Path:
    """The vault a note path belongs to: the nearest folder above it that holds `.mosaix/`
    (a vault already indexed or written to), else a `_meta/` folder or a meta note
    (`conventions.md`, …, §5), else the note's own folder."""
    start = Path(path).resolve().parent
    for d in (start, *start.parents):
        if (d / STATE_DIR).is_dir():
            return d
    for d in (start, *start.parents):
        if any((d / m).is_dir() for m in _audit.META_DIRS):
            return d
        if any((d / f"{name}.md").is_file() for name in _audit.META_NAMES):
            return d
    return start


def scan(root: Path) -> list[NoteRef]:
    """Every note of the vault, read as the checker reads it."""
    from .query.model import note_files, read_file
    out = []
    for p, rel, _ in note_files(root):
        if STATE_DIR in Path(rel).parts:
            continue
        parsed = read_file(p)
        fm = _audit.normalise(dict(parsed[0] or {})) if parsed else {}
        out.append(NoteRef(rel, p.stem, fm))
    return out


def link_stems(root: Path) -> set[str]:
    """The names a link can resolve to: every `.md` file, excluded folders included, as the
    checker resolves links."""
    return {p.stem for p in root.rglob("*.md") if STATE_DIR not in p.relative_to(root).parts}


def graph_violations(rel: str, fm: dict, body: str, notes: Iterable[NoteRef],
                     check_links: bool = True, extra_stems: Iterable[str] = ()) -> list[str]:
    """The vault-level rules a note at `rel` would break if written with `fm` and `body`.
    `notes` are the other notes of the vault (an entry for `rel` itself is ignored);
    `extra_stems` are other names a link may resolve to (files in excluded folders, see
    `link_stems`). With `check_links=False` only the `id` is checked (a draft written in
    several steps)."""
    nfm = _audit.normalise(dict(fm))
    stem = Path(rel).stem
    notes = [n for n in notes if n.rel != rel]
    out: list[str] = []
    nid = str(nfm.get("id") or "").strip()
    if nid and not is_superseded(stem, nfm):
        for n in notes:
            if is_superseded(n.stem, n.fm):
                continue
            if str((n.fm or {}).get("id") or "").strip() == nid:
                out.append(f"duplicate `id` {nid}, already on {n.rel} (E020)")
    if not check_links:
        return out
    stems = {n.stem for n in notes} | set(extra_stems) | {stem}
    ids = {str((n.fm or {}).get("id") or "").strip() for n in notes} | {nid}
    for t_raw in nfm.get("links", []) or []:
        t = str(t_raw).strip()
        if not t:
            continue
        if _audit.ULID_RE.match(t):
            if t not in ids:
                out.append(f"links id `{t}` does not resolve to any note (E008)")
        elif t not in stems:
            out.append(f"links target `{t}` does not exist (E009)")
    for target in sorted(set(_audit.WIKILINK.findall(body)) | set(_audit.EMBED.findall(body))):
        t = target.strip().split("/")[-1]
        if t not in stems and "." not in t:
            out.append(f"broken link [[{target.strip()}]] (E006)")
    if str(nfm.get("type", "")).lower() == "document":
        for f in nfm.get("fragments", []) or []:
            if str(f).strip() not in stems:
                out.append(f"fragment `{f}` does not exist (E011)")
    return out


def check_version(target: Path, rel: str, if_version: str | None) -> None:
    """`if_version` is the `version` the caller read: if the file changed since, refuse the
    write instead of erasing someone else's work."""
    if if_version is None:
        return
    current = file_version(target)
    if current != str(if_version).strip():
        what = "was deleted" if current is None else f"is now at version {current}"
        raise ConflictError(
            f"CONFLICT: {rel!r} changed since you read it (you had {if_version}, it {what}). "
            f"Read it again, merge, and retry with the new version.")


def validation_error(violations: list[str]) -> ValueError:
    return ValueError("VALIDATION_ERROR: validation failed, nothing written:\n"
                      + "\n".join(f"  - {v}" for v in violations))
