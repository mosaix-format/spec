"""Zero-hit suggestions: an empty answer says which condition matched nothing and what to try."""
import json
import subprocess
import sys
from pathlib import Path

from mosaix.query import Vault
from mosaix.query.suggest import query_hints, search_hints

ROOT = Path(__file__).resolve().parents[2]
VAULT = ROOT / "tests" / "query" / "vault"


def _v():
    return Vault(VAULT)


def test_no_hints_when_the_query_matches_or_is_empty():
    assert query_hints(_v(), "type:decision") == []
    assert query_hints(_v(), {}) == []


def test_a_mistyped_value_gets_the_closest_and_the_values_the_field_has():
    (hint,) = query_hints(_v(), "type:decision status:sourcd")
    assert "no note has status 'sourcd'" in hint and "closest: sourced" in hint
    assert "sourced, to-confirm" in hint


def test_a_mistyped_field_gets_the_closest_field_name():
    (hint,) = query_hints(_v(), "statu:sourced")
    assert hint == "no note has a field 'statu'; closest field: status"


def test_a_mistyped_type_entity_and_tag():
    hints = query_hints(_v(), {"types": ["decison"], "entities": ["Northlin"], "tags": ["nonexist"]})
    assert any("closest: decision" in h for h in hints)
    assert any("closest: Northline Foods" in h for h in hints)
    assert any(h.startswith("no note has tag 'nonexist'; tags here: ") for h in hints)


def test_a_range_with_no_note_gives_the_range_the_field_has():
    (hint,) = query_hints(_v(), "type:decision as_of>=2030-01-01")
    assert hint.startswith("no note has as_of >= 2030-01-01; as_of goes from 2026-")
    assert "not a date" not in hint


def test_text_names_the_words_no_note_has():
    (hint,) = query_hints(_v(), "type:decision zzzqq valvola")
    assert hint.endswith("in no note at all: zzzqq")


def test_conditions_that_each_match_but_never_together_get_their_counts():
    v = _v()
    types = {r.type for r in v.data if r.type}
    statuses = {r.status for r in v.data if r.status}
    pair = next(((t, s) for t in sorted(types) for s in sorted(statuses)
                 if v.count(f"type:{t}") and v.count(f"status:{s}") and not v.count(f"type:{t} status:{s}")), None)
    if pair is None:
        return
    (hint,) = query_hints(v, f"type:{pair[0]} status:{pair[1]}")
    assert hint.startswith("each condition matches some notes, none matches all of them: ")


def test_search_hints_give_the_closest_title_and_the_fields_to_filter_on():
    hints = search_hints(_v(), "valvolaa prezz")
    assert hints[0] == "closest titles: Prezzo valvola 2026"
    assert any(h.startswith("to filter by a field, use a query") and "status" in h for h in hints)


def test_cli_prints_hints_on_stderr_and_keeps_stdout():
    env = {**__import__("os").environ, "PYTHONPATH": str(ROOT / "mosaix-py" / "src")}
    run = lambda *a: subprocess.run([sys.executable, "-m", "mosaix.cli", *a], capture_output=True,
                                    text=True, encoding="utf-8", env=env)
    out = run("query", str(VAULT), "status:sourcd", "--json")
    assert json.loads(out.stdout) == [] and "try: no note has status 'sourcd'" in out.stderr
    ok = run("query", str(VAULT), "type:decision", "--json")
    assert ok.stderr == "" and len(json.loads(ok.stdout)) == 2
