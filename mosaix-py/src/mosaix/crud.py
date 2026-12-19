"""CRUD operations for Mosaix notes — stdlib only.

Writes are safe, like the reference MCP server's (#27): they hold the vault lock, check the
note against the rest of the vault before touching the disk (no duplicate `id`, no link to a
note that does not exist), write atomically, and take `if_version` to refuse a lost update.
"""
from __future__ import annotations

import secrets
import time
from pathlib import Path
from typing import Any

from ._yaml import parse_frontmatter
from . import _audit
from .safe_io import Transaction, VaultLock, atomic_write, recover, version_of
from .vault_writes import (NoteRef, check_version, find_vault_root, graph_violations, link_stems, scan,
                           validation_error)

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def generate_id() -> str:
    """Generate a ULID: 48-bit ms timestamp + 80-bit random, Crockford Base32.

    Public API — used by vault-mcp and any consumer that needs a Mosaix-format
    note identifier.
    """
    ts = int(time.time() * 1000) & 0xFFFFFFFFFFFF  # 48 bits
    rand = secrets.randbits(80)
    chars = [_CROCKFORD[(ts >> s) & 0x1F] for s in range(45, -1, -5)]
    chars += [_CROCKFORD[(rand >> s) & 0x1F] for s in range(75, -1, -5)]
    return "".join(chars)


# backward compat alias — internal callers still reference this name
_generate_ulid = generate_id


def _root_and_rel(path: Path, vault: Path | str | None) -> tuple[Path, str]:
    root = Path(vault).resolve() if vault is not None else find_vault_root(path)
    try:
        rel = path.resolve().relative_to(root).as_posix()
    except ValueError:
        raise ValueError(f"{path} is outside the vault {root}") from None
    return root, rel


def create_note(path: Path | str, frontmatter: dict[str, Any], body: str = "", *,
                vault: Path | str | None = None, allow_unresolved_links: bool = False) -> Path:
    """Write a new Mosaix note. Auto-generates id (ULID) if absent. Raises FileExistsError if it already exists.

    The note is checked against the vault first, and nothing is written if it would break it:
    a duplicate `id` (E020), a `links` entry, wikilink or fragment that resolves to no note
    (E006, E008, E009, E011) raise `ValueError("VALIDATION_ERROR: ...")`.
    `allow_unresolved_links=True` lets a draft link notes not written yet; a duplicate `id` is
    always refused. `vault` is the vault root; by default it is found from `path`
    (`vault_writes.find_vault_root`)."""
    path = Path(path)
    root, rel = _root_and_rel(path, vault)
    fm = dict(frontmatter)
    if not fm.get("id"):
        fm["id"] = _generate_ulid()
    text = f"---\n{_serialise_frontmatter(fm)}---\n{body}"
    with VaultLock(root):
        recover(root)
        if path.exists():
            raise FileExistsError(path)
        violations = graph_violations(rel, fm, body, scan(root), check_links=not allow_unresolved_links,
                                      extra_stems=link_stems(root))
        if violations:
            raise validation_error(violations)
        atomic_write(path, text)
    return path


def update_frontmatter(path: Path | str, changes: dict[str, Any], *, if_version: str | None = None,
                       vault: Path | str | None = None, allow_unresolved_links: bool = False) -> str:
    """Rewrite only the frontmatter of a note, leaving the body byte-identical. Returns the new `version`.

    `if_version` is the version the caller read (`safe_io.file_version`): if the file changed
    since, `ConflictError` ("CONFLICT: ...") and nothing is written. A change that would add a
    vault-level error (duplicate `id`, unresolved link or fragment) raises
    `ValueError("VALIDATION_ERROR: ...")`; problems the note already had do not block it."""
    path = Path(path)
    root, rel = _root_and_rel(path, vault)
    with VaultLock(root):
        recover(root)
        check_version(path, rel, if_version)
        text = path.read_text(encoding="utf-8")
        fm_raw, body = parse_frontmatter(text)
        if fm_raw is None:
            raise ValueError(f"{path}: note has no frontmatter")
        before = dict(fm_raw)
        fm_raw.update(changes)
        notes, extra, check = scan(root), link_stems(root), not allow_unresolved_links
        had = set(graph_violations(rel, before, body, notes, check_links=check, extra_stems=extra))
        new = [v for v in graph_violations(rel, fm_raw, body, notes, check_links=check, extra_stems=extra)
               if v not in had]
        if new:
            raise validation_error(new)
        # body from parse_frontmatter already starts with \n (the separator after ---)
        out = f"---\n{_serialise_frontmatter(fm_raw)}---{body}"
        atomic_write(path, out)
    return version_of(out.encode("utf-8"))


