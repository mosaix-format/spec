"""`VaultIndex`: the vault as the server holds it in memory, and one name for everything the
server's vault code exports.

The class is assembled from mixins, one file per job:

- `notefile.py`: constants, the frontmatter parser and serialiser, ULIDs, per-note rules
- `checks.py`: incoming links, wikilink rewriting, the built-in check
- `_reads.py`: search, list_notes, compose, check
- `_dossiers.py`: list, read and update dossiers
- `_writes.py`: write_note (R7), move_note, delete_note, history
- this file: the index itself (scan, resolve, read_note)

Every name importable from `mosaix_mcp.vault` before the split still is."""
from __future__ import annotations

import hashlib
import math
import os
import re
from collections import defaultdict
from pathlib import Path

from .safe_io import ConflictError, Transaction, VaultLock, atomic_write, file_version, recover, version_of
from mosaix import vault_writes  # safe_io ran ensure_library(): the library is importable
from .notefile import *  # noqa: F401,F403  (the names this module always exported)
from .notefile import (  # noqa: F401
    _block_map, _canon_dossier, _flow, _indent, _names, _scalar, _split_flow, _validate_note,
)
from .checks import _check, _incoming, _reference_checker, _rewrite_wikilinks  # noqa: F401
from ._reads import ReadMixin
from ._dossiers import DossierMixin
from ._writes import WriteMixin


# ── VaultIndex ───────────────────────────────────────────────────────────────

class VaultIndex(ReadMixin, DossierMixin, WriteMixin):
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
