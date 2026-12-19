"""`mosaix.reconcile.apply`: notes through the safe writes, the ledger, reruns."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mosaix import _audit, crud
from mosaix.query import Vault
from mosaix.questions import collect
from mosaix.reconcile import apply, load_mapping, plan
from mosaix.reconcile.write import entry_id, split_ledger
from mosaix.validator import validate_vault

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "example-reconcile"


@pytest.fixture()
def src(tmp_path):
    d = tmp_path / "src"
    shutil.copytree(EXAMPLE, d)
    return d


def _run(src, vault, day="2026-12-19"):
    return apply(plan(load_mapping(src / "reconcile.json")), vault, today=day)


def _snapshot(vault: Path) -> dict:
    return {p.relative_to(vault).as_posix(): p.read_bytes() for p in sorted(vault.rglob("*.md"))}


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8", newline="")


def test_stable_id_is_a_ulid_and_the_same_every_time():
    a = crud.stable_id("product/supplier price list", "FL-0031")
    assert _audit.ULID_RE.match(a) and a == crud.stable_id("product/supplier price list", "FL-0031")
    assert a != crud.stable_id("product/supplier price list", "FL-0032")
    assert a != crud.stable_id("item/supplier price list", "FL-0031")


def test_apply_writes_a_conformant_vault(src, tmp_path):
    vault = tmp_path / "vault"
    rep = _run(src, vault)
    assert rep["notes"]["created"] == 12 and rep["notes"]["ledger"]["opened"] == 6
    assert rep["checker"] == {"conformant": True, "errors": 0, "warnings": 0, "first_errors": []}
    full = validate_vault(vault)
    assert full.conformant and not full.errors and not full.warnings
    assert all(b"\r\n" not in data for data in _snapshot(vault).values())


def test_the_body_shows_both_values_when_they_differ(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault)
    text = (vault / "notes/product/FL-0031 Rye flour.md").read_text(encoding="utf-8")
    fm, body = _audit.parse_frontmatter(text)
    assert fm["status"] == "to-confirm"
    assert fm["values_by_source"] == {"Price (EUR/kg)": {"supplier price list": "1,20", "purchasing export": "1.35"}}
    assert "| Price (EUR/kg) | 1,20 | 1.35 | **differs** |" in body
    assert "- Price (EUR/kg): supplier price list 1,20; purchasing export 1.35." in body
    agreed, _ = _audit.parse_frontmatter((vault / "notes/product/FL-0010 Wheat flour type 0.md").read_text(encoding="utf-8"))
    assert agreed["status"] == "sourced" and "values_by_source" not in agreed
    rounded = (vault / "notes/product/FL-0020 Wholemeal flour.md").read_text(encoding="utf-8")
    assert "| Price (EUR/kg) | 0,948 | 0.95 | same once rounded |" in rounded and "status: sourced" in rounded


def test_the_vault_is_queryable_and_the_ledger_lists_decisions_and_join_problems(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault)
    v = Vault(vault)
    assert v.count("type:product") == 12 and v.count("type:product status:to-confirm") == 5
    assert [r["title"] for r in v.query("category:Dairy status:to-confirm")] == ["Butter 82% fat", "Cultured butter"]
    items = [i for i in collect(vault) if i.kind == "ledger"]
    assert len(items) == 6 and all(i.status == "open" for i in items)
    dairy = next(i for i in items if i.ref.startswith("Dairy: Price"))
    assert dairy.sources == ["supplier price list", "purchasing export"] and "Butter 82% fat" in dairy.about
    refs = " | ".join(i.ref for i in items)
    assert "Ambiguous join: SA0400" in refs and "Row matching no record: OL0500" in refs
    salt, _ = _audit.parse_frontmatter((vault / "notes/product/SA-0400 Fine sea salt.md").read_text(encoding="utf-8"))
    assert salt["sources"] == ["supplier price list"] and salt["status"] == "sourced"     # nothing guessed


def test_a_rerun_writes_nothing_and_keeps_ids_and_dates(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault, "2026-12-19")
    before = _snapshot(vault)
    rep = _run(src, vault, "2027-01-15")
    assert rep["notes"]["files_written"] == 0 and rep["notes"]["unchanged"] == 12
    assert rep["notes"]["ledger"] == {"opened": 0, "kept": 6, "closed": 0, "decided": 0, "reopened": 0}
    assert _snapshot(vault) == before


def test_a_changed_source_updates_one_note_and_closes_its_ledger_entry(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault, "2026-12-19")
    before = _snapshot(vault)
    _edit(src / "purchasing-export.csv", "fl0031,Rye flour,10,1.35,5,yes", "fl0031,Rye flour,10,1.20,5,yes")
    rep = _run(src, vault, "2027-01-15")
    assert rep["notes"]["updated"] == 1 and rep["notes"]["unchanged"] == 11
    assert rep["notes"]["ledger"] == {"opened": 0, "kept": 5, "closed": 1, "decided": 0, "reopened": 0}
    after = _snapshot(vault)
    changed = sorted(k for k in after if after[k] != before.get(k))
    assert changed == ["_meta/Open questions.md", "notes/product/FL-0031 Rye flour.md", "product records MOC.md"]
    fm, _ = _audit.parse_frontmatter(after["notes/product/FL-0031 Rye flour.md"].decode("utf-8"))
    old, _ = _audit.parse_frontmatter(before["notes/product/FL-0031 Rye flour.md"].decode("utf-8"))
    assert fm["status"] == "sourced" and fm["id"] == old["id"] and str(fm["updated"]) == "2027-01-15"
    ledger = after["_meta/Open questions.md"].decode("utf-8")
    entry = next(t for h, t in split_ledger(ledger.split("\n---\n", 1)[1])[1] if h.startswith("Flour: Price"))
    assert "- 2027-01-15: no longer in the sources." in entry and "- Status: closed" in entry
    assert validate_vault(vault).conformant


def test_entries_a_person_wrote_and_entries_already_decided_are_left_alone(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault)
    ledger = vault / "_meta/Open questions.md"
    text = ledger.read_text(encoding="utf-8")
    head, entries = split_ledger(text.split("\n---\n", 1)[1])
    gid = next(entry_id(h) for h, _ in entries if h.startswith("Yeast: Lead time"))
    text = text.replace("- [[YE-0100 Fresh yeast]] · Lead time (days) = 4; source: purchasing export\n- Status: open",
                        "- [[YE-0100 Fresh yeast]] · Lead time (days) = 4; source: purchasing export\n"
                        "- Decided by Ada: the supplier confirmed 2 days.\n- Status: resolved")
    text += "\n## Who signs the new supplier contract?\n\n- Asked by Ada on 2026-12-01.\n- Status: open\n"
    ledger.write_text(text, encoding="utf-8", newline="")
    rep = _run(src, vault, "2027-01-15")
    assert rep["notes"]["ledger"] == {"opened": 0, "kept": 5, "closed": 0, "decided": 1, "reopened": 0}
    after = ledger.read_text(encoding="utf-8")
    assert "## Who signs the new supplier contract?" in after and "Asked by Ada on 2026-12-01." in after
    assert "- Decided by Ada: the supplier confirmed 2 days.\n- Status: resolved" in after and gid in after


def test_a_file_name_used_by_another_note_is_not_overwritten(src, tmp_path):
    vault = tmp_path / "vault"
    _run(src, vault)
    taken = vault / "notes/product/SU-0210 Brown sugar.md"
    fm, body = _audit.parse_frontmatter(taken.read_text(encoding="utf-8"))
    mine = taken.read_text(encoding="utf-8").replace(str(fm["id"]), crud.generate_id()).replace("# Brown sugar", "# My own note")
    taken.write_text(mine, encoding="utf-8", newline="")
    rep = _run(src, vault, "2027-01-15")
    assert rep["notes"]["name_taken"] == 1 and taken.read_text(encoding="utf-8") == mine
    assert any(p["kind"] == "name_taken" for p in rep["problems"])
    assert "File name already used" in (vault / "_meta/Open questions.md").read_text(encoding="utf-8")


def test_nothing_is_written_when_a_note_would_break_the_vault(src, tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    _run(src, vault)
    before = _snapshot(vault)
    _edit(src / "supplier-price-list.csv", "FL-0010;Wheat flour type 0;", "FL-0010;Wheat flour type zero;")
    import mosaix.reconcile.write as mod
    monkeypatch.setattr(mod, "moc_stem", lambda plan: "A note that does not exist")
    with pytest.raises(ValueError, match="VALIDATION_ERROR"):
        apply(plan(load_mapping(src / "reconcile.json")), vault, today="2027-01-15")
    assert _snapshot(vault) == before


def test_an_existing_vault_keeps_its_own_meta_home_and_ledger(src, tmp_path):
    vault = tmp_path / "vault"
    shutil.copytree(ROOT / "tests" / "query" / "vault", vault, ignore=shutil.ignore_patterns(".mosaix"))
    before = _snapshot(vault)
    rep = _run(src, vault)
    after = _snapshot(vault)
    ledger_rel = rep["notes"]["ledger_path"]
    assert all(after[k] == v for k, v in before.items() if k != ledger_rel)     # Home, meta note: untouched
    assert sorted(set(after) - set(before) - {ledger_rel}) == sorted(
        ["product records MOC.md"] + [k for k in after if k.startswith("notes/product/")])
    assert rep["notes"]["created"] == 12 and "g-" in after[ledger_rel].decode("utf-8")



def test_cli_writes_the_vault_and_the_report(src, tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "mosaix-py" / "src")}
    vault = tmp_path / "vault"
    out = subprocess.run([sys.executable, "-m", "mosaix.cli", "reconcile", str(src / "reconcile.json"),
                          "--out", str(vault), "--date", "2026-12-19"], capture_output=True, text=True,
                         encoding="utf-8", env=env)
    assert out.returncode == 0, out.stderr
    assert "12 note(s) created" in out.stdout and "checker: CONFORMANT" in out.stdout
    report = json.loads((vault / ".mosaix" / "reconcile-report.json").read_text(encoding="utf-8"))
    assert report["notes"]["created"] == 12 and report["checker"]["conformant"] and report["dry_run"] is False
    none = subprocess.run([sys.executable, "-m", "mosaix.cli", "reconcile", str(src / "reconcile.json")],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    assert none.returncode == 2 and "--dry-run" in none.stderr
