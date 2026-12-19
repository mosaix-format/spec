"""`mosaix export --chunks`: the vault as text for a vector index."""
import json
from pathlib import Path

from mosaix.cli import main
from mosaix.export_chunks import chunks, export_chunks, split_long
from mosaix.reconcile import apply, load_mapping, plan

EXAMPLE = Path(__file__).resolve().parents[2] / "example-reconcile"


def vault(tmp_path):
    root = tmp_path / "vault"
    apply(plan(load_mapping(EXAMPLE / "reconcile.json")), root, today="2026-12-19")
    return root


def test_one_chunk_per_record_note(tmp_path):
    got = list(chunks(vault(tmp_path)))
    assert len(got) == 12
    assert len({c["id"] for c in got}) == 12
    assert all(c["metadata"]["type"] not in ("moc", "ledger", "meta") for c in got)
    assert all(len(c["rev"]) == 12 and c["version"] for c in got)


def test_conflict_is_in_the_text_and_in_the_metadata(tmp_path):
    got = list(chunks(vault(tmp_path)))
    conflicted = [c for c in got if c["metadata"]["has_conflict"]]
    assert len(conflicted) == 5
    for c in conflicted:
        assert "(the sources differ)" in c["text"]
        assert c["metadata"]["status"] == "to-confirm"
        assert len(c["metadata"]["sources"]) == 2
    for c in got:
        if not c["metadata"]["has_conflict"]:
            assert "(the sources differ)" not in c["text"]
        assert "[[" not in c["text"] and "|" not in c["text"] and "#" not in c["text"]


def test_agreement_is_said(tmp_path):
    assert any(" agree)" in c["text"] for c in chunks(vault(tmp_path)))


def test_all_notes_adds_the_structure(tmp_path):
    root = vault(tmp_path)
    assert len(list(chunks(root, all_notes=True))) > 12


def test_changed_since_an_earlier_export(tmp_path):
    root = vault(tmp_path)
    first = tmp_path / "a.jsonl"
    rep = export_chunks(root, first)
    assert rep["chunks"] == 12 and first.read_bytes().count(b"\n") == 12 and b"\r" not in first.read_bytes()
    again = export_chunks(root, tmp_path / "b.jsonl", changed_since=str(first))
    assert again["chunks"] == 0 and again["removed"] == []
    rows = [json.loads(line) for line in first.read_text(encoding="utf-8").splitlines()]
    changed = next(r for r in rows if r["metadata"]["has_conflict"])
    lost = next(r for r in rows if not r["metadata"]["has_conflict"])
    target, gone, gone_id = root / changed["metadata"]["path"], root / lost["metadata"]["path"], lost["id"]
    target.write_text(target.read_text(encoding="utf-8") + "\nA line added by hand.\n", encoding="utf-8", newline="")
    gone.unlink()
    third = export_chunks(root, tmp_path / "c.jsonl", changed_since=str(first))
    assert third["chunks"] == 1 and third["removed"] == [gone_id]


def test_changed_since_a_date(tmp_path):
    root = vault(tmp_path)
    assert export_chunks(root, tmp_path / "a.jsonl", changed_since="2026-12-19")["chunks"] == 12
    assert export_chunks(root, tmp_path / "b.jsonl", changed_since="2026-12-20")["chunks"] == 0


def test_long_text_is_split_with_the_first_line_repeated():
    text = "Name (item).\n" + "\n\n".join(f"Section {i}:\n" + "word " * 60 for i in range(10))
    parts = split_long(text, 800)
    assert len(parts) > 1 and all(p.startswith("Name (item).\n") for p in parts)
    assert all(len(p) <= 800 for p in parts)
    assert split_long("short", 800) == ["short"]


def test_cli(tmp_path, monkeypatch):
    root = vault(tmp_path)
    out = tmp_path / "chunks.jsonl"
    monkeypatch.setattr("sys.argv", ["mosaix", "export", str(root), str(out), "--chunks"])
    try:
        code = main()
    except SystemExit as exc:
        code = exc.code
    assert not code
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 12 and set(json.loads(lines[0])) == {"id", "rev", "version", "text", "metadata"}
