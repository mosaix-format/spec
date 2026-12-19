"""`mosaix resolve`: a person's decision, recorded; and what a rerun makes of it."""
import json
import shutil
from pathlib import Path

import pytest

from mosaix.reconcile import apply, load_mapping, plan, read_decisions, resolve, ResolveError
from mosaix.reconcile.write import find_ledger, render
from mosaix.validator import validate_vault

EXAMPLE = Path(__file__).resolve().parents[2] / "example-reconcile"


def build(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(EXAMPLE, src)
    root = tmp_path / "vault"
    apply(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-19")
    return src, root


def conflicted(root):
    """(path, frontmatter values_by_source) of the notes with an open conflict."""
    from mosaix.query.model import VaultData
    return {rel: r.frontmatter["values_by_source"] for rel, r in sorted(VaultData(root).records.items())
            if not r.superseded and r.frontmatter.get("values_by_source")}


def first(root):
    rel, vbs = next(iter(conflicted(root).items()))
    attr = next(iter(vbs))
    return rel, attr, list(vbs[attr])


def test_resolve_records_who_why_and_keeps_the_old_version(tmp_path):
    _, root = build(tmp_path)
    rel, attr, sources = first(root)
    before = (root / rel).read_text(encoding="utf-8")
    r = resolve(root, rel, attr, sources[0], "Ada Rossi", "the supplier confirmed it by phone", today="2026-12-20")
    after = (root / rel).read_text(encoding="utf-8")
    assert r["status"] == "sourced" and r["kept"] == sources[0]
    assert "status: sourced" in after and "values_by_source" not in after
    assert f"decided: {sources[0]}" in after and "## Decided" in after and "## To confirm" not in after
    assert "Ada Rossi" in after and "the supplier confirmed it by phone" in after
    assert sources[1] in after                                   # the value not kept is still shown
    old = (root / r["previous_version"]).read_text(encoding="utf-8")
    assert r["previous_version"].endswith("_superseded.md")
    assert "status: superseded" in old and "superseded_by: " in old and "values_by_source" in old
    assert old.split("\n---\n", 1)[1] == before.split("\n---\n", 1)[1]
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    d = read_decisions(ledger)[(Path(rel).stem, attr)]
    assert (d.kept, d.by, d.why, d.date) == (sources[0], "Ada Rossi", "the supplier confirmed it by phone", "2026-12-20")
    rep = validate_vault(root)
    assert rep.conformant and not rep.errors, [i.message for i in rep.errors]


def test_a_rerun_keeps_the_decision_and_writes_nothing(tmp_path):
    src, root = build(tmp_path)
    rel, attr, sources = first(root)
    resolve(root, rel, attr, sources[1], "Ada Rossi", "the newer list holds", today="2026-12-20")
    p = plan(load_mapping(src / "reconcile.json"))
    files, counts = render(p, root, today="2026-12-21")
    assert files == {}, list(files)
    assert counts["decisions_held"] == 1 and counts["decisions_reopened"] == 0
    assert rel not in conflicted(root)


def test_every_conflict_resolved_one_by_one_then_rerun(tmp_path):
    src, root = build(tmp_path)
    n = 0
    while conflicted(root):
        rel, attr, sources = first(root)
        resolve(root, rel, attr, sources[0], "Ada", "checked on the invoice", today="2026-12-20")
        n += 1
    assert n == 5
    files, counts = render(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-21")
    assert files == {} and counts["decisions_held"] == 5
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    assert ledger.count("- Decided 2026-12-20") == 5
    assert validate_vault(root).conformant


def test_a_changed_source_reopens_the_decision_and_quotes_it(tmp_path):
    src, root = build(tmp_path)
    rel = next(r for r, v in conflicted(root).items() if "Pack size (kg)" in v and "FL-0040" in r)
    attr, sources = "Pack size (kg)", list(conflicted(root)[rel]["Pack size (kg)"])
    resolve(root, rel, attr, sources[0], "Ada Rossi", "the supplier confirmed it", today="2026-12-20")
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    assert "- Status: resolved" in ledger
    f = src / "supplier-price-list.csv"                          # the supplier now prints another pack
    t = f.read_text(encoding="utf-8")
    assert "FL-0040;Durum semolina;Flour;25;" in t
    f.write_text(t.replace("FL-0040;Durum semolina;Flour;25;", "FL-0040;Durum semolina;Flour;15;"),
                 encoding="utf-8", newline="")
    rep = apply(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-22")
    assert rep["notes"]["decisions_reopened"] == 1 and rep["notes"]["ledger"]["reopened"] == 1
    note = (root / rel).read_text(encoding="utf-8")
    assert "status: to-confirm" in note and attr in conflicted(root)[rel]
    assert "Decided 2026-12-20 for" in note and "Ada Rossi" in note and "the sources changed since" in note
    ledger = (root / find_ledger(root)).read_text(encoding="utf-8")
    assert "- Decided 2026-12-20" in ledger and "- 2026-12-22: reopened" in ledger
    assert "- Status: resolved" not in ledger
    assert rep["checker"]["conformant"]
    files, _ = render(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-23")
    assert files == {}
    resolve(root, rel, attr, sources[1], "Bo Lind", "the new pack is in the warehouse", today="2026-12-24")
    files, counts = render(plan(load_mapping(src / "reconcile.json")), root, today="2026-12-25")
    assert files == {} and counts["decisions_held"] == 1
    assert len(list((root / rel).parent.glob("FL-0040*_superseded*.md"))) == 2


def test_refusals_write_nothing(tmp_path):
    _, root = build(tmp_path)
    rel, attr, sources = first(root)
    snapshot = {p: p.read_bytes() for p in root.rglob("*.md")}
    for args in ((rel, "no such attribute", sources[0], "Ada", "x"), (rel, attr, "no such source", "Ada", "x"),
                 (rel, attr, sources[0], " ", "x"), (rel, attr, sources[0], "Ada", ""),
                 ("no such note", attr, sources[0], "Ada", "x")):
        with pytest.raises(ResolveError):
            resolve(root, *args)
    assert snapshot == {p: p.read_bytes() for p in root.rglob("*.md")}


def test_cli(tmp_path, monkeypatch, capsys):
    from mosaix.cli import main
    _, root = build(tmp_path)
    rel, attr, sources = first(root)
    monkeypatch.setattr("sys.argv", ["mosaix", "resolve", str(root), Path(rel).stem, "--attribute", attr,
                                     "--keep", sources[0], "--by", "Ada", "--why", "asked", "--json"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["status"] in ("sourced", "to-confirm")
