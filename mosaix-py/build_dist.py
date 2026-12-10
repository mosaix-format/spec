"""Build the mosaix-format sdist and wheel, with the MCP server inside.

The reference MCP server lives at the repository root (`mosaix_mcp/`), where
`python -m mosaix_mcp` runs from a clone. The PyPI package ships it too, so that
`pip install mosaix-format` gives `mosaix-mcp` and `uvx mosaix-format mcp` works.
This script copies it into `src/` (ignored by git), regenerates `src/mosaix/_audit.py`
from `audit_reference.py` (scripts/sync_checker.py) and runs `python -m build`.

    python mosaix-py/build_dist.py            # from anywhere; output in mosaix-py/dist/
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "mosaix_mcp"
DST = HERE / "src" / "mosaix_mcp"


def sync() -> None:
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))


def sync_checker() -> None:
    script = HERE.parent / "scripts" / "sync_checker.py"
    if subprocess.call([sys.executable, str(script)]) != 0:
        raise SystemExit("scripts/sync_checker.py failed")


def main() -> int:
    sync_checker()
    sync()
    return subprocess.call([sys.executable, "-m", "build", str(HERE)])


if __name__ == "__main__":
    sys.exit(main())
