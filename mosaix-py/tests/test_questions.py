"""#33: open questions listed and grouped; output only."""
import hashlib
from pathlib import Path

import pytest

from mosaix.questions import collect, group

ROOT = Path(__file__).resolve().parents[2]
BAKERY = ROOT / "example-vault-bakery" / "vault"
EXAMPLE = ROOT / "example-vault" / "vault"


def _digest(root):
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted(root.rglob("*.md")))).hexdigest()


def test_bakery_ledger_entries_and_to_confirm_notes():
    before = _digest(BAKERY)
    items = collect(BAKERY)
    assert _digest(BAKERY) == before                      # output only
    ledger = [i for i in items if i.kind == "ledger"]
    assert [i.ref for i in ledger] == ["Flour price from Mulino Cerrina", "Saturday market pitch fee",
                                       "Age of the sourdough starter"]
    assert ledger[0].sources == ["quote MC-2025-03", "invoice MC-2025-06-014"]
    assert "Mulino Cerrina" in ledger[0].about and ledger[0].status == "open"
    assert ledger[1].owner.startswith("Marco Trevisan")
    assert [i.ref for i in items if i.kind == "to-confirm"] == ["Organic certification"]


def test_group_by_entity_and_sources():
    items = collect(BAKERY)
    by_entity = {g["key"]: g["count"] for g in group(items)}
    assert by_entity["Mulino Cerrina"] == 1 and by_entity["Layla Beshir"] == 1
    by_sources = group(items, "sources")
    assert by_sources[-1]["key"] is None                  # nothing to group on comes last
    assert {g["key"] for g in by_sources} >= {"invoice MC-2025-06-014 + quote MC-2025-03"}
    with pytest.raises(ValueError):
        group(items, "colour")


def test_closed_entries_and_templates(tmp_path):
    (tmp_path / "_meta").mkdir()
    (tmp_path / "_meta" / "Open questions.md").write_text(
        "---\ntitle: Open questions\ntype: ledger\n---\n\n# Open questions\n\n"
        "## #1 · Price of AB-12\n\n- Version A — source: list 2025.\n- Version B — source: offer 7.\n\n"
        "Owner: Ann · status: open.\n\n"
        "## #2 · Old question\n\nstatus: resolved.\n\n"
        "## {{question}}\n\n- Version A — source: {{source}}\n", encoding="utf-8")
    (tmp_path / "Price list.md").write_text(
        "---\ntitle: Price list\ntype: note\nstatus: to-confirm\nentities:\n  - {name: Acme, type: company}\n---\n\nx\n",
        encoding="utf-8")
    items = collect(tmp_path)
    assert [(i.kind, i.ref) for i in items] == [("ledger", "Price of AB-12"), ("to-confirm", "Price list")]
    assert items[0].sources == ["list 2025", "offer 7"]
    assert [i.ref for i in collect(tmp_path, include_closed=True)][:2] == ["Price of AB-12", "Old question"]
    assert group(items)[0] == {"key": "Acme", "count": 1, "items": [
        {"kind": "to-confirm", "path": "Price list.md", "ref": "Price list"}]}


def test_example_vault_template_is_not_a_question():
    assert all("{{" not in i.ref for i in collect(EXAMPLE))
