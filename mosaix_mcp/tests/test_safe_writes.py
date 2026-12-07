"""Safe writes: the MCP server enforces the database guarantees of the spec at write time.

- validation before writing: a duplicate `id` (E020) or a link to a note that does not exist
  (E006, E008, E009) is refused, and nothing reaches the disk;
- atomic writes: a note is replaced through a temporary file and a rename, never left half written;
- concurrency: `if_version` (from read_note) turns a lost update into a CONFLICT, and a vault-wide
  lock keeps two server processes from interleaving their writes;
- all or nothing: `move_note` and an R7 `write_note` either change every file or none, also when
  the process dies half way (the journal is replayed at the next start).
"""
import json
import multiprocessing
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp import safe_io, server  # noqa: E402
from mosaix_mcp.vault import VaultIndex, new_ulid, parse_frontmatter  # noqa: E402

EDGE = ROOT / "tests" / "conformance" / "edge-cases"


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


# ── validation before writing ──────────────────────────────────────────────

def test_duplicate_id_is_refused_and_nothing_is_written(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    v = VaultIndex(vault)
    with pytest.raises(ValueError, match=r"(?s)VALIDATION_ERROR.*duplicate `id` 01000000000000000000002003.*Plain.md"):
        v.write_note("New.md", _new_fm(id="01000000000000000000002003"), "\n# New\n")
    assert _snapshot(vault) == before


def test_new_version_keeps_its_id(tmp_path):
    # R7: same path, same id, the old copy becomes superseded: not a duplicate
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    fm = _fm(vault, "Plain.md")
    r = v.write_note("Plain.md", fm, "\n# Plain v2\n")
    assert r["superseded"] == "Plain_superseded.md"
    assert VaultIndex(vault).check()["conformant"]


def test_links_to_missing_notes_are_refused(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    v = VaultIndex(vault)
    with pytest.raises(ValueError) as exc:
        v.write_note("New.md", _new_fm(links=["Home", "Ghost", new_ulid()]),
                     "\n# New\n\nSee [[Nowhere|there]] and [[Home]] and ![[image.png]].\n")
    msg = str(exc.value)
    assert msg.startswith("VALIDATION_ERROR")
    assert "`Ghost` does not exist (E009)" in msg
    assert "(E008)" in msg
    assert "[[Nowhere]] (E006)" in msg
    assert "Home" not in msg.split("E006")[-1]  # existing targets and assets pass
    assert _snapshot(vault) == before


def test_links_by_id_and_self_link_resolve(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    r = v.write_note("New.md", _new_fm(links=["Home", "01000000000000000000002003"]),
                     "\n# New\n\nSee [[New]] and [[Home]].\n")
    assert r["created"]


def test_allow_unresolved_links_for_drafts_but_never_a_duplicate_id(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    v.write_note("A.md", _new_fm(title="A", links=["B"]), "\n[[B]]\n", allow_unresolved_links=True)
    assert (vault / "A.md").exists()
    with pytest.raises(ValueError, match="E020"):
        v.write_note("B.md", _new_fm(title="B", id="01000000000000000000002003"), "\n# B\n",
                     allow_unresolved_links=True)


def test_document_fragments_must_exist(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    with pytest.raises(ValueError, match=r"fragment `Missing` does not exist \(E011\)"):
        v.write_note("Doc.md", _new_fm(type="document", fragments=["Plain", "Missing"]), "\n# Doc\n")


def test_path_outside_the_vault_is_refused(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    for bad in ("../escape.md", "a/../../escape.md", ".mosaix/x.md"):
        with pytest.raises(ValueError, match="VALIDATION_ERROR"):
            v.write_note(bad, _new_fm(), "\n# x\n")
    with pytest.raises(ValueError, match="VALIDATION_ERROR"):
        v.move_note("Plain", "../escape.md")
    assert not (tmp_path / "escape.md").exists()


# ── atomic writes ───────────────────────────────────────────────────────────

def test_atomic_write_leaves_the_old_file_when_it_fails(tmp_path, monkeypatch):
    target = tmp_path / "n.md"
    target.write_text("old", encoding="utf-8")

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(safe_io.os, "replace", boom)
    with pytest.raises(OSError):
        safe_io.atomic_write(target, "new")
    assert target.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["n.md"]   # no temporary file left behind


def test_r7_write_is_all_or_nothing(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    v = VaultIndex(vault)
    with pytest.raises(OSError, match="simulated"):
        # the superseded copy is written, then the new version fails
        v.write_note("Plain.md", _fm(vault, "Plain.md"), "\n# Plain v2\n", _fail_after=1)
    assert _snapshot(vault) == before
    assert not (vault / ".mosaix" / "journal.json").exists()


# ── concurrency ─────────────────────────────────────────────────────────────

def test_if_version_detects_a_lost_update(tmp_path):
    vault = _vault(tmp_path)
    a, b = VaultIndex(vault), VaultIndex(vault)      # two agents, two server processes
    ra, rb = a.read_note("Plain"), b.read_note("Plain")
    assert ra["version"] == rb["version"]
    a.write_note("Plain.md", ra["frontmatter"], "\n# Plain by A\n", supersede=False, if_version=ra["version"])
    with pytest.raises(safe_io.ConflictError, match=r"^CONFLICT: 'Plain.md' changed since you read it"):
        b.write_note("Plain.md", rb["frontmatter"], "\n# Plain by B\n", supersede=False, if_version=rb["version"])
    assert "Plain by A" in (vault / "Plain.md").read_text(encoding="utf-8")
    # B reads again and gets the fresh text and version, then its write goes through
    rb2 = b.read_note("Plain")
    assert "Plain by A" in rb2["body"] and rb2["version"] != rb["version"]
    b.write_note("Plain.md", rb2["frontmatter"], "\n# Plain by B\n", supersede=False, if_version=rb2["version"])


def test_if_version_on_move_delete_and_dossier(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    stale = "0" * 16
    with pytest.raises(safe_io.ConflictError):
        v.move_note("Question", "Moved.md", if_version=stale)
    with pytest.raises(safe_io.ConflictError):
        v.delete_note("Question", force=True, if_version=stale)
    with pytest.raises(safe_io.ConflictError):
        v.update_dossier("Dossier", add=["Current"], if_version=stale)
    assert (vault / "Question.md").exists()
    good = v.read_note("Question")["version"]
    assert v.move_note("Question", "Moved.md", if_version=good)["to"] == "Moved.md"


def _hold_lock(vault, ready, release):
    with safe_io.VaultLock(Path(vault)):
        ready.set()
        release.wait(10)


def test_vault_lock_blocks_another_process(tmp_path):
    vault = _vault(tmp_path)
    ctx = multiprocessing.get_context("spawn" if sys.platform == "win32" else "fork")
    ready, release = ctx.Event(), ctx.Event()
    proc = ctx.Process(target=_hold_lock, args=(str(vault), ready, release))
    proc.start()
    try:
        assert ready.wait(10)
        v = VaultIndex(vault)
        v._lock.timeout = 0.2
        with pytest.raises(safe_io.ConflictError, match="CONFLICT: the vault is locked"):
            v.write_note("New.md", _new_fm(), "\n# New\n")
        assert not (vault / "New.md").exists()
    finally:
        release.set()
        proc.join(10)
    v.write_note("New.md", _new_fm(), "\n# New\n")   # lock released: the write goes through


# ── move_note: all or nothing ───────────────────────────────────────────────

def test_move_rewrites_links_and_stays_conformant(tmp_path):
    vault = _vault(tmp_path)
    v = VaultIndex(vault)
    r = v.move_note("Plain", "sub/Renamed.md")
    assert r["to"] == "sub/Renamed.md" and r["updated_refs"] >= 2
    home = (vault / "Home.md").read_text(encoding="utf-8")
    assert "[[Renamed]]" in home and "[[Plain]]" not in home
    assert "Renamed" in _fm(vault, "Home.md")["links"]
    dossier = _fm(vault, "_dossier/topic/Dossier.md")        # fragments and members follow the note
    assert "Plain" not in str(dossier) and "Renamed" in dossier["fragments"]
    assert not (vault / "Plain.md").exists()
    assert VaultIndex(vault).check()["conformant"], VaultIndex(vault).check()["errors"]


def test_move_keeps_untouched_frontmatter_verbatim(tmp_path):
    vault = _vault(tmp_path)
    q = vault / "Question.md"
    q.write_text(q.read_text(encoding="utf-8").replace("# Question", "# Question\n\nSee [[Plain]]."),
                 encoding="utf-8")
    before_fm = q.read_text(encoding="utf-8").split("\n---", 1)[0]
    VaultIndex(vault).move_note("Plain", "Renamed.md")
    after = q.read_text(encoding="utf-8")
    assert after.split("\n---", 1)[0] == before_fm and "[[Renamed]]" in after


@pytest.mark.parametrize("fail_after", [0, 1, 2, 3])
def test_move_failing_half_way_restores_every_file(tmp_path, fail_after):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    v = VaultIndex(vault)
    with pytest.raises(OSError, match="simulated"):
        v.move_note("Plain", "Renamed.md", _fail_after=fail_after)
    assert _snapshot(vault) == before
    assert v.read_note("Plain")["path"] == "Plain.md"


def test_move_refuses_a_stem_that_would_become_ambiguous(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    with pytest.raises(ValueError, match="already named 'Home'"):
        VaultIndex(vault).move_note("Plain", "sub/Home.md")
    assert _snapshot(vault) == before


def test_crash_half_way_is_undone_at_next_start(tmp_path, monkeypatch):
    """The process dies after moving the note but before rewriting the links: the journal
    written before the first step puts every file back when the vault is opened again."""
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    monkeypatch.setattr(safe_io.Transaction, "_simulate_crash", True)
    with pytest.raises(OSError, match="simulated"):
        VaultIndex(vault).move_note("Plain", "Renamed.md", _fail_after=2)
    journal = vault / ".mosaix" / "journal.json"
    assert journal.exists() and _snapshot(vault) != before     # half done, journal on disk
    v2 = VaultIndex(vault)
    assert v2.recovered and not journal.exists()
    assert _snapshot(vault) == before
    assert v2.read_note("Plain")["path"] == "Plain.md"


def test_another_writer_recovers_a_crashed_transaction(tmp_path):
    vault = _vault(tmp_path)
    before = _snapshot(vault)
    v = VaultIndex(vault)
    # simulate a crashed writer: journal saved, then the note was half changed
    safe_io.state_dir(vault)
    import base64
    (vault / ".mosaix" / "journal.json").write_text(json.dumps({"files": {
        "Plain.md": base64.b64encode((vault / "Plain.md").read_bytes()).decode(),
        "Ghost.md": None}}), encoding="utf-8")
    (vault / "Plain.md").write_text("half", encoding="utf-8")
    (vault / "Ghost.md").write_text("half", encoding="utf-8")
    v.write_note("New.md", _new_fm(), "\n# New\n")
    after = _snapshot(vault)
    after.pop("New.md")
    assert after == before


# ── through the MCP surface ────────────────────────────────────────────────

def test_server_errors_carry_the_tokens(tmp_path):
    vault = _vault(tmp_path)
    state = server._ServerState(vault, writable=True)
    with pytest.raises(server._ToolError, match="^VALIDATION_ERROR"):
        server._call_tool("write_note", {"path": "New.md", "body": "\n[[Ghost]]\n",
                                         "frontmatter": _new_fm()}, state)
    with pytest.raises(server._ToolError, match="^CONFLICT"):
        server._call_tool("write_note", {"path": "Plain.md", "body": "\nx\n", "if_version": "0" * 16,
                                         "frontmatter": _fm(vault, "Plain.md")}, state)
    read = json.loads(server._call_tool("read_note", {"path": "Plain"}, state)["content"][0]["text"])
    out = json.loads(server._call_tool("write_note", {
        "path": "Plain.md", "body": "\n# Plain v2\n", "if_version": read["version"],
        "frontmatter": read["frontmatter"]}, state)["content"][0]["text"])
    assert out["superseded"] and out["version"] == safe_io.file_version(vault / "Plain.md")
    names = {t["name"]: t for t in server.TOOLS} if hasattr(server, "TOOLS") else {}
    if names:
        assert "if_version" in names["write_note"]["inputSchema"]["properties"]


def test_read_only_server_refuses_update_dossier(tmp_path):
    vault = _vault(tmp_path)
    state = server._ServerState(vault, writable=False)
    with pytest.raises(server._ToolError, match="read-only"):
        server._call_tool("update_dossier", {"path": "Dossier", "add": ["Current"]}, state)
