"""RFC 0002: the MCP query tools use the library's engine (found in the sibling mosaix-py/src)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp import server  # noqa: E402

VAULT = ROOT / "tests" / "query" / "vault"


def _call(name, args):
    state = server._ServerState(VAULT, writable=False)
    return json.loads(server._call_tool(name, args, state)["content"][0]["text"])


def test_query_filter_and_one_line_agree():
    a = _call("query", {"filter": {"types": ["decision"], "where": {"status": {"!=": "sourced"}}}})
    b = _call("query", {"q": "type:decision -status:sourced"})
    assert a == b == {"total": 1, "returned": 1,
                      "rows": [{"path": "decisioni/Prezzo valvola 2026.md", "title": "Prezzo valvola 2026"}]}


def test_query_returns_rows_never_bodies():
    r = _call("query", {"q": "type:decision", "fields": ["body", "summary"], "limit": 1})
    assert r["total"] == 2 and r["returned"] == 1
    assert "body" not in r["rows"][0] and "summary" in r["rows"][0]


def test_triples_and_entities():
    assert _call("triples", {"type": "fornisce"})[0]["to"] == "Northline Foods"
    assert any(e["name"] == "Acme Valves" for e in _call("entities", {"type": "company"}))


def test_bad_query_is_a_validation_error():
    with pytest.raises(server._ToolError, match="VALIDATION_ERROR"):
        _call("query", {"filter": {"typo": 1}})
