"""#35: response caps with cursors, the lite profile, and the two-step destructive calls."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp import server, surface  # noqa: E402

EXAMPLE = ROOT / "example-vault" / "vault"


def _call(state, name, args):
    return json.loads(server._call_tool(name, args, state)["content"][0]["text"])


@pytest.fixture
def vault(tmp_path):
    dst = tmp_path / "v"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns(".mosaix"))
    return dst


def test_small_listing_is_unchanged_and_carries_summary_and_version(vault):
    state = server._ServerState(vault, writable=False)
    notes = _call(state, "list_notes", {})
    assert isinstance(notes, list) and len(notes) < surface.CAPS["list_notes"]["items"]
    assert all("summary" in n and n["version"] for n in notes)
    assert all("body" not in n for n in notes)


def test_cursor_walks_the_whole_listing(vault):
    state = server._ServerState(vault, writable=False)
    every = _call(state, "list_notes", {})
    seen, cursor = [], None
    while True:
        page = _call(state, "list_notes", {"limit": 7, **({"cursor": cursor} if cursor else {})})
        assert page["total"] == len(every) and page["returned"] <= 7
        seen += page["items"]
        cursor = page["next_cursor"]
        if not page["truncated"]:
            assert cursor is None
            break
    assert seen == every


def test_limit_is_clamped_and_bad_cursor_refused(vault):
    state = server._ServerState(vault, writable=False)
    page = _call(state, "list_notes", {"limit": 10**9})
    assert page["returned"] == page["total"] and not page["truncated"]
    with pytest.raises(server._ToolError, match="VALIDATION_ERROR"):
        _call(state, "list_notes", {"cursor": "abc"})


def test_search_default_cap_and_version(vault):
    state = server._ServerState(vault, writable=False)
    hits = _call(state, "search", {"query": "a"})
    items = hits["items"] if isinstance(hits, dict) else hits
    assert len(items) <= surface.CAPS["search"]["items"]
    assert all(h["version"] for h in items)


def test_read_note_text_is_capped_with_offset(vault):
    state = server._ServerState(vault, writable=False)
    full = _call(state, "read_note", {"path": "Home.md"})
    body = full["body"]
    assert "truncated" not in full
    first = _call(state, "read_note", {"path": "Home.md", "max_chars": 10})
    assert first["body"] == body[:10] and first["truncated"] and first["next_offset"] == 10
    rest = _call(state, "read_note", {"path": "Home.md", "offset": 10, "max_chars": 10**9})
    assert first["body"] + rest["body"] == body and rest["truncated"] is False


def test_tools_list_extends_schemas():
    defs = {t["name"]: t for t in surface.tool_definitions(server.TOOLS, "full", True)}
    assert "cursor" in defs["list_notes"]["inputSchema"]["properties"]
    assert "max_chars" in defs["read_note"]["inputSchema"]["properties"]
    assert "confirm" in defs["delete_note"]["inputSchema"]["properties"]
    assert "cursor" not in server.TOOLS[0]["inputSchema"].get("properties", {})  # originals untouched


def test_lite_profile_lists_and_allows_four_tools(vault):
    names = [t["name"] for t in surface.tool_definitions(server.TOOLS, "lite", True)]
    assert sorted(names) == sorted(surface.LITE_TOOLS)
    ro = [t["name"] for t in surface.tool_definitions(server.TOOLS, "lite", False)]
    assert "write_note" not in ro
    state = server._ServerState(vault, writable=False, profile="lite")
    assert _call(state, "search", {"query": "Home"})
    with pytest.raises(server._ToolError, match="PERMISSION_DENIED"):
        _call(state, "list_notes", {})


def test_profile_from_args_and_env(monkeypatch):
    monkeypatch.delenv("MOSAIX_MCP_PROFILE", raising=False)
    assert surface.profile_from([]) == "full"
    assert surface.profile_from(["--profile", "lite"]) == "lite"
    assert surface.profile_from(["--profile=LITE"]) == "lite"
    monkeypatch.setenv("MOSAIX_MCP_PROFILE", "lite")
    assert surface.profile_from([]) == "lite"
    with pytest.raises(ValueError):
        surface.profile_from(["--profile", "huge"])


def _lonely_note(vault):
    (vault / "Scratch.md").write_text(
        "---\ntitle: Scratch\ntype: note\nsummary: A scratch note that nothing links to at all.\n---\n\nx\n",
        encoding="utf-8")


def test_delete_needs_confirmation(vault):
    _lonely_note(vault)
    state = server._ServerState(vault, writable=True)
    preview = _call(state, "delete_note", {"path": "Scratch.md"})
    assert preview["dry_run"] and preview["confirm_token"] and (vault / "Scratch.md").exists()
    with pytest.raises(server._ToolError, match="CONFLICT"):
        _call(state, "delete_note", {"path": "Scratch.md", "confirm": "0" * 16})
    assert (vault / "Scratch.md").exists()
    done = _call(state, "delete_note", {"path": "Scratch.md", "confirm": preview["confirm_token"]})
    assert not done.get("dry_run") and not (vault / "Scratch.md").exists()


def test_stale_token_is_refused(vault):
    _lonely_note(vault)
    state = server._ServerState(vault, writable=True)
    token = _call(state, "move_note", {"from": "Scratch.md", "to": "Moved.md"})["confirm_token"]
    (vault / "Linker.md").write_text(
        "---\ntitle: Linker\ntype: note\nsummary: A note that now links to the scratch note.\n---\n\n[[Scratch]]\n",
        encoding="utf-8")
    state = server._ServerState(vault, writable=True)   # a fresh index sees the new link
    with pytest.raises(server._ToolError, match="CONFLICT"):
        _call(state, "move_note", {"from": "Scratch.md", "to": "Moved.md", "confirm": token})
    assert (vault / "Scratch.md").exists()


def test_confirm_true_runs_at_once(vault):
    _lonely_note(vault)
    state = server._ServerState(vault, writable=True)
    out = _call(state, "move_note", {"from": "Scratch.md", "to": "Moved.md", "confirm": True})
    assert (vault / "Moved.md").exists() and not (vault / "Scratch.md").exists()
    assert out["to"] == "Moved.md"
