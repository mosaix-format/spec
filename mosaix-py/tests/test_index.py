"""Index (RFC 0002 §5): a cache that never changes which notes a query returns."""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path

import pytest

from mosaix import QueryError, Vault

CORPUS = Path(__file__).resolve().parents[2] / "tests" / "query"
CASES = json.loads((CORPUS / "cases.json").read_text(encoding="utf-8"))


@pytest.fixture()
def vault_dir(tmp_path):
    dst = tmp_path / "v"
    shutil.copytree(CORPUS / "vault", dst, ignore=shutil.ignore_patterns(".mosaix"))   # never a stale cache
    return dst


@pytest.mark.parametrize("case", [c for c in CASES["cases"] if c["vault"] == "vault"],
                         ids=[c["name"] for c in CASES["cases"] if c["vault"] == "vault"])
def test_index_returns_the_same_sets(case, vault_dir):
    with Vault(vault_dir, index=True) as v:
        v.refresh()   # second load: everything from the cache
        assert v.index.stats["unchanged"] == len(v)
        query = v.dossier_query(case["dossier"]) if "dossier" in case else case["filter"]
        assert sorted(r.path for r in v.records(query)) == sorted(case["expect"])


def test_refresh_reads_only_what_changed(vault_dir):
    with Vault(vault_dir, index=True) as v:
        n = len(v)
        assert v.index.stats == {"read": n, "unchanged": 0, "removed": 0}
        p = vault_dir / "decisioni" / "Consegna diretta.md"
        time.sleep(0.01)
        p.write_text(p.read_text(encoding="utf-8").replace("status: sourced", "status: to-confirm"), encoding="utf-8")
        (vault_dir / "Home.md").touch()   # mtime only: re-hashed, not re-parsed
        (vault_dir / "decisioni" / "Prezzo valvola 2026_superseded.md").unlink()
        v.refresh()
        assert v.index.stats == {"read": 1, "unchanged": n - 2, "removed": 1}
        assert v.query("type:decision -status:sourced", fields=["status"])[0]["status"] == "to-confirm"
        assert v.sql("SELECT status FROM notes WHERE path = 'decisioni/Consegna diretta.md'") == [{"status": "to-confirm"}]


def test_sql_is_read_only_and_needs_the_index(vault_dir):
    with Vault(vault_dir, index=True) as v:
        rows = v.sql('SELECT "from", type, "to", to_note FROM relations ORDER BY type')
        assert {"from": "Consegna diretta", "type": "dipende da", "to": "Prezzo valvola 2026",
                "to_note": "decisioni/Prezzo valvola 2026.md"} in rows
        with pytest.raises(sqlite3.OperationalError):
            v.sql("DELETE FROM notes")
    with pytest.raises(QueryError):
        Vault(vault_dir).sql("SELECT 1")


def test_search_ranks_and_leaves_superseded_out(vault_dir):
    with Vault(vault_dir, index=True) as v:
        hits = v.search("valve price")
        assert hits and hits[0]["path"] == "decisioni/Prezzo valvola 2026.md"
        assert all("_superseded" not in h["path"] for h in v.search("price"))
        assert [h["path"] for h in v.search("delivery", "type:decision")] == ["decisioni/Consegna diretta.md"]


def test_index_lives_in_dot_mosaix_and_ignores_itself(vault_dir):
    Vault(vault_dir, index=True).close()
    assert (vault_dir / ".mosaix" / "index.sqlite").is_file()
    assert (vault_dir / ".mosaix" / ".gitignore").read_text(encoding="utf-8").strip().endswith("*")


def test_old_schema_is_rebuilt(vault_dir):
    Vault(vault_dir, index=True).close()
    con = sqlite3.connect(vault_dir / ".mosaix" / "index.sqlite")
    con.execute("UPDATE meta SET value='0' WHERE key='schema'")
    con.commit()
    con.close()
    with Vault(vault_dir, index=True) as v:
        assert v.index.stats["read"] == len(v)
