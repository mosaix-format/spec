# mosaix-format

**Query a folder of Markdown notes like a database.** The Python library, checker, CLI and MCP server for the [Mosaix Format](https://mosaixformat.org): an open format for knowledge vaults made of atomic, self-describing Markdown notes that machines retrieve one at a time and people read as documents.

[![PyPI](https://img.shields.io/pypi/v/mosaix-format)](https://pypi.org/project/mosaix-format/) [![Python](https://img.shields.io/pypi/pyversions/mosaix-format)](https://pypi.org/project/mosaix-format/) [![Spec v2.1](https://img.shields.io/badge/spec-v2.1-1f1f1f)](https://github.com/mosaix-format/spec/blob/main/Mosaix-Format-v2.1.en.md) [![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](https://github.com/mosaix-format/spec)

- **Standard library only**, no dependencies, Python 3.10+.
- **Check** a vault with the reference checker: same verdict as `audit_reference.py`.
- **Query** it: filters on types, tags, entities, typed relations and any frontmatter key; triples; a graph of neighbours; an optional SQLite + FTS5 index that is only a cache.
- **Serve** it to an agent: the reference MCP server is included (`mosaix-mcp`, or `uvx mosaix-format mcp` with nothing installed).
- The files stay the source of truth: nothing is written unless you ask for the index.

Website: [mosaixformat.org](https://mosaixformat.org) · Specification: [v2.1](https://github.com/mosaix-format/spec/blob/main/Mosaix-Format-v2.1.en.md) · Source and issues: [github.com/mosaix-format/spec](https://github.com/mosaix-format/spec) · Example vault: [mosaix-bakery-vault.zip](https://mosaixformat.org/mosaix-bakery-vault.zip)

## Install

```bash
pip install mosaix-format
```

From a clone, for development: `pip install -e mosaix-py`.

## Usage

```python
from mosaix import parse_note, validate_vault, VaultGraph

note = parse_note("path/to/note.md")
print(note.title, note.id)

report = validate_vault("path/to/vault")
print(report.conformant, len(report.errors))

g = VaultGraph("path/to/vault")
print(g.orphans())
print(g.components())
```

## CLI

```bash
mosaix check <vault_dir>
mosaix check <vault_dir> --json
mosaix check <vault_dir> --check-rev --exclude=exports
mosaix check <vault_dir> --target=2.0     # check a 1.x vault against 2.0
```

Exit codes: `0` clean · `1` errors · `2` warnings only.

From 2.0.0 the library checks a vault with the reference checker itself, so it gives the same verdict, dossiers (§6.1) included. A vault that declares `mosaix: "1.x"` in its meta note is checked with the 1.x rules; `report.would_fail_2_0` says how far it is from 2.0.

## Query (§4.1, RFC 0002)

A vault read as a database: the files stay the source of truth, nothing is written.

```python
from mosaix import Vault

v = Vault("path/to/vault")
v.query({"types": ["decision"], "entities": ["Northline Foods"],
         "where": {"status": "sourced", "as_of": {">=": "2026-01-01"}}},
        fields=["status", "as_of"], order_by="-as_of", limit=20)
v.query('type:decision entity:"Northline Foods" status:sourced as_of>=2026-01-01')   # same query
v.triples(type="supplies", to="Northline Foods")
v.entities(type="company")
v.neighbours("Northline Foods", depth=2, via=["relations", "links"])   # what is around it
v.dossier_query("Cliente — Northline Foods")   # a dossier's criterion.filters, as a query

with Vault("path/to/vault", index=True) as v:  # cache in .mosaix/index.sqlite; refresh reads only changed files
    v.search("valve price", "type:decision")      # ranked full text (FTS5, BM25), inside a query
    v.sql("SELECT type, count(*) FROM notes WHERE superseded = 0 GROUP BY type")   # read-only
```

```bash
mosaix query <vault> 'type:decision -status:sourced' --fields status,updated --order-by=-updated
mosaix query <vault> --filter '{"relations": [{"type": "supplies"}]}' --json
mosaix query <vault> 'tag:cliente' --count
mosaix query <vault> 'type:decision valve' --explain       # print the JSON filter
mosaix triples <vault> --type supplies
mosaix entities <vault> --type company
mosaix neighbours <vault> "Forno Vialetto" --via relations --type supplies
mosaix index <vault> [--rebuild]                          # build/refresh .mosaix/index.sqlite
mosaix search <vault> "valve price" --in 'type:decision'
mosaix sql <vault> "SELECT tag, count(*) FROM tags GROUP BY tag"
```

The index is a cache: delete `.mosaix/` and nothing is lost. Its tables (`notes`, `tags`, `keywords`, `fields`, `entities`, `relations`, `links`, `notes_fts`) are a convenience for SQL, not part of the format.

One-line syntax: `type:` `tag:` `folder:` `entity:` `etype:` `doc:` `links:` `from:` `path:` (repeat = OR) ·
`rel:TYPE`, `rel:TYPE>TO`, `rel:FROM>TYPE>TO` · `has:KEY` · `stale:true` · `superseded:include` ·
`KEY:VALUE`, `-KEY:VALUE`, `KEY!=VALUE`, `KEY>=VALUE` (`>` `<` `<=`), `KEY~TEXT` · other words = text.
The filter semantics are §4.1 of the [specification](https://github.com/mosaix-format/spec/blob/main/Mosaix-Format-v2.1.en.md) and [RFC 0002](https://github.com/mosaix-format/spec/blob/main/rfcs/0002-queryable-vault.md); the [query corpus](https://github.com/mosaix-format/spec/tree/main/tests/query) says what each query must return.

## MCP server

The reference MCP server (JSON-RPC over stdio, standard library only) is in the package. Read-only unless you pass `--writable`.

```bash
uvx mosaix-format mcp /path/to/vault --index      # nothing to install
mosaix-mcp /path/to/vault --index                 # after pip install mosaix-format
```

Claude Desktop, Claude Code, Cursor, VS Code or any MCP client:

```json
{
  "mcpServers": {
    "mosaix": {
      "command": "uvx",
      "args": ["mosaix-format", "mcp", "/path/to/vault", "--index"]
    }
  }
}
```

Tools: `read_note`, `search`, `list_notes`, `query`, `triples`, `entities`, `neighbours`, `compose`, `check`, dossiers, and with `--writable` `write_note`, `move_note`, `delete_note` (validated, atomic, with `if_version`). Full list: [mosaix_mcp/README.md](https://github.com/mosaix-format/spec/blob/main/mosaix_mcp/README.md).

<!-- mcp-name: io.github.mosaix-format/mosaix -->

## Modules

| Module | Purpose |
|---|---|
| `parser.py` | `parse_note(path) → Note` |
| `validator.py` | `validate_note(note)`, `validate_vault(path) → Report` (errors, warnings, info, target) |
| `_audit.py` | the reference checker, generated from `audit_reference.py` by `scripts/sync_checker.py` (do not edit it here): same codes, dossiers, 1.x/2.0 handling. The MCP server's `check` uses it too |
| `crud.py` | `create_note()`, `update_frontmatter()`, `write_batch()` (several notes, all or none), `stable_id()` (a ULID-shaped id derived from a key, the same on every run), `delete_note()` (raises). Safe writes: vault lock, checked against the vault first (no duplicate `id`, no unresolved link: `VALIDATION_ERROR`), atomic, `if_version` (`CONFLICT`) |
| `safe_io.py` | Atomic writes, the vault lock (`.mosaix/write.lock`) and the journal that makes a multi-file change all or nothing. Shared with the MCP server |
| `vault_writes.py` | The vault-level rules checked before a write (E020, E006, E008, E009, E011), `if_version`, vault root discovery. Shared with the MCP server |
| `graph.py` | `VaultGraph`: orphans, broken_links, components |
| `_yaml.py` | Minimal YAML parser (internal, extracted from audit_reference.py) |
| `query/` | `Vault`: query model (`model.py`), filter semantics (`filter.py`), one-line syntax (`syntax.py`), SQLite/FTS5 index (`index.py`) |
| `read.py` | What a model is sent: query records as text, leaving out what was not asked (`rows_text`), a note read directly as its body plus status, source and conflicts (`note_text`), the meta note without its bookkeeping (`meta_text`). Queries and extraction stay structured |
| `cli.py` | `mosaix check`, `query`, `triples`, `entities`, `index`, `sql`, `search`, `export`, `questions`, `reconcile`, `resolve`, `diff-source`, `extract-tables` |
| `export_chunks.py` | `mosaix export --chunks`: the vault as text chunks for a vector index, one JSON line per note (`id`, `rev`, `version`, `text`, `metadata` with `status` and `has_conflict`); both values of a conflict are in the text with their sources; `--changed-since` for incremental updates. Embeds nothing |
| `extract_tables.py` | `mosaix extract-tables`: the Markdown tables of a document as CSV files with where each row was (`_document`, `_heading`, `_table`, `_line`), a column from a declared regular expression, and a digit check against another text of the same document. No model |
| `export_okf.py` | `mosaix export --okf`: one-way, lossy export as an Open Knowledge Format v0.3 bundle |
| `reconcile/` | Join tabular sources (CSV, JSON records, Markdown tables) by a mapping file: `load_mapping`, `plan` (pure, writes nothing: values by source, conflicts, decisions, join problems), `apply` (one note per record through the safe writes, ledger entries, checker), the precision rule (`values.differs`), the table readers, `resolve` (a person's decision: who, why, which source kept, written in the ledger; the earlier note kept as a superseded version; honoured by the next run until a source changes). A join the key does not decide is reported, never guessed. `diff` and `apply_diff` (what changed in the sources since the vault was written, value by value; applied with the earlier note kept as a superseded version; a record gone from the source is entered in the ledger, never deleted). CLI: `mosaix reconcile`, `mosaix resolve`, `mosaix diff-source` |
| `query/suggest.py` | What to try when a query or a search finds nothing (`query_hints`, `search_hints`) |
| `questions.py` | Open questions (ledger entries, `to-confirm` notes), grouped by entity or by sources; output only |

## License

MIT © 2026 Andrea Fiorino. The specification itself is CC BY-SA 4.0.
