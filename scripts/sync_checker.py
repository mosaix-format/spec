#!/usr/bin/env python3
"""Copy the reference checker to the places that ship it. Standard library only.

`audit_reference.py` at the repository root is the only file to edit. The copies below are
generated from it, byte for byte:

    mosaix-py/src/mosaix/_audit.py                     the library (and, through it, the MCP server)
    skill/mosaix-audit/scripts/audit_reference.py      the audit skill
    site/audit_reference.py                            the download on the site
    site/skill/mosaix-audit/scripts/audit_reference.py the skill as served by the site

    python scripts/sync_checker.py           # write the copies
    python scripts/sync_checker.py --check   # exit 1 and list the copies that differ (CI)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "audit_reference.py"
COPIES = (
    "mosaix-py/src/mosaix/_audit.py",
    "skill/mosaix-audit/scripts/audit_reference.py",
    "site/audit_reference.py",
    "site/skill/mosaix-audit/scripts/audit_reference.py",
)


def stale(root: Path = ROOT) -> list[str]:
    """The copies that are missing or differ from the source."""
    src = (root / "audit_reference.py").read_bytes()
    return [c for c in COPIES if not (root / c).is_file() or (root / c).read_bytes() != src]


def sync(root: Path = ROOT) -> list[str]:
    """Write every stale copy; return the ones written."""
    src = (root / "audit_reference.py").read_bytes()
    written = stale(root)
    for c in written:
        dst = root / c
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src)
    return written


def main(argv: list[str]) -> int:
    if "--check" in argv:
        bad = stale()
        for c in bad:
            print(f"differs from audit_reference.py: {c}")
        if bad:
            print("run: python scripts/sync_checker.py")
        return 1 if bad else 0
    for c in sync():
        print(f"written: {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
