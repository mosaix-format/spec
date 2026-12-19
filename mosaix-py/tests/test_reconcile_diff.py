"""`mosaix diff-source`: what changed in the sources since the vault was written."""
import json
import shutil
from pathlib import Path

import pytest

from mosaix.reconcile import apply, apply_diff, diff, load_mapping, plan, resolve
from mosaix.reconcile.write import find_ledger

EXAMPLE = Path(__file__).resolve().parents[2] / "example-reconcile"
SUPPLIER, PURCHASING = "supplier-price-list.csv", "purchasing-export.csv"


@pytest.fixture
def built(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(EXAMPLE, src)
    root = tmp_path / "vault"
    apply(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-19")
    return src, root


def edit(src, name, old, new):
    f = src / name
    t = f.read_text(encoding="utf-8")
    assert t.count(old) == 1, (old, t.count(old))
    f.write_text(t.replace(old, new), encoding="utf-8", newline="")


def run(src, root, **kw):
    return diff(plan(load_mapping(src / "reconcile.json")), root, today="2027-01-10", **kw)


def kinds(report):
    return {(Path(c["note"]).stem.split(" ")[0], x["attribute"]): x["kind"] for c in report["changed"] for x in c["changes"]}


def test_unchanged_sources_give_an_empty_diff(built):
    src, root = built
    report, files = run(src, root)
    assert files == {} and report["changed"] == [] and report["new"] == [] and report["gone"] == []


def test_each_kind_of_change_is_named_and_nothing_is_written(built):
    src, root = built
    before = {p: p.read_bytes() for p in root.rglob("*.md")}
    edit(src, SUPPLIER, "FL-0040;Durum semolina;Flour;25;", "FL-0040;Durum semolina;Flour;20;")     # now they agree
    edit(src, SUPPLIER, "FL-0010;Wheat flour type 0;Flour;25;0,82;", "FL-0010;Wheat flour type 0;Flour;25;0,95;")
    edit(src, PURCHASING, "fl0040,Durum semolina,20,0.91,3,no", "fl0040,Durum semolina,20,0.91,5,no")
    report, files = run(src, root)
    k = kinds(report)
    assert k[("FL-0040", "Pack size (kg)")] == "conflict_closed"
    assert k[("FL-0010", "Price (EUR/kg)")] == "conflict_new"
    assert k[("FL-0040", "Lead time (days)")] == "conflict_new"
    assert report["counts"]["conflict_closed"] == 1 and report["counts"]["conflict_new"] == 2
    assert not report["applied"] and before == {p: p.read_bytes() for p in root.rglob("*.md")}
    assert sum(1 for f in files if "_superseded" in f) == 2


def test_apply_keeps_the_note_as_it_was(built):
    src, root = built
    edit(src, SUPPLIER, "FL-0040;Durum semolina;Flour;25;", "FL-0040;Durum semolina;Flour;20;")
    note = root / "notes/product/FL-0040 Durum semolina.md"
    was = note.read_text(encoding="utf-8")
    rep = apply_diff(plan(load_mapping(src / "reconcile.json")), root, today="2027-01-10")
    assert rep["applied"] and rep["checker"]["conformant"], rep["checker"]
    old = note.with_name("FL-0040 Durum semolina_superseded.md").read_text(encoding="utf-8")
    assert "status: superseded" in old and "superseded_by:" in old and "| Pack size (kg) | 25 | 20 | **differs** |" in old
    assert old.split("\n---\n", 1)[1] == was.split("\n---\n", 1)[1]
    now = note.read_text(encoding="utf-8")
    assert "status: sourced" in now and "| Pack size (kg) | 20 | 20 | agreed |" in now
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    assert "2027-01-10: no longer in the sources." in ledger
    again, files = run(src, root)
    assert files == {} and again["changed"] == []


def test_a_record_gone_is_kept_and_entered_in_the_ledger(built):
    src, root = built
    edit(src, SUPPLIER, "FL-0040;Durum semolina;Flour;25;0,91;2;3\n", "")
    report, _ = run(src, root)
    assert [Path(g["note"]).name for g in report["gone"]] == ["FL-0040 Durum semolina"]
    rep = apply_diff(plan(load_mapping(src / "reconcile.json")), root, today="2027-01-10")
    assert (root / "notes/product/FL-0040 Durum semolina.md").exists()
    assert rep["checker"]["conformant"], rep["checker"]
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    assert "Record no longer in the source: FL-0040 Durum semolina" in ledger
    assert run(src, root)[1] == {}


def test_a_new_record_is_reported(built):
    src, root = built
    f = src / SUPPLIER
    f.write_text(f.read_text(encoding="utf-8").rstrip("\n") + "\nSE-0900;Sesame seeds;Seeds;10;4,10;1;4\n",
                 encoding="utf-8", newline="")
    report, files = run(src, root)
    assert [Path(n["note"]).stem for n in report["new"]] == ["SE-0900 Sesame seeds"]
    assert not any("_superseded" in f for f in files)


def test_a_decision_contradicted_by_a_source_is_reopened_with_the_decision(built):
    src, root = built
    resolve(root, "FL-0040 Durum semolina", "Pack size (kg)", "purchasing export", "Ada Rossi",
            "the 20 kg pack is what arrives", today="2026-12-20")
    assert run(src, root)[1] == {}
    edit(src, PURCHASING, "fl0040,Durum semolina,20,0.91,3,no", "fl0040,Durum semolina,15,0.91,3,no")
    report, _ = run(src, root)
    ch = report["changed"][0]["changes"][0]
    assert ch["kind"] == "conflict_reopened" and ch["decision"]["by"] == "Ada Rossi"
    assert ch["decision"]["kept"] == "purchasing export" and ch["decision"]["value"] == "20"
    rep = apply_diff(plan(load_mapping(src / "reconcile.json")), root, today="2027-01-10")
    assert rep["checker"]["conformant"]
    assert len(list((root / "notes/product").glob("FL-0040*_superseded*.md"))) == 2
    assert "status: to-confirm" in (root / "notes/product/FL-0040 Durum semolina.md").read_text(encoding="utf-8")


def test_cli(built, monkeypatch, capsys):
    from mosaix.cli import main
    src, root = built
    edit(src, SUPPLIER, "FL-0040;Durum semolina;Flour;25;", "FL-0040;Durum semolina;Flour;20;")
    monkeypatch.setattr("sys.argv", ["mosaix", "diff-source", str(src / "reconcile.json"), "--vault", str(root), "--json"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["counts"]["conflict_closed"] == 1
