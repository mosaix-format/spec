"""#27: writing through the library keeps a vault conformant, like the MCP server.

The same cases as mosaix_mcp/tests/test_safe_writes.py, against `mosaix.crud`: a duplicate `id`
or a link to a missing note is refused and nothing is written; writes are atomic; `if_version`
turns a lost update into a CONFLICT; the vault lock is shared with any other writer; a
multi-file change left half done is undone before the next write.
"""
import multiprocessing
import shutil
from pathlib import Path

import pytest

from mosaix import crud, safe_io
from mosaix._audit import audit
from mosaix._yaml import parse_frontmatter

EDGE = Path(__file__).resolve().parents[2] / "tests" / "conformance" / "edge-cases"
pytestmark = pytest.mark.skipif(not EDGE.exists(), reason="outside the spec repository")


def _vault(tmp_path) -> Path:
    vault = tmp_path / "v"
    shutil.copytree(EDGE / "v2_clean", vault)
    return vault


def _snapshot(vault: Path) -> dict[str, bytes]:
    return {p.relative_to(vault).as_posix(): p.read_bytes()
            for p in sorted(vault.rglob("*")) if p.is_file() and ".mosaix" not in p.parts}


def _fm(vault: Path, rel: str) -> dict:
    return parse_frontmatter((vault / rel).read_text(encoding="utf-8"))[0]


def _new_fm(**extra) -> dict:
    fm = _fm(EDGE / "v2_clean", "Plain.md")
    fm.pop("id")
    fm["title"] = "New"
    fm.update(extra)
    return fm


def _conformant(vault: Path) -> bool:
    return not [f for f in audit(vault)["findings"] if f["severity"] == "error"]


# ── validation before writing ──────────────────────────────────────────────

def test_duplicate_id_is_refused_and_nothing_is_written(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    taken = _fm(vault, "Plain.md")["id"]
    with pytest.raises(ValueError, match=r"(?s)VALIDATION_ERROR.*duplicate `id`.*Plain\.md \(E020\)"):
        crud.create_note(vault / "New.md", _new_fm(id=taken), "body\n", vault=vault)
    assert _snapshot(vault) == before


def test_duplicate_id_through_update_frontmatter(tmp_path):
    vault = _vault(tmp_path)
    taken = _fm(vault, "Plain.md")["id"]
    before = _snapshot(vault)
    with pytest.raises(ValueError, match="E020"):
        crud.update_frontmatter(vault / "Question.md", {"id": taken}, vault=vault)
    assert _snapshot(vault) == before


@pytest.mark.parametrize("fm_extra, body, code", [
    ({"links": ["Nowhere"]}, "b\n", "E009"),
    ({"links": ["01ZZZZZZZZZZZZZZZZZZZZZZZZ"]}, "b\n", "E008"),
    ({}, "see [[Nowhere]]\n", "E006"),
    ({"type": "document", "fragments": ["Nowhere"]}, "b\n", "E011"),
])
def test_links_to_missing_notes_are_refused(tmp_path, fm_extra, body, code):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    with pytest.raises(ValueError, match=code):
        crud.create_note(vault / "New.md", _new_fm(**fm_extra), body, vault=vault)
    assert _snapshot(vault) == before


def test_links_by_id_by_name_and_to_excluded_folders_resolve(tmp_path):
    vault = _vault(tmp_path)
    (vault / "_inbox").mkdir()
    (vault / "_inbox" / "Draft.md").write_text("---\ntitle: Draft\n---\n", encoding="utf-8")
    pid = _fm(vault, "Plain.md")["id"]
    crud.create_note(vault / "New.md", _new_fm(links=[pid, "Plain"]), "see [[Plain]] and [[Draft]]\n", vault=vault)
    assert (vault / "New.md").exists()


def test_allow_unresolved_links_for_drafts_but_never_a_duplicate_id(tmp_path):
    vault = _vault(tmp_path)
    crud.create_note(vault / "Draft.md", _new_fm(links=["Later"]), "[[Later]]\n", vault=vault,
                     allow_unresolved_links=True)
    with pytest.raises(ValueError, match="E020"):
        crud.create_note(vault / "Other.md", _new_fm(id=_fm(vault, "Plain.md")["id"]), "b\n", vault=vault,
                         allow_unresolved_links=True)


def test_update_does_not_fail_on_a_problem_the_note_already_had(tmp_path):
    vault = _vault(tmp_path)
    p = vault / "Plain.md"
    p.write_text(p.read_text(encoding="utf-8") + "\nold [[Gone]]\n", encoding="utf-8")
    crud.update_frontmatter(p, {"keywords": ["a", "b", "c", "d", "e", "f"]}, vault=vault)
    with pytest.raises(ValueError, match="E009"):
        crud.update_frontmatter(p, {"links": ["Nowhere"]}, vault=vault)


def test_path_outside_the_vault_is_refused(tmp_path):
    vault = _vault(tmp_path)
    with pytest.raises(ValueError, match="outside the vault"):
        crud.create_note(tmp_path / "Elsewhere.md", _new_fm(), "b\n", vault=vault)


def test_vault_root_is_found_from_the_note_path(tmp_path):
    vault = _vault(tmp_path)
    (vault / "sub").mkdir()
    with pytest.raises(ValueError, match="E020"):   # the duplicate is in the root folder
        crud.create_note(vault / "sub" / "New.md", _new_fm(id=_fm(vault, "Plain.md")["id"]), "b\n")


def test_a_valid_write_keeps_the_vault_conformant(tmp_path):
    vault = _vault(tmp_path)
    assert _conformant(vault)
    v = crud.update_frontmatter(vault / "Plain.md", {"keywords": ["one", "two", "three", "four", "five", "six"]},
                                vault=vault)
    assert v == safe_io.file_version(vault / "Plain.md")
    assert _conformant(vault)


# ── atomic writes and if_version ───────────────────────────────────────────

def test_atomic_write_leaves_the_old_file_when_it_fails(tmp_path, monkeypatch):
    vault = _vault(tmp_path)
    before = _snapshot(vault)

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(safe_io.os, "replace", boom)
    with pytest.raises(OSError):
        crud.update_frontmatter(vault / "Plain.md", {"keywords": ["x", "y", "z", "w", "v", "u"]}, vault=vault)
    assert _snapshot(vault) == before
    assert not [p for p in (vault).iterdir() if p.name.endswith(".tmp")]


def test_if_version_detects_a_lost_update(tmp_path):
    vault = _vault(tmp_path)
    p = vault / "Plain.md"
    seen = safe_io.file_version(p)
    crud.update_frontmatter(p, {"keywords": ["a1", "b1", "c1", "d1", "e1", "f1"]}, vault=vault)  # someone else
    with pytest.raises(safe_io.ConflictError, match=r"^CONFLICT: 'Plain.md' changed since you read it"):
        crud.update_frontmatter(p, {"keywords": ["a2", "b2", "c2", "d2", "e2", "f2"]}, if_version=seen, vault=vault)
    new = crud.update_frontmatter(p, {"keywords": ["a2", "b2", "c2", "d2", "e2", "f2"]},
                                  if_version=safe_io.file_version(p), vault=vault)
    assert new == safe_io.file_version(p)


# ── lock and journal, shared with every writer ─────────────────────────────

def _hold_lock(vault: str, ready, release) -> None:
    with safe_io.VaultLock(Path(vault)):
        ready.set()
        release.wait(10)


def test_vault_lock_blocks_another_process(tmp_path, monkeypatch):
    vault = _vault(tmp_path)
    ctx = multiprocessing.get_context("spawn")
    ready, release = ctx.Event(), ctx.Event()
    proc = ctx.Process(target=_hold_lock, args=(str(vault), ready, release))
    proc.start()
    try:
        assert ready.wait(20)
        monkeypatch.setattr(safe_io, "LOCK_TIMEOUT", 0.3)
        with pytest.raises(safe_io.ConflictError, match="CONFLICT: the vault is locked"):
            with safe_io.VaultLock(vault, timeout=0.3):
                pass
    finally:
        release.set()
        proc.join(10)


def test_a_crashed_transaction_is_undone_before_the_next_write(tmp_path, monkeypatch):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    monkeypatch.setattr(safe_io.Transaction, "_simulate_crash", True)
    txn = safe_io.Transaction(vault)
    txn.write(vault / "Plain.md", "half\n")
    txn.write(vault / "Question.md", "half\n")
    with pytest.raises(OSError):
        txn.commit(_fail_after=1)
    assert (vault / "Plain.md").read_text(encoding="utf-8") == "half\n"
    crud.create_note(vault / "New.md", _new_fm(), "b\n", vault=vault)
    after = _snapshot(vault)
    after.pop("New.md")
    assert after == before


# ── a rename refused for a moment (Windows: scanner, indexer, sync client) ──

def _refuse(monkeypatch, times):
    """Make `os.replace` raise PermissionError `times` times, then work. No real waiting."""
    real, calls = safe_io.os.replace, []

    def replace(src, dst):
        calls.append(dst)
        if len(calls) <= times:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)
    monkeypatch.setattr(safe_io.os, "replace", replace)
    monkeypatch.setattr(safe_io.time, "sleep", lambda s: None)
    return calls


