"""`mosaix.reconcile.plan`: the join, the precision rule, and what is never guessed."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mosaix.reconcile import MappingError, differs, load_mapping, normalise, parse_mapping, plan
from mosaix.reconcile.tables import markdown_tables, read_csv
from mosaix.reconcile.values import decimals, header_key, number, precision_only, unit_of, unitless

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "example-reconcile"


def _write(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")
    return p


def _two(tmp_path, a: str, b: str, **extra):
    """A mapping over two CSV files joined on `k`; `a` is the primary."""
    _write(tmp_path / "a.csv", a)
    _write(tmp_path / "b.csv", b)
    data = {"entity": {"id": ["k"], "group": "g"},
            "sources": [{"name": "A", "primary": True, "path": "a.csv", "key": ["k"],
                         "fields": {"k": "k", "g": "g"} if "g" in a.splitlines()[0] else {"k": "k"}},
                        {"name": "B", "path": "b.csv", "key": ["k"]}], **extra}
    return plan(parse_mapping(data, tmp_path))


# ── values ──────────────────────────────────────────────────────────────────

def test_numbers_are_compared_at_the_precision_of_the_less_precise():
    assert not differs("0.818", "0.82")          # the catalogue rounded
    assert differs("0.818", "0.83")
    assert differs("4,580", "4.15")              # decimal comma
    assert not differs("3.50", "3.5") and not differs("abc ", "ABC")
    assert differs("250", "280") and differs("steel", "brass")


def test_exact_rule_and_tolerance():
    assert differs("0.818", "0.82", "exact") and not differs("3.50", "3.5", "exact")
    assert differs("100", "100.4", "exact") and not differs("100", "100.4", "exact", tolerance=0.005)
    assert differs("100", "101", tolerance=0.005)


def test_numbers_units_and_names():
    assert number("1,02 kg/m") == 1.02 and number("250 bar") == 250 and number("6-8") is None
    assert number("EDH-2SN-10") is None and decimals("1,02 kg/m") == 2 and decimals("12") == 0
    assert unit_of("Weight (kg/m)") == "kg/m" and unit_of("1,02 kg/m") == "kg/m" and unit_of("Weight") == ""
    assert unitless("Weight (kg/m)") == "Weight" and header_key("I.D. (mm)") == header_key("ID mm")
    assert precision_only("0.818", "0.82") and not precision_only("0.82", "0.82")


def test_normalise_steps():
    assert normalise(" FL-0012 ", ["upper", "alnum"], {}) == "FL0012"
    assert normalise("038", ["number"], {}) == "38" and normalise("a  b", [], {}) == "a b"
    assert normalise('5/8"', [r'regex:^([\d /]+)'], {}) == "5/8"
    assert normalise("AB1", ["lookup:names", "lower"], {"names": {"ab1": "Alpha Beta"}}) == "alpha beta"
    assert normalise("ZZ9", ["lookup:names"], {"names": {}}) == "ZZ9"      # not in the lookup: unchanged


# ── tables ──────────────────────────────────────────────────────────────────

def test_markdown_tables_carry_their_heading_and_section():
    text = ("# Range\n\nIntro.\n\n## Alpha\n\nTemperature range: -40 °C to +100 °C.\n\n"
            "| Size | W.P. (bar) |\n|---|---|\n| 1/2\" | 18 |\n| 3/4\" | 16 |\n\n"
            "```\n| not | a table |\n|---|---|\n```\n\n## Beta\n\n|  |  |\n|---|---|\n| Size | Weight |\n| 1 | 2 \\| 3 |\n")
    a, b = markdown_tables(text)
    assert a.heading == "Alpha" and a.headings == ["Range", "Alpha"] and a.header == ["Size", "W.P. (bar)"]
    assert a.rows == [['1/2"', "18"], ['3/4"', "16"]] and "Temperature range" in a.section
    assert "Beta" not in a.section
    assert b.header == ["Size", "Weight"] and b.rows == [["1", "2 | 3"]]    # empty header: first row


def test_csv_delimiter_is_detected(tmp_path):
    p = _write(tmp_path / "x.csv", "a;b\n1;2,5\n")
    assert read_csv(p) == [{"a": "1", "b": "2,5"}]


# ── the join ────────────────────────────────────────────────────────────────

def test_conflict_agreement_and_precision_only(tmp_path):
    p = _two(tmp_path, "k,g,price,weight,colour\n1,x,10.0,0.818,red\n2,x,5,1.0,blue\n",
             "k,price,weight,colour,extra\n1,12.0,0.82,RED,z\n2,5,1.5,blue,z\n")
    r1, r2 = p.records
    assert r1.conflicts == ["price"] and r1.precision_only == ["weight"] and r1.agreed == ["colour"]
    assert r1.values_by_source == {"price": {"A": "10.0", "B": "12.0"}}
    assert r2.conflicts == ["weight"]
    assert p.stats["conflicts"] == 2 and p.stats["precision_only"] == 1 and p.stats["agreed"] == 3
    assert r1.values["extra"] == {"B": "z"}       # one source only: kept, never a conflict
    assert p.stats["single_source"] == 2


def test_a_record_the_other_source_does_not_show_is_not_a_problem(tmp_path):
    p = _two(tmp_path, "k,v\n1,a\n2,b\n", "k,v\n1,a\n")
    assert p.problems == [] and p.records[1].absent == {"B": "k '2' not in B"}
    assert p.stats["not_in_source:B"] == 1 and p.records[1].conflicts == []


def test_an_ambiguous_join_is_reported_and_takes_no_value(tmp_path):
    p = _two(tmp_path, "k,v\n1,a\n", "k,v\n1,a\n1,zzz\n")
    (pr,) = p.problems
    assert pr.kind == "ambiguous" and pr.records == ["1"] and len(pr.candidates) == 2
    assert p.records[0].values == {"v": {"A": "a"}} and p.stats["conflicts"] == 0
    assert p.records[0].absent["B"].startswith("ambiguous: 2 rows")


def test_a_row_that_matches_no_record_is_reported_with_the_closest_keys(tmp_path):
    p = _two(tmp_path, "k,v\nALPHA-100,a\n", "k,v\nALPHA-1OO,b\n")
    (pr,) = p.problems
    assert pr.kind == "orphan_row" and pr.candidates == ["ALPHA-100"]
    assert p.stats["joined:B"] == 0 and p.stats["conflicts"] == 0      # close is not a match


def test_duplicate_ids_and_missing_keys_are_problems(tmp_path):
    p = _two(tmp_path, "k,v\n1,a\n1,b\n2,c\n,d\n", "k,v\n2,c\n,x\n")
    kinds = sorted(pr.kind for pr in p.problems)
    assert kinds == ["duplicate_id", "missing_key", "missing_key"]
    assert [r.key_id for r in p.records] == ["2"]


def test_columns_exchanged_in_one_file_are_reported_not_recorded_as_conflicts(tmp_path):
    a = "k,od,wp\n1,12.2,250\n2,13.0,225\n3,15.6,215\n"
    swapped = "k,od,wp\n1,250,12.2\n2,225,13.0\n3,215,15.6\n"
    p = _two(tmp_path, a, swapped)
    (pr,) = p.problems
    assert pr.kind == "swapped_columns" and pr.candidates == ["od", "wp"] and len(pr.records) == 3
    assert p.stats["conflicts"] == 0 and all(set(r.values["od"]) == {"A"} for r in p.records)
    ok = _two(tmp_path, a, "k,od,wp\n1,12.2,250\n2,13.0,230\n3,15.6,215\n")
    assert [x.kind for x in ok.problems] == [] and ok.stats["conflicts"] == 1


def test_units_a_name_without_unit_matches_a_different_unit_does_not(tmp_path):
    p = _two(tmp_path, "k,Weight (kg/m),Length (m)\n1,1.02,5\n",
             "k,weight,Length (ft),Weight (lb/ft)\n1,\"1,05 kg/m\",16,0.7\n")
    r = p.records[0]
    assert r.conflicts == ["Weight (kg/m)"] and r.values["Weight (kg/m)"]["B"] == "1,05 kg/m"
    assert r.values["Length (m)"] == {"A": "5"} and r.values["Length (ft)"] == {"B": "16"}
    q = _two(tmp_path, "k,Weight (kg/m)\n1,1.02\n", "k,Weight\n1,2.2 lb/ft\n")
    assert q.records[0].conflicts == [] and q.stats["other_unit"] == 1


def test_conflicts_are_grouped_by_parent_quantity_and_sources(tmp_path):
    p = _two(tmp_path, "k,g,WP (bar),WP (psi)\n1,fam,100,1450\n2,fam,90,1305\n3,other,80,1160\n",
             "k,WP (bar),WP (psi)\n1,110,1595\n2,99,1436\n3,88,1160\n")
    groups = p.groups()
    assert [(g.parent, g.quantity, len(g.values)) for g in groups] == [("fam", "WP", 4), ("other", "WP", 1)]
    assert p.stats["groups"] == 2 and groups[0].id.startswith("g-")


def test_the_plan_does_not_depend_on_row_or_file_order(tmp_path):
    a = _two(tmp_path / "x", "k,v\n1,a\n2,b\n3,c\n", "k,v\n3,x\n2,b\n1,z\n").report()
    b = _two(tmp_path / "y", "k,v\n3,c\n1,a\n2,b\n", "k,v\n1,z\n3,x\n2,b\n").report()
    assert a["conflicts"] == b["conflicts"] and a["counts"] == b["counts"] and a["groups"] == b["groups"]


def test_markdown_source_with_heading_key_and_a_value_from_the_section(tmp_path):
    _write(tmp_path / "erp.json", json.dumps([
        {"code": "A1", "family": "Alpha", "size": "1/2 in", "attributes": {"Working pressure (bar)": "18", "Max temperature (°C)": "100"}},
        {"code": "A2", "family": "Alpha", "size": "3/4 in", "attributes": {"Working pressure (bar)": "18", "Max temperature (°C)": "100"}}]))
    _write(tmp_path / "cat.md", "# Alpha\n\nTemperature range: -40 °C to +90 °C.\n\n| Size | W.P. (bar) |\n|---|---|\n"
                                "| 1/2\" | 18 |\n| 3/4\" | 16 |\n\n# Notes\n\n| Fluid | Share |\n|---|---|\n| x | y |\n")
    p = plan(parse_mapping({
        "entity": {"id": ["code"], "group": "family"},
        "sources": [{"name": "ERP", "primary": True, "path": "erp.json", "attributes": "attributes",
                     "fields": {"code": "code", "family": "family", "size": "size"}, "key": ["family", "size"]},
                    {"name": "catalogue", "path": "cat.md", "fields": {"family": "_heading", "size": "Size"},
                     "key": ["family", "size"], "columns": {"W.P. (bar)": "Working pressure (bar)"},
                     "section_values": {"Max temperature (°C)": r"to\s*([-+]?\d+)\s*°C"}}],
        "normalise": {"size": [r'regex:^([\d /]+?)\s*(?:in\b|"|$)']}}, tmp_path))
    a1, a2 = p.records
    assert a1.conflicts == ["Max temperature (°C)"] and a1.values["Max temperature (°C)"]["catalogue"] == "90"
    assert sorted(a2.conflicts) == ["Max temperature (°C)", "Working pressure (bar)"]
    assert p.problems == []                        # the table without the key column is not read


# ── mapping errors ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("change,message", [
    (lambda m: m.update(sources=m["sources"][:1]), "at least two sources"),
    (lambda m: m["sources"][1].pop("key"), "needs `key`"),
    (lambda m: m.update(precision="rough"), "`precision` must be"),
    (lambda m: m.update(normalise={"article": ["shout"]}), "unknown normaliser"),
    (lambda m: m.update(normalise={"article": ["lookup:nope"]}), "not declared in `lookups`"),
    (lambda m: m["entity"].update(id=["nope"]), "not a field of the primary source"),
    (lambda m: m["sources"][1].update(path="missing-*.csv"), "no file matches"),
])
def test_a_wrong_mapping_says_what_is_wrong(change, message):
    data = json.loads((EXAMPLE / "reconcile.json").read_text(encoding="utf-8"))
    change(data)
    with pytest.raises(MappingError, match=message):
        plan(parse_mapping(data, EXAMPLE))


# ── the price-list example (not hoses: the mapping language is not hose-shaped) ──

def test_price_list_example_plan():
    p = plan(load_mapping(EXAMPLE / "reconcile.json"))
    s = p.stats
    assert (s["records"], s["joined:purchasing export"], s["conflicts"], s["conflict_records"]) == (12, 10, 5, 5)
    assert (s["precision_only"], s["groups"], s["agreed"]) == (1, 4, 24)
    assert sorted(pr.kind for pr in p.problems) == ["ambiguous", "orphan_row"]
    by = {r.key_id: r for r in p.records}
    assert by["FL-0031"].values_by_source == {"Price (EUR/kg)": {"supplier price list": "1,20", "purchasing export": "1.35"}}
    assert by["FL-0020"].precision_only == ["Price (EUR/kg)"] and by["FL-0020"].conflicts == []
    assert "ambiguous" in by["SA-0400"].absent["purchasing export"]
    dairy = p.groups()[0]
    assert (dairy.parent, dairy.quantity, len(dairy.values)) == ("Dairy", "Price", 2)
    assert p.unmapped == {"purchasing export": ["organic", "product"]}


def test_cli_dry_run_writes_only_the_report(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "mosaix-py" / "src")}
    report = tmp_path / "report.json"
    out = subprocess.run([sys.executable, "-m", "mosaix.cli", "reconcile", str(EXAMPLE / "reconcile.json"),
                          "--dry-run", "--report", str(report)], capture_output=True, text=True,
                         encoding="utf-8", env=env)
    assert out.returncode == 0, out.stderr
    assert "conflicts 5 on 5 record(s), 4 decision(s)" in out.stdout and "dry run, nothing written" in out.stdout
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["counts"]["conflicts"] == 5 and data["dry_run"] is True and len(data["groups"]) == 4
    assert b"\r\n" not in report.read_bytes()
    assert sorted(p.name for p in EXAMPLE.iterdir() if p.suffix != ".md") == [
        "purchasing-export.csv", "reconcile.json", "supplier-price-list.csv"]
