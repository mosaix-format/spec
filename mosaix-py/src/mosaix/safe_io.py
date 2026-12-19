"""Safe writes: atomic files, a vault-wide lock, and a journal that undoes a multi-file change
left half done. Used by `mosaix.crud` and by the reference MCP server (#27: one implementation).

Standard library only. Everything a writer keeps for itself lives in `<vault>/.mosaix/`
(the same folder as the query index, ignored by git):

- `write.lock`: held while a write runs, so two writers (two agents, or the library and the
  server, on one vault) never interleave their changes. The lock is reentrant inside one process.
- `journal.json`: written before a change that touches more than one file (`move_note`,
  `write_note` with R7). It holds the original bytes of every file the change touches. If
  the process dies half way, the next writer (or the next `VaultIndex`) finds the journal and
  puts every file back as it was, so a change is all or nothing.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

STATE_DIR = ".mosaix"
LOCK_FILE = "write.lock"
JOURNAL_FILE = "journal.json"
LOCK_TIMEOUT = float(os.environ.get("MOSAIX_LOCK_TIMEOUT", "10"))


class ConflictError(ValueError):
    """A write lost a race: the note changed since the caller read it, or the vault is locked.
    The message starts with `CONFLICT:` (MCP-TOOL-SURFACE error vocabulary)."""


def version_of(data: bytes) -> str:
    """The version token of a file: the first 16 hex chars of the sha256 of its bytes."""
    return hashlib.sha256(data).hexdigest()[:16]


def file_version(path: Path) -> str | None:
    """The version token of a file on disk, None if it does not exist."""
    try:
        return version_of(path.read_bytes())
    except FileNotFoundError:
        return None


def _fsync_dir(directory: Path) -> None:
    if os.name != "posix":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


REPLACE_RETRIES = 8          # about 1.3 s in all
RETRY_REPLACE = os.name == "nt"
REPLACE_FIRST_WAIT = 0.005


def _replace(tmp: str, path: Path) -> None:
    """`os.replace`, retried on Windows when another process holds the target for a moment.

    On Windows a rename over a file fails with PermissionError (access denied, or a sharing
    violation) while an antivirus scanner, a search indexer or a sync client has the target
    open. The hold lasts milliseconds. Without the retry a write, a rollback or a crash recovery
    could fail at random (seen once in 30 runs of the recovery tests, 2026-12-19). POSIX renames
    do not have this failure, so there the first error is raised as it is."""
    wait = REPLACE_FIRST_WAIT
    for attempt in range(REPLACE_RETRIES + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if not RETRY_REPLACE or attempt == REPLACE_RETRIES:
                raise
            time.sleep(wait)
            wait *= 2


def atomic_write(path: Path, data: str | bytes) -> None:
    """Write a file so that a reader sees the old content or the new one, never a half file:
    write a temporary file in the same folder, flush it to disk, then rename it over the target.
    The temporary name starts with `.` and does not end in `.md`, so no vault reader sees it."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _fsync_dir(path.parent)


def state_dir(root: Path) -> Path:
    d = root / STATE_DIR
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        with contextlib.suppress(OSError):
            gi.write_text("# Mosaix server state and index cache\n*\n", encoding="utf-8")
    return d


class VaultLock:
    """An exclusive, inter-process lock on a vault, reentrant inside the process that holds it."""

    def __init__(self, root: Path, timeout: float | None = None) -> None:
        self.root = root
        self.timeout = LOCK_TIMEOUT if timeout is None else timeout
        self._fh = None
        self._depth = 0

    def _try_lock(self, fh) -> bool:
        if os.name == "nt":
            import msvcrt
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False
        import fcntl
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(self, fh) -> None:
        if os.name == "nt":
            import msvcrt
            with contextlib.suppress(OSError):
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            with contextlib.suppress(OSError):
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def __enter__(self) -> "VaultLock":
        if self._depth:
            self._depth += 1
            return self
        fh = open(state_dir(self.root) / LOCK_FILE, "a+b")
        deadline = time.monotonic() + self.timeout
        while not self._try_lock(fh):
            if time.monotonic() >= deadline:
                fh.close()
                raise ConflictError(
                    f"CONFLICT: the vault is locked by another writer for more than {self.timeout:g}s; "
                    f"retry later")
            time.sleep(0.05)
        self._fh = fh
        self._depth = 1
        return self

    def __exit__(self, *exc) -> None:
        self._depth -= 1
        if self._depth == 0 and self._fh is not None:
            self._unlock(self._fh)
            self._fh.close()
            self._fh = None


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def recover(root: Path) -> list[str]:
    """Undo a change that a crashed writer left half done. Returns the files put back.
    Call it while holding the vault lock."""
    j = root / STATE_DIR / JOURNAL_FILE
    if not j.exists():
        return []
    try:
        entries = json.loads(j.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        # a journal is written atomically, so a torn one means the change never started
        j.unlink(missing_ok=True)
        return []
    restored = []
    for rel, original in entries.items():
        p = root / rel
        if original is None:
            p.unlink(missing_ok=True)
        else:
            atomic_write(p, base64.b64decode(original))
        restored.append(rel)
    j.unlink(missing_ok=True)
    _fsync_dir(j.parent)
    return restored


class Transaction:
    """A set of file writes and deletes applied all together or not at all.

    Stage changes with `write` and `delete`, then `commit`. Before touching any file, commit
    saves the original bytes of every file in a journal; if a step fails, it puts them back and
    raises; if the process dies, `recover` puts them back at the next start. Call it while
    holding the vault lock."""

    # for tests: a failure injected with `_fail_after` behaves like the process dying there
    # (no rollback, journal left on disk), so that `recover` can be exercised
    _simulate_crash = False

    def __init__(self, root: Path) -> None:
        self.root = root
        self.changes: dict[Path, bytes | None] = {}

    def write(self, path: Path, data: str | bytes) -> None:
        self.changes[path] = data.encode("utf-8") if isinstance(data, str) else data

    def delete(self, path: Path) -> None:
        self.changes[path] = None

    def _restore(self, originals: dict[Path, bytes | None]) -> None:
        for p, original in originals.items():
            with contextlib.suppress(OSError):
                if original is None:
                    p.unlink(missing_ok=True)
                else:
                    atomic_write(p, original)

    def commit(self, _fail_after: int | None = None) -> None:
        """Apply the staged changes. `_fail_after` is for tests: raise after that many steps."""
        if not self.changes:
            return
        originals: dict[Path, bytes | None] = {}
        for p in self.changes:
            try:
                originals[p] = p.read_bytes()
            except FileNotFoundError:
                originals[p] = None
        journal = state_dir(self.root) / JOURNAL_FILE
        single = len(self.changes) == 1
        if not single:   # one atomic replace or unlink needs no journal
            atomic_write(journal, json.dumps({"files": {
                _rel(self.root, p): (None if o is None else base64.b64encode(o).decode("ascii"))
                for p, o in originals.items()}}))
        try:
            for step, (p, data) in enumerate(self.changes.items()):
                if _fail_after is not None and step >= _fail_after:
                    raise OSError(f"simulated failure after {step} step(s)")
                if data is None:
                    p.unlink(missing_ok=True)
                else:
                    atomic_write(p, data)
        except BaseException:
            if self._simulate_crash:
                raise
            self._restore(originals)
            journal.unlink(missing_ok=True)
            raise
        if not single:
            journal.unlink(missing_ok=True)
            _fsync_dir(journal.parent)
