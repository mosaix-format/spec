"""Query engine (RFC 0002): the corpus in tests/query/cases.json, the one-line syntax and the API."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from mosaix import QueryError, Vault
from mosaix.query import parse

CORPUS = Path(__file__).resolve().parents[2] / "tests" / "query"
CASES = json.loads((CORPUS / "cases.json").read_text(encoding="utf-8"))
_vaults: dict[str, Vault] = {}


def _vault(rel: str) -> Vault:
    if rel not in _vaults:
        _vaults[rel] = Vault((CORPUS / rel).resolve())
    return _vaults[rel]


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["name"] for c in CASES["cases"]])
def test_filter(case):
    v = _vault(case["vault"])
    query = v.dossier_query(case["dossier"]) if "dossier" in case else case["filter"]
    assert sorted(r.path for r in v.records(query)) == sorted(case["expect"])


@pytest.mark.parametrize("case", [c for c in CASES["cases"] if "q" in c], ids=[c["name"] for c in CASES["cases"] if "q" in c])
def test_one_line_syntax_gives_the_same_set(case):
    v = _vault(case["vault"])
    assert sorted(r.path for r in v.records(case["q"])) == sorted(case["expect"])


@pytest.mark.parametrize("case", CASES["errors"], ids=[c["name"] for c in CASES["errors"]])
def test_invalid_queries_are_rejected(case):
    with pytest.raises(QueryError):
        _vault("vault").records(case["filter"])


def test_parse_compiles_to_the_json_filter():
    assert parse('type:decision entity:"Northline Foods" -status:sourced as_of>=2026-01-01 valve') == {
        "types": ["decision"], "entities": ["Northline Foods"],
        "where": {"status": {"!=": "sourced"}, "as_of": {">=": "2026-01-01"}}, "text": "valve"}
    assert parse("rel:A>owns>B rel:supplies") == {"relations": [{"from": "A", "type": "owns", "to": "B"}, {"type": "supplies"}]}
    assert parse("priority:alta priority:bassa") == {"where": {"priority": {"in": ["alta", "bassa"]}}}


def test_rows_fields_order_and_limit():
    v = _vault("vault")
    rows = v.query("type:decision", fields=["amount", "status"], order_by="-updated")
    assert [r["title"] for r in rows] == ["Prezzo valvola 2026", "Consegna diretta"]
    assert rows[0] == {"path": "decisioni/Prezzo valvola 2026.md", "title": "Prezzo valvola 2026",
                       "amount": "120", "status": "to-confirm"}
    assert len(v.query({}, limit=2)) == 2
    assert v.count({}) == 6   # 7 notes, one superseded


def test_triples_and_entities():
    v = _vault("vault")
    assert v.triples(type="fornisce") == [{"from": "Acme Valves", "type": "fornisce", "to": "Northline Foods",
                                           "from_type": "company", "to_type": "company",
                                           "note": "clienti/Northline Foods.md", "to_note": None}]
    assert v.triples(type="dipende da") == [{"from": "Consegna diretta", "type": "dipende da",
                                             "to": "Prezzo valvola 2026", "from_type": "note", "to_type": "note",
                                             "note": "decisioni/Consegna diretta.md",
                                             "to_note": "decisioni/Prezzo valvola 2026.md"}]
    ents = {e["name"].casefold(): e for e in v.entities()}
    assert len(ents["northline foods"]["notes"]) == 3      # identity by name across notes
    assert ents["acme valves"]["types"] == ["company"]


def test_files_are_never_written(tmp_path):
    import shutil
    dst = tmp_path / "v"
    shutil.copytree(CORPUS / "vault", dst)
    before = {p: p.stat().st_mtime_ns for p in dst.rglob("*")}
    Vault(dst).query("type:decision", fields=["summary"])
    assert {p: p.stat().st_mtime_ns for p in dst.rglob("*")} == before
