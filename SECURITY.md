# Security policy

## Supported versions

| Component | Supported |
|---|---|
| `mosaix-format` (PyPI) | latest 2.x release |
| `mosaix_mcp` reference server | `main` and the latest tag |
| `audit_reference.py` | `main` and the latest tag |

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's [private vulnerability reporting](https://github.com/mosaix-format/spec/security/advisories/new), or write to andrea@alfagomma.dev.

Relevant reports include a path outside the vault being read or written by the MCP server or the library, a crafted note that makes a tool execute code, and a `sql` tool call that writes despite being read-only. You should hear back within a week.

The checker and the library read files and open no network connection; the MCP server writes only with `--writable`.
