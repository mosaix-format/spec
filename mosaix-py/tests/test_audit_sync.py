"""Every shipped copy of the checker is generated from the repository's audit_reference.py (#30)."""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
SCRIPT = REPO / "scripts" / "sync_checker.py"


def _sync_checker():
    spec = importlib.util.spec_from_file_location("sync_checker", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(not SCRIPT.exists(), reason="outside the spec repository")
def test_every_copy_matches_reference():
    stale = _sync_checker().stale(REPO)
    assert not stale, f"differ from audit_reference.py: {stale}; run: python scripts/sync_checker.py"


@pytest.mark.skipif(not SCRIPT.exists(), reason="outside the spec repository")
def test_sync_writes_the_copies(tmp_path):
    mod = _sync_checker()
    (tmp_path / "audit_reference.py").write_text("# checker\n", encoding="utf-8")
    assert sorted(mod.sync(tmp_path)) == sorted(mod.COPIES)
    assert mod.stale(tmp_path) == []
    assert mod.sync(tmp_path) == []