def test_a_rename_refused_for_a_moment_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_io, "RETRY_REPLACE", True)
    calls = _refuse(monkeypatch, 3)
    safe_io.atomic_write(tmp_path / "a.md", "x\n")
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "x\n" and len(calls) == 4
    assert [p.name for p in tmp_path.iterdir()] == ["a.md"]          # no temporary file left


def test_a_rename_refused_for_good_fails_and_leaves_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_io, "RETRY_REPLACE", True)
    calls = _refuse(monkeypatch, 10 ** 6)
    with pytest.raises(PermissionError):
        safe_io.atomic_write(tmp_path / "a.md", "x\n")
    assert len(calls) == safe_io.REPLACE_RETRIES + 1 and list(tmp_path.iterdir()) == []


def test_without_the_retry_the_first_refusal_is_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_io, "RETRY_REPLACE", False)
    calls = _refuse(monkeypatch, 1)
    with pytest.raises(PermissionError):
        safe_io.atomic_write(tmp_path / "a.md", "x\n")
    assert len(calls) == 1


def test_crash_recovery_survives_refused_renames(tmp_path, monkeypatch):
    """The flaky case made deterministic: every rename of the recovery is refused twice first."""
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    monkeypatch.setattr(safe_io.Transaction, "_simulate_crash", True)
    txn = safe_io.Transaction(vault)
    txn.write(vault / "Plain.md", "half\n")
    txn.write(vault / "Question.md", "half\n")
    with pytest.raises(OSError, match="simulated"):
        txn.commit(_fail_after=1)
    monkeypatch.setattr(safe_io, "RETRY_REPLACE", True)
    real, seen = safe_io.os.replace, {}

    def replace(src, dst):
        seen[str(dst)] = seen.get(str(dst), 0) + 1
        if seen[str(dst)] <= 2:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)
    monkeypatch.setattr(safe_io.os, "replace", replace)
    monkeypatch.setattr(safe_io.time, "sleep", lambda s: None)
    with safe_io.VaultLock(vault):
        assert safe_io.recover(vault) == ["Plain.md", "Question.md"]
    assert _snapshot(vault) == before
