"""The server uses the `mosaix-format` library for what must exist once: the reference checker,
the query engine, safe writes and the vault-level write rules. Installed package first; from a
clone of the repository, the sibling `mosaix-py/src`."""
from __future__ import annotations

import sys
from pathlib import Path


def ensure_library() -> None:
    try:
        import mosaix  # noqa: F401
        return
    except ImportError:
        pass
    src = Path(__file__).resolve().parent.parent / "mosaix-py" / "src"
    if (src / "mosaix" / "__init__.py").is_file():
        sys.path.insert(0, str(src))
        return
    raise ImportError("The Mosaix MCP server needs the mosaix-format library: pip install 'mosaix-format>=2.1'")
