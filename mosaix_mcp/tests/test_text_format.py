"""#60: format text on search, query and list_notes, view lite on read_note. JSON stays the default."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp import server, surface  # noqa: E402

VAULT = ROOT / "tests" / "query" / "vault"


def _text(name, args):
    state = server._ServerState(VAULT, writable=False)
    return server._call_tool(name, args, state)["content"][0]["text"]


def test_defaults_are_unchanged_json():
    for name, args in (("search", {"query": "valvola"}), ("query", {"q": "type:decision"}),
                       ("list_notes", {}), ("read_note", {"path": "Prezzo valvola 2026"})):
        assert json.loads(_text(name, args)) == json.loads(_text(name, {**args, "format": "json", "view": "full"}))


def test_query_text_is_one_line_per_row_with_field_names():
    out = _text("query", {"q": "type:decision", "fields": ["status"], "format": "text"})
    lines = out.splitlines()
    assert len(lines) == 2 and all(l.startswith("title ") and " · path " in l for l in lines)
    assert "status " in out and "{" not in out


def test_query_text_says_when_the_limit_cut_rows():
    out = _text("query", {"q": "type:decision", "limit": 1, "format": "text"})
    assert out.splitlines()[-1] == "1 of 2 shown; raise limit for more"


def test_query_text_with_no_rows():
    assert _text("query", {"q": "type:nothing", "format": "text"}).splitlines()[0] == "no notes match"


def test_search_text_drops_score_and_collapses_others_on_an_exact_name():
    out = _text("search", {"query": "Prezzo valvola 2026", "format": "text"})
    assert "score" not in out and "version" not in out
    first, *others = out.splitlines()
    assert first.startswith("title Prezzo valvola 2026 · path decisioni/Prezzo valvola 2026.md")
    assert all(" · " not in l for l in others)   # the other notes found: titles only


def test_list_notes_text_pages_with_a_cursor_line():
    out = _text("list_notes", {"format": "text", "limit": 2})
    lines = out.splitlines()
    assert len(lines) == 3 and lines[-1].endswith("more with cursor 2")


def test_read_note_lite_is_body_and_source_without_frontmatter():
    full = json.loads(_text("read_note", {"path": "Prezzo valvola 2026"}))
    lite = _text("read_note", {"path": "Prezzo valvola 2026", "view": "lite"})
    assert lite.startswith(full["body"].strip()[:40])
    assert "---" not in lite and len(lite) < len(json.dumps(full))


def test_read_note_lite_ends_with_the_version_a_write_takes(tmp_path):
    """A model can write after a lite read: the last line is the version `if_version` takes."""
    import shutil
    vault = tmp_path / "vault"
    shutil.copytree(VAULT, vault)
    state = server._ServerState(vault, writable=True)
    call = lambda name, args: server._call_tool(name, args, state)["content"][0]["text"]
    full = json.loads(call("read_note", {"path": "Prezzo valvola 2026"}))
    lite = call("read_note", {"path": "Prezzo valvola 2026", "view": "lite"})
    assert lite.splitlines()[-1] == f"version {full['version']}"
    cut = call("read_note", {"path": "Prezzo valvola 2026", "view": "lite", "max_chars": 10})
    assert cut.splitlines()[-1] == f"version {full['version']}"   # never lost to the cap
    version = lite.splitlines()[-1].split(" ", 1)[1]
    fm = dict(full["frontmatter"])
    out = json.loads(call("write_note", {"path": full["path"], "frontmatter": fm, "body": full["body"] + "\nOne more line.\n",
                                         "supersede": False, "if_version": version}))
    assert out.get("version") and out["version"] != version
    with pytest.raises(server._ToolError, match="CONFLICT"):
        call("write_note", {"path": full["path"], "frontmatter": fm, "body": full["body"],
                            "supersede": False, "if_version": version})


def test_read_note_lite_is_capped():
    lite = _text("read_note", {"path": "Prezzo valvola 2026", "view": "lite", "max_chars": 10})
    assert lite.splitlines()[0] and "more with offset 10" in lite


def test_bad_format_or_view_is_a_validation_error():
    with pytest.raises(server._ToolError, match="VALIDATION_ERROR"):
        _text("search", {"query": "x", "format": "xml"})
    with pytest.raises(server._ToolError, match="VALIDATION_ERROR"):
        _text("read_note", {"path": "Prezzo valvola 2026", "view": "short"})


def test_lite_profile_tools_offer_format_and_view():
    tools = {t["name"]: t for t in surface.tool_definitions(server.TOOLS, "lite", writable=True)}
    assert tools["search"]["inputSchema"]["properties"]["format"]["default"] == "json"
    assert tools["query"]["inputSchema"]["properties"]["format"]["default"] == "json"
    assert tools["read_note"]["inputSchema"]["properties"]["view"]["default"] == "full"


# ── zero-hit suggestions (additive) ─────────────────────────────────────────

def _content(name, args):
    state = server._ServerState(VAULT, writable=False)
    return server._call_tool(name, args, state)["content"]


def test_query_with_no_rows_says_what_to_try():
    out = json.loads(_text("query", {"q": "status:sourcd"}))
    assert out["total"] == 0 and out["rows"] == []
    assert "closest: sourced" in out["suggestions"][0]
    text = _text("query", {"q": "status:sourcd", "format": "text"})
    assert text.splitlines()[0] == "no notes match" and text.splitlines()[1].startswith("try: no note has status")


def test_query_with_rows_has_no_suggestions_key():
    assert "suggestions" not in json.loads(_text("query", {"q": "type:decision"}))


def test_search_with_no_hits_keeps_the_empty_list_and_adds_a_text_block():
    content = _content("search", {"query": "zzzqqxx valvolaa"})
    assert json.loads(content[0]["text"]) == []          # what a client parses is unchanged
    assert len(content) == 2 and content[1]["text"].startswith("No notes found. Try: ")
    assert len(_content("search", {"query": "valvola"})) == 1
    paged = json.loads(_content("search", {"query": "zzzqqxx valvolaa", "limit": 5})[0]["text"])
    assert paged["items"] == [] and paged["suggestions"]
    text = _text("search", {"query": "zzzqqxx valvolaa", "format": "text"})
    assert text.splitlines()[0] == "no notes found" and text.splitlines()[1].startswith("try: ")
