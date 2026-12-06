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


def test_sql_only_with_allow_sql(tmp_path):
    import shutil
    dst = tmp_path / "v"
    shutil.copytree(VAULT, dst)
    closed = server._ServerState(dst, writable=False)
    assert "sql" not in [t["name"] for t in server._dispatch("tools/list", {}, closed)["tools"]]
    with pytest.raises(server._ToolError, match="PERMISSION_DENIED"):
        server._call_tool("sql", {"statement": "SELECT 1"}, closed)
    state = server._ServerState(dst, writable=False, allow_sql=True)
    assert "sql" in [t["name"] for t in server._dispatch("tools/list", {}, state)["tools"]]
    out = json.loads(server._call_tool("sql", {"statement": "SELECT count(*) AS n FROM notes WHERE superseded = 0"},
                                       state)["content"][0]["text"])
    assert out["rows"] == [{"n": 6}]
    with pytest.raises(server._ToolError, match="VALIDATION_ERROR"):
        server._call_tool("sql", {"statement": "DELETE FROM notes"}, state)


def test_neighbours_tool():
    r = _call("neighbours", {"start": "Acme Valves", "via": ["relations"]})
    assert [x["name"] for x in r["results"]] == ["Northline Foods"]


def test_update_dossier_recompute(tmp_path):
    import shutil
    from mosaix_mcp.vault import VaultIndex, parse_frontmatter
    dst = tmp_path / "v"
    shutil.copytree(VAULT, dst)
    p = dst / "decisioni" / "Consegna diretta.md"
    p.write_text(p.read_text(encoding="utf-8").replace(
        "  - {name: Acme Valves, type: company}", "  - {name: Acme Valves, type: company}\n  - {name: Northline Foods, type: company}"),
        encoding="utf-8")
    dossier = dst / "_dossier" / "cliente" / "Cliente — Northline Foods.md"
    dossier.write_text(dossier.read_text(encoding="utf-8").replace(
        "links: [Northline Foods, Prezzo valvola 2026]", "esclusioni: [Prezzo valvola 2026]\nlinks: [Northline Foods, Prezzo valvola 2026]"),
        encoding="utf-8")
    r = VaultIndex(dst).update_dossier("Cliente — Northline Foods", recompute=True)
    fm, _ = parse_frontmatter(dossier.read_text(encoding="utf-8"))
    assert fm["members"] == ["Northline Foods", "Consegna diretta", "Prezzo valvola 2026"]   # path order
    assert fm["excluded"] == ["Prezzo valvola 2026"]               # a person's decision stays
    assert r["fragments"] == ["Northline Foods", "Consegna diretta"]
    with pytest.raises(ValueError):
        VaultIndex(dst).update_dossier("Cliente — Northline Foods", recompute=True, members=["Home"])
