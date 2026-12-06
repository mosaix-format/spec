# mosaix

Python library for the [Mosaix Format](https://mosaix.io) — stdlib only, no dependencies.

## Install (editable)

```bash
pip install -e .
```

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

## Query (RFC 0002, draft)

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
The filter semantics and its corpus are in `rfcs/0002-queryable-vault.md` and `tests/query/`.

## Modules

| Module | Purpose |
|---|---|
| `parser.py` | `parse_note(path) → Note` |
| `validator.py` | `validate_note(note)`, `validate_vault(path) → Report` (errors, warnings, info, target) |
| `_audit.py` | the reference checker, copied verbatim from `audit_reference.py`: same codes, dossiers, 1.x/2.0 handling |
| `crud.py` | `create_note()`, `update_frontmatter()`, `delete_note()` (raises) |
| `graph.py` | `VaultGraph`: orphans, broken_links, components |
| `_yaml.py` | Minimal YAML parser (internal, extracted from audit_reference.py) |
| `query/` | `Vault`: query model (`model.py`), filter semantics (`filter.py`), one-line syntax (`syntax.py`), SQLite/FTS5 index (`index.py`) |
| `cli.py` | `mosaix check`, `query`, `triples`, `entities`, `index`, `sql`, `search` |

## License

MIT © 2026 Andrea Fiorino