def stable_id(namespace: str, key: str) -> str:
    """A ULID-shaped `id` that is the same every time for the same `namespace` and `key`.

    An import that runs again must give a record the note id it had, or every link by id breaks.
    A ULID is 48 bits of time and 80 random bits; here the 80 bits are the start of
    sha256(namespace, key) and the time part is a constant (2026-01-01T00:00:00Z), so the value
    has the syntax the checker asks for (26 Crockford Base32 characters, E019) and is stable.
    It does not say when the note was made: `updated` does."""
    import hashlib
    digest = hashlib.sha256(f"{namespace}\x1f{key}".encode("utf-8")).digest()
    ts = 1767225600000 & 0xFFFFFFFFFFFF
    rand = int.from_bytes(digest[:10], "big")
    chars = [_CROCKFORD[(ts >> s) & 0x1F] for s in range(45, -1, -5)]
    chars += [_CROCKFORD[(rand >> s) & 0x1F] for s in range(75, -1, -5)]
    return "".join(chars)


def write_batch(vault: Path | str, files: dict[str, str], *, if_versions: dict[str, str | None] | None = None,
                allow_unresolved_links: bool = False) -> dict[str, str]:
    """Write several notes together or none: `files` maps a vault-relative path to the note's
    full text (frontmatter and body). Returns each path's new `version`.

    One lock, one scan of the vault, one journalled transaction. Every note is checked against
    the vault as it will be after the batch (so notes of the batch can link each other): a
    duplicate `id` (E020) or an unresolved link or fragment (E006, E008, E009, E011) raises
    `ValueError("VALIDATION_ERROR: ...")` naming the note, and nothing is written. An existing
    file is replaced in place. `if_versions` gives, per path, the version the caller read:
    a file changed since raises `ConflictError`, and nothing is written."""
    root = Path(vault).resolve()
    parsed: dict[str, tuple[dict, str]] = {}
    for rel, text in files.items():
        if Path(rel).is_absolute() or ".." in Path(rel).parts or ".mosaix" in Path(rel).parts:
            raise ValueError(f"VALIDATION_ERROR: {rel!r} is not a path inside the vault")
        fm, body = _audit.parse_frontmatter(text)
        if fm is None:
            raise ValueError(f"VALIDATION_ERROR: {rel}: note has no frontmatter")
        parsed[rel] = (_audit.normalise(dict(fm)), body)
    with VaultLock(root):
        recover(root)
        for rel, seen in (if_versions or {}).items():
            check_version(root / rel, rel, seen)
        others = [n for n in scan(root) if n.rel not in parsed]
        notes = others + [NoteRef(rel, Path(rel).stem, fm) for rel, (fm, _) in parsed.items()]
        extra = link_stems(root)
        violations = []
        for rel, (fm, body) in parsed.items():
            violations += [f"{rel}: {v}" for v in graph_violations(
                rel, fm, body, notes, check_links=not allow_unresolved_links, extra_stems=extra)]
        if violations:
            raise validation_error(violations)
        txn = Transaction(root)
        for rel, text in files.items():
            txn.write(root / rel, text)
        txn.commit()
    return {rel: version_of(text.encode("utf-8")) for rel, text in files.items()}


def delete_note(path: Path | str) -> None:  # noqa: ARG001
    raise NotImplementedError("Use supersede, don't delete (R7)")


# ---------- internal serialiser ----------

def _serialise_frontmatter(fm: dict[str, Any]) -> str:
    lines = []
    for k, v in fm.items():
        if isinstance(v, list):
            if not v:
                lines.append(f"{k}:")
            else:
                lines.append(f"{k}:")
                for item in v:
                    if isinstance(item, dict):
                        pairs = ", ".join(f"{ik}: {iv}" for ik, iv in item.items())
                        lines.append(f"  - {{{pairs}}}")
                    else:
                        lines.append(f"  - {item}")
        elif v is None:
            lines.append(f"{k}:")
        else:
            sv = str(v)
            if any(c in sv for c in (':', '#', '[', ']', '{', '}')):
                sv = f'"{sv}"'
            lines.append(f"{k}: {sv}")
    return "\n".join(lines) + "\n"
