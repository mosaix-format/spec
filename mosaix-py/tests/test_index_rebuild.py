"""Spec 2.1 §4.1 / RFC 0002 §5: the index is a disposable cache. Conformance test (#34).

For the query corpus vault and the two example vaults:

1. every query surface gives the same answer with the index, without it, and after the index is
   deleted and rebuilt;
2. an index brought up to date after the vault changed (edit, add, delete, rename) holds exactly
   what a fresh rebuild of the changed vault holds, and answers the same.

Same paths and, where the call fixes an order (`order_by`, search ranking), the same order.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path

import pytest

from mosaix import Vault
from mosaix.query.index import _DERIVED, INDEX_DIR, INDEX_FILE

REPO = Path(__file__).resolve().parents[2]
VAULTS = {
    "query-corpus": REPO / "tests" / "query" / "vault",
    "example": REPO / "example-vault" / "vault",
    "bakery": REPO / "example-vault-bakery" / "vault",
}
CASES = json.loads((REPO / "tests" / "query" / "cases.json").read_text(encoding="utf-8"))["cases"]
pytestmark = pytest.mark.skipif(not all(p.is_dir() for p in VAULTS.values()), reason="outside the spec repository")


def _copy(name: str, tmp_path: Path) -> Path:
    dst = tmp_path / name
    shutil.copytree(VAULTS[name], dst, ignore=shutil.ignore_patterns(INDEX_DIR))
    return dst


def _words(v: Vault) -> list[str]:
    """A few search terms taken from the vault itself: the first keyword of some notes."""
    out = []
    for r in v.records({})[:40:5]:
        kws = (r.frontmatter or {}).get("keywords") or []
        if kws:
            out.append(str(kws[0]).split()[0])
    return out


def _snapshot(v: Vault, name: str) -> dict:
    """Everything the engine answers about the vault, in comparable form."""
    snap: dict = {}
    if name == "query-corpus":
        for c in CASES:
            if c["vault"] != "vault":
                continue
            q = v.dossier_query(c["dossier"]) if "dossier" in c else c["filter"]
            snap[f"case:{c['name']}"] = sorted(r.path for r in v.records(q))
    snap["all"] = v.query({}, fields=["id", "type", "status", "updated", "rev", "summary"], order_by="path")
    snap["all+superseded"] = sorted(r.path for r in v.records({"include_superseded": True}))
    snap["by-updated"] = [r["path"] for r in v.query({}, order_by="-updated")]
    snap["count"] = v.count({})
    snap["triples"] = sorted(json.dumps(t, sort_keys=True) for t in v.triples())
    snap["entities"] = sorted(json.dumps(e, sort_keys=True) for e in v.entities())
    types = sorted({r["type"] for r in snap["all"] if r.get("type")})
    for t in types:
        snap[f"type:{t}"] = sorted(r.path for r in v.records(f"type:{t}"))
    first = v.records({})[0]
    snap["neighbours"] = json.dumps(v.neighbours(first.title, depth=2), sort_keys=True, default=str)
    for d in sorted(r.path for r in v.records({}) if r.path.startswith("_dossier/")):
        snap[f"dossier:{d}"] = json.dumps(v.dossier_members(d), sort_keys=True, default=str)
    return snap


def _search(v: Vault, words: list[str]) -> dict:
    """Search results in ranking order (needs the index)."""
    return {w: [r["path"] if isinstance(r, dict) else r.path for r in v.search(w, limit=10)] for w in words}


def _dump(root: Path) -> dict:
    """The derived tables of the index, sorted: what the cache holds about the notes."""
    con = sqlite3.connect(root / INDEX_DIR / INDEX_FILE)
    try:
        out = {}
        for t in _DERIVED:
            rows = con.execute(f"SELECT * FROM {t}").fetchall()
            out[t] = sorted(json.dumps(r, default=str) for r in rows)
        out["files"] = sorted(json.dumps(r, default=str) for r in
                              con.execute("SELECT path, size, sha1, is_meta, fm_json, body FROM files").fetchall())
        return out
    finally:
        con.close()


def _rebuild(root: Path) -> Vault:
    shutil.rmtree(root / INDEX_DIR, ignore_errors=True)
    assert not (root / INDEX_DIR).exists()
    return Vault(root, index=True)


@pytest.mark.parametrize("name", list(VAULTS))
def test_delete_and_rebuild_gives_identical_results(name, tmp_path):
    root = _copy(name, tmp_path)
    plain = _snapshot(Vault(root), name)
    with Vault(root, index=True) as v:
        indexed = _snapshot(v, name)
        words = _words(v)
        ranked = _search(v, words)
        sql = v.sql("SELECT path, type, status FROM notes ORDER BY path")
    assert words, "no search terms found in the vault"
    before = _dump(root)
    with _rebuild(root) as v:
        rebuilt = _snapshot(v, name)
        assert _search(v, words) == ranked
        assert v.sql("SELECT path, type, status FROM notes ORDER BY path") == sql
    assert _dump(root) == before
    assert indexed == plain
    assert rebuilt == indexed


def _change(root: Path) -> None:
    """Edit one note, add one, delete one, rename one: what a person does between two queries."""
    notes = sorted(p for p in root.rglob("*.md")
                   if INDEX_DIR not in p.parts and "_meta" not in p.parts and p.stem != "Home")
    edited, deleted, renamed = notes[0], notes[1], notes[2]
    time.sleep(0.01)
    text = edited.read_text(encoding="utf-8")
    edited.write_text(text.replace("status: sourced", "status: to-confirm", 1) + "\nOne more line.\n", encoding="utf-8")
    added = edited.with_name("Added by the test.md")
    added.write_text(text.replace(edited.stem, "Added by the test"), encoding="utf-8")
    deleted.unlink()
    renamed.rename(renamed.with_name(renamed.stem + " renamed.md"))


@pytest.mark.parametrize("name", list(VAULTS))
def test_updated_index_equals_a_fresh_rebuild(name, tmp_path):
    root = _copy(name, tmp_path)
    with Vault(root, index=True) as v:
        v.records({})                      # index built on the original vault
        _change(root)
        v.refresh()                        # brought up to date incrementally
        assert v.index.stats["read"] >= 2 and v.index.stats["removed"] >= 2
        updated = _snapshot(v, name)
    updated_dump = _dump(root)
    with _rebuild(root) as v:
        rebuilt = _snapshot(v, name)
    assert _dump(root) == updated_dump
    assert rebuilt == updated
    assert _snapshot(Vault(root), name) == updated
