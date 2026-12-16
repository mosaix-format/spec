"""Entry point: python -m mosaix_mcp [vault_path] [--writable] [--verbose] [--index] [--allow-sql]

Installed from PyPI (`pip install mosaix-format`) the same server is `mosaix-mcp`, `mosaix mcp`,
or `uvx mosaix-format mcp` with nothing installed.

--index      keep the query cache in <vault>/.mosaix/index.sqlite (RFC 0002 §5)
--allow-sql  expose the read-only `sql` tool (implies --index)
--profile lite  expose 4 tools (search, read_note, query, write_note) instead of the full set;
             also MOSAIX_MCP_PROFILE=lite
"""
from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    from .surface import profile_from
    try:
        profile = profile_from(args)
    except ValueError as exc:
        print(f"mosaix-mcp: {exc}", file=sys.stderr)
        sys.exit(2)
    skip = {i + 1 for i, a in enumerate(args) if a == "--profile"}
    vault_args = [a for i, a in enumerate(args) if not a.startswith("--") and i not in skip]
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
        use_index="--index" in args, allow_sql="--allow-sql" in args, profile=profile)


if __name__ == "__main__":
    main()
