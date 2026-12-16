"""#32: `mosaix export --okf` writes an OKF v0.3 bundle; the vault is only read."""
import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest

from mosaix.export_okf import export_okf

ROOT = Path(__file__).resolve().parents[2]
BAKERY = ROOT / "example-vault-bakery" / "vault"
EXAMPLE = ROOT / "example-vault" / "vault"


def _digest(root):
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file())).hexdigest()


def _fm(path):
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    block = text[4:text.index("\n---\n")]
    out = {}
    for line in block.split("\n"):
        k, _, v = line.partition(": ")
        out[k.strip('"')] = json.loads(v)          # JSON-style values: valid YAML 1.2
    return out, text[text.index("\n---\n") + 5:]


def test_bundle_of_the_bakery(tmp_path):
    before = _digest(BAKERY)
    rep = export_okf(BAKERY, tmp_path / "b")
    assert _digest(BAKERY) == before
    b = tmp_path / "b"
    assert rep.concepts == 26 and not rep.unresolved
    root_fm, _ = _fm(b / "index.md")
    assert root_fm["okf_version"] == "0.3" and root_fm["title"] == "Home"
    fm, body = _fm(b / "03-Suppliers" / "Mulino Cerrina.md")
    assert fm["type"] == "supplier" and fm["status"] == "stable" and fm["x-mosaix-status"] == "sourced"
    assert fm["description"].startswith("Regional stone mill") and "summary" not in fm and "rev" not in fm
    assert fm["x-mosaix-id"] and fm["x-mosaix-entities"][0]["name"] == "Mulino Cerrina"
    assert "[[" not in body
    assert "[Open questions](../_meta/Open%20questions.md)" in body
    old, _ = _fm(b / "02-Products" / "Hazelnut tart (old recipe).md")
    assert old["status"] == "deprecated"
    idx = (b / "03-Suppliers" / "index.md").read_text(encoding="utf-8")
    assert not idx.startswith("---")                 # a subfolder index has no frontmatter
    assert "* [Mulino Cerrina](Mulino%20Cerrina.md) - Regional stone mill" in idx


def test_every_markdown_link_resolves(tmp_path):
    export_okf(EXAMPLE, tmp_path / "b")
    b = tmp_path / "b"
    from urllib.parse import unquote
    for p in b.rglob("*.md"):
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", p.read_text(encoding="utf-8")):
            if "://" in target:
                continue
            dest = (b / unquote(target[1:])) if target.startswith("/") else (p.parent / unquote(target))
            assert dest.exists(), f"{p.relative_to(b)} -> {target}"


def test_wikilink_forms_code_reserved_names_and_successor(tmp_path):
    v = tmp_path / "v"
    shutil.copytree(BAKERY, v)
    (v / "_assets").mkdir()
    (v / "_assets" / "oven.png").write_bytes(b"\x89PNG")
    (v / "index.md").write_text("---\ntitle: index\ntype: note\n---\n\nSee [[Home|the map]].\n", encoding="utf-8")
    (v / "Old oven.md").write_text("---\ntitle: Old oven\ntype: note\nstatus: superseded\n"
                                   "superseded_by: The wood-fired oven\n---\n\nRetired.\n", encoding="utf-8")
    (v / "Forms.md").write_text(
        "---\ntitle: Forms\ntype: note\nstatus: to-confirm\n---\n\n"
        "[[Mulino Cerrina#Prices and terms|prices]] ![[Home]] ![[oven.png]] [[#Local]] [[Nowhere]]\n"
        "`[[Home]]` stays\n\n```\n[[Home]] in a fence\n```\n\n## Local\n", encoding="utf-8")
    rep = export_okf(v, tmp_path / "b")
    b = tmp_path / "b"
    fm, body = _fm(b / "Forms.md")
    assert fm["status"] == "draft"
    assert "[prices](03-Suppliers/Mulino%20Cerrina.md#prices-and-terms)" in body
    assert "[Home](Home.md)" in body and "![oven.png](_assets/oven.png)" in body
    assert "[Local](#local)" in body and " Nowhere\n" in body
    assert "`[[Home]]` stays" in body and "[[Home]] in a fence" in body
    assert (b / "_assets" / "oven.png").read_bytes() == b"\x89PNG"
    assert rep.unresolved == [("Forms.md", "Nowhere")]
    assert ("index.md", "index-note.md") in rep.renamed
    note, _ = _fm(b / "index-note.md")
    assert note["x-mosaix-path"] == "index.md"
    old, _ = _fm(b / "Old oven.md")
    assert old["status"] == "deprecated" and old["superseded_by"] == "/05-Operations/The%20wood-fired%20oven.md"


def test_refuses_non_empty_or_inside_vault(tmp_path):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        export_okf(BAKERY, tmp_path / "full")
    with pytest.raises(ValueError, match="outside the vault"):
        export_okf(BAKERY, BAKERY / "okf")
