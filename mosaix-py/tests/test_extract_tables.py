"""`mosaix extract-tables`: Markdown tables as CSV, with where each row was."""
import csv
import json

import pytest

from mosaix.extract_tables import check_number, extract, extract_files, parse_patterns, reference_numbers
from mosaix.reconcile import load_mapping, plan

DOC = """# Price list 2026

Some text. Not a table: a | b.

## Flour

Delivered in 3 days. Storage: up to 18 °C.

| Article | Description | Price (EUR/kg) |
|---|---|---|
| FL-0010 | Wheat flour type 0 | 0,82 |
| FL-0040 | Durum \\| semolina | 0,91 | extra |

```
| not | a table |
|---|---|
| in | code |
```

## Dairy

### Butter

| Article | Price (EUR/kg) | Price (EUR/kg) |
|:--|--:|--:|
| BU-0300 | 7,90 | 8.40 |
"""


def test_tables_are_copied_cell_by_cell_with_where_they_were():
    got = extract(DOC, "list.md")
    assert [t["name"] for t in got] == ["list--01-flour.csv", "list--02-butter.csv"]
    flour, butter = got
    assert flour["columns"] == ["Article", "Description", "Price (EUR/kg)", "column 4",
                                "_document", "_heading", "_table", "_line"]
    assert flour["rows"][0] == ["FL-0010", "Wheat flour type 0", "0,82", "", "list.md", "Price list 2026 > Flour", "1", "11"]
    assert flour["rows"][1][:4] == ["FL-0040", "Durum | semolina", "0,91", "extra"]
    assert DOC.split("\n")[11 - 1].startswith("| FL-0010")
    assert butter["columns"][:3] == ["Article", "Price (EUR/kg)", "Price (EUR/kg) (2)"]
    assert butter["heading"] == "Price list 2026 > Dairy > Butter"


def test_a_declared_pattern_adds_a_column_from_the_section_text():
    pats = parse_patterns(["Lead time (days)=in (\\d+) days", "Max storage=up to (\\d+) °C"])
    flour, butter = extract(DOC, "list.md", pats)
    i = flour["columns"].index("Lead time (days)")
    assert [r[i] for r in flour["rows"]] == ["3", "3"] and flour["rows"][0][i + 1] == "18"
    assert butter["rows"][0][butter["columns"].index("Lead time (days)")] == ""
    for bad in ("no equals sign", "name=(", "name=no group"):
        with pytest.raises(ValueError):
            parse_patterns([bad])


def test_numbers_are_checked_against_another_text_and_no_cell_is_changed():
    ref = reference_numbers("FL-0010 Wheat flour type 0 0.82 FL-0040 0.97 BU-0300 7.90 8. 40")
    assert check_number("0,82", ref) == ("found", "")
    assert check_number("0,91", ref) == ("one_digit_off", "0.97")
    assert check_number("123", ref) == ("not_found", "")
    flour, butter = extract(DOC, "list.md", reference=ref)
    assert flour["rows"][1][2] == "0,91"
    assert flour["numbers"]["one_digit_off"] == 1 and flour["numbers"]["to_check"][0]["reference_has"] == "0.97"
    assert flour["numbers"]["to_check"][0]["line"] == 12
    assert butter["numbers"]["checked"] == butter["numbers"]["found"] == 3


def test_files_written_feed_reconcile(tmp_path):
    (tmp_path / "list.md").write_text(DOC, encoding="utf-8", newline="")
    rep = extract_files([tmp_path], tmp_path / "out")
    assert rep["tables"] == 2 and rep["rows"] == 3
    raw = (tmp_path / "out" / "list--01-flour.csv").read_bytes()
    assert b"\r" not in raw
    rows = list(csv.DictReader((tmp_path / "out" / "list--01-flour.csv").open(encoding="utf-8", newline="")))
    assert rows[1]["Description"] == "Durum | semolina" and rows[1]["_line"] == "12"
    assert json.loads((tmp_path / "out" / "tables.json").read_text(encoding="utf-8"))["tables"] == 2
    (tmp_path / "erp.csv").write_text("code,price\nFL-0010,0.82\nFL-0040,0.95\n", encoding="utf-8", newline="")
    (tmp_path / "map.json").write_text(json.dumps({
        "entity": {"type": "product", "id": ["code"], "title": "{code}"},
        "sources": [
            {"name": "ERP", "primary": True, "path": "erp.csv", "fields": {"code": "code"}, "key": ["code"],
             "columns": {"price": "Price (EUR/kg)"}},
            {"name": "price list", "path": "out/list--01-flour.csv", "fields": {"code": "Article"}, "key": ["code"],
             "columns": {"Price (EUR/kg)": "Price (EUR/kg)"}}]}), encoding="utf-8")
    p = plan(load_mapping(tmp_path / "map.json"))
    assert {r.key_id: r.conflicts for r in p.records} == {"FL-0010": [], "FL-0040": ["Price (EUR/kg)"]}


def test_cli(tmp_path, monkeypatch, capsys):
    from mosaix.cli import main
    (tmp_path / "list.md").write_text(DOC, encoding="utf-8", newline="")
    monkeypatch.setattr("sys.argv", ["mosaix", "extract-tables", str(tmp_path / "list.md"), "--out", str(tmp_path / "o"),
                                     "--no-provenance", "--min-rows", "2"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0 and "1 table(s), 2 row(s)" in capsys.readouterr().out
    assert (tmp_path / "o" / "list--01-flour.csv").read_text(encoding="utf-8").splitlines()[0] == \
        "Article,Description,Price (EUR/kg),column 4"
