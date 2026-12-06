"""The library's checker is a verbatim copy of the repository's audit_reference.py."""
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent / "audit_reference.py"
VENDORED = Path(__file__).parent.parent / "src" / "mosaix" / "_audit.py"


@pytest.mark.skipif(not ROOT.exists(), reason="outside the spec repository")
def test_vendored_checker_matches_reference():
    assert VENDORED.read_bytes() == ROOT.read_bytes(), (
        "src/mosaix/_audit.py differs from audit_reference.py: cp ../audit_reference.py src/mosaix/_audit.py")
