"""Entry point: python -m mosaix_mcp [vault_path] [--writable] [--verbose] [--index] [--allow-sql]

Installed from PyPI (`pip install mosaix-format`) the same server is `mosaix-mcp`, `mosaix mcp`,
or `uvx mosaix-format mcp` with nothing installed.

--index      keep the query cache in <vault>/.mosaix/index.sqlite (RFC 0002 §5)
--allow-sql  expose the read-only `sql` tool (implies --index)
"""
from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    vault_args = [a for a in args if not a.startswith("--")]
    vault_path = None
    if vault_args:
        vault_path = Path(vault_args[0]).expanduser().resolve()
        if not vault_path.is_dir():
            print(f"mosaix-mcp: vault directory not found: {vault_path}", file=sys.stderr)
            sys.exit(1)
    writable = "--writable" in args
    verbose = "--verbose" in args
    from .server import run
    run(vault_path, writable=writable, verbose=verbose,
        use_index="--index" in args, allow_sql="--allow-sql" in args)


if __name__ == "__main__":
    main()
