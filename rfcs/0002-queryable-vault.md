# RFC 0002 — The queryable vault

- **Status:** draft (GOVERNANCE §2). Q1 decided 2026-12-06; increment 1 implemented (§9)
- **Author:** Andrea Fiorino
- **Opened:** 2026-12-06
- **Target:** Mosaix Format 2.1.0 (MINOR) for the data model and filter semantics; tooling in `mosaix-format` (PyPI) and `mosaix_mcp`
- **Base:** 2.0 (RFC 0001, PR #14, merged)

## Summary

A Mosaix vault already *is* a database in everything but the query: every note is a record with typed CORE fields, the meta note is a schema (`domain_keys` with allowed values, `entity_types`, `relation_vocabulary`), `entities` and `relations` are a typed graph, `id` is a stable primary key (required from 2.0), `rev` tells when derived fields are stale, and a dossier's `criterion.filters` is a saved query nobody can run yet.

What is missing is (1) a **defined data model** that says how a vault maps to records, edges and triples, (2) **one filter semantics** that every tool evaluates the same way, and (3) **an index** so that a query does not re-parse every file. This RFC proposes all three, keeping the rule that the Markdown files are the only source of truth: the index is a disposable cache, never content.

Today the reference tools can do: substring/BM25 `search`, `list_notes` by one tag or one type. They cannot answer "decisions about Northline Foods, sourced, true as of 2026, not superseded", "who supplies what", "notes whose metadata is stale", or "which notes would join this dossier".

## 1. Principles

1. **Files are the database; the index is a cache.** Delete `.mosaix/` and nothing is lost. A vault without an index is still fully queryable (slower). This keeps non-custody (the customer's repo is the source of truth) and keeps hand-made vaults first-class.
2. **Same query, same set, in every tool.** Filters are normative (spec); ranking stays out of scope (§8 of the spec is unchanged for retrieval).
3. **The schema is the meta note.** No second schema file. Domain keys declared in the meta note become typed, filterable fields; undeclared keys are still queryable as text.
4. **Read first.** This RFC covers reading. Bulk writes driven by a query (e.g. "set `status: to-confirm` on all…") are a later RFC, because they must go through R8 (propose, not apply).
5. **Zero new runtime dependencies.** Python stdlib only (`sqlite3` with FTS5), as the checker today.

## 2. Data model (normative, spec §12 "Query model")

A conformant vault maps to five logical relations. Aliases (§3.1, §5.4) are resolved before mapping, so a query never sees `mcp_entita` or `tipo`.

| Relation | Rows | Columns |
|---|---|---|
| `notes` | one per note outside excluded folders | `id`, `path`, `title`, `type`, `status`, `updated`, `as_of`, `origin`, `question`, `summary`, `rev`, `rev_ok` (bool: `rev` matches body), `superseded` (bool), `is_meta`, every declared domain key, `body` |
| `tags` | one per (note, tag) | `note`, `tag` (hierarchical tags also expanded to prefixes: `dossier/cliente` → `dossier`) |
| `entities` | one per (note, entity) | `note`, `name`, `type` (canonical, after `entity_registry` aliases) |
| `relations` | one per (note, relation) | `note`, `from`, `type`, `to`, `from_type`, `to_type` (looked up from the same note's entities), `to_note` |
| `links` | one per resolved link | `src`, `dst`, `kind` (`link` · `fragment` · `member` · `wikilink`), `resolved` (bool) |

Notes:
- `superseded` follows R7 as the checker already computes it (`status: superseded`, `_superseded` copies). Every query excludes superseded notes unless it asks for them: the default view is "what is true now".
- An entity is identified by its name within the vault (case-insensitive, trimmed). Two notes naming `Northline Foods` talk about the same entity. That is what makes `relations` a vault-wide graph rather than per-note lists.
- **Note-to-note relations** (Q5, decided). A relation written `{target, type}`, or `{to, type}` without `from`, relates the note itself to another note: `from` is the note's title, `to` is the target, both typed `note`, `to_note` is the resolved path, and the target counts as a link. The full form is preferred; `mosaix_migrate.py --relations` rewrites the short one. For every relation, `triples` also returns `to_note` when `to` names a note. Entity-to-entity relations keep `{from, type, to}`. Spec 2.1 admits the form in §3.1; the checker should then report a target that does not resolve, like a broken link.
- Multi-valued domain keys (lists) behave like `tags`: a filter matches if any value matches.

## 3. Filter semantics (normative)

A query is a JSON object. All present keys must hold (AND); list values inside one key are OR. This is a strict superset of today's `dossier.criterion.filters` (`folders`, `types`, `entities`, `documents`), so **a dossier's criterion is a query**, and `update_dossier` can compute `members` instead of receiving them.

```json
{
  "types": ["decision"],
  "tags": ["mercato"],
  "folders": ["02-Mercato/"],
  "entities": ["Northline Foods"],
  "entity_types": ["company"],
  "relations": [{"type": "supplies", "to": "Northline Foods"}],
  "where": {"status": "sourced", "as_of": {">=": "2026-01-01"}, "client": "Northline"},
  "links_to": ["Offerta 2026-118"],
  "linked_from": ["Home"],
  "text": "valvola",
  "stale": false,
  "include_superseded": false
}
```

- `documents` selects notes naming one of the listed source documents, i.e. an entity of type `document` with that name. (Spec §6.1 lists the key without defining it.)
- `paths` selects notes by path, name or id, resolved like a link.
- An unknown key or operator is an error, never "no condition": a typo must not silently match the whole vault.
- `where` compares on `notes` columns and declared domain keys. Operators: `=` (default; a list value means `in`), `!=`, `<`, `<=`, `>`, `>=`, `in`, `exists`, `contains`. Equality ignores case. Dates compare as `YYYY-MM-DD` strings and a non-date value never matches a date comparison; numbers compare as numbers; anything else as text. A list-valued column matches when any of its values does.
- `text` is a match, not a ranking: notes whose title, summary, keywords or body contain all terms. Ranked retrieval stays `search`.
- `stale: true` selects notes whose `rev` no longer matches the body (metadata to re-enrich).
- Result: the set of matching notes. Order, projection and limit are tool options, not semantics.

A conformance corpus (`tests/query/`) pairs vaults with queries and expected sets, as `tests/` does for the checker.

## 4. Graph queries (normative semantics, tooling surface)

Two operations on the entity graph, both over non-superseded notes:

- **Triples:** `{"from": X?, "type": T?, "to": Y?}` → matching `(from, type, to, note)` rows. "Who supplies Northline?", "what does Mnemora depend on?".
- **Neighbourhood:** entity or note, `depth` 1–3, optional relation types → the reachable entities/notes with the path. "Everything within two hops of the 2SN hose." Edges are `relations` (typed), `mentions` (a note names an entity) and `links`, followed both ways; each result carries the direction of every step. A name that is a note (path, file name, id, or a title no other note shares) stands for that note, so an entity named like a note and the note are one node: in the bakery vault the supplier `Mulino Cerrina` and the note `Mulino Cerrina` are the same thing.

## 5. Index (reference implementation, non-normative)

- `.mosaix/index.sqlite` at the vault root, added to `.gitignore` by `mosaix init`. Tables mirror §2, plus an FTS5 table over title, summary, keywords, body.
- Incremental: per-file `(mtime, size, sha1)`; a refresh re-parses only changed files and drops deleted ones. Full rebuild on schema version change or `--rebuild`. Measured target: < 1 s for a 1,000-note vault on refresh.
- The MCP server refreshes before each query (cheap stat walk), and after its own writes.
- A tool without the index (another implementation, a hand-run script) evaluates the same filters by scanning files: the reference `mosaix` library ships both paths and the corpus runs against both.
- Optional, later: an embedding table for semantic search, keyed by `rev`, so vectors are recomputed only when a body changes (the Mnemora bench already caches embeddings this way).

## 6. Surfaces

**PyPI `mosaix-format` (library):**
```python
v = mosaix.Vault("path/to/vault")
v.query(types=["decision"], entities=["Northline Foods"], where={"status": "sourced"})
v.triples(type="supplies", to="Northline Foods")
v.neighbours("2SN hose", depth=2)
v.sql("SELECT type, count(*) FROM notes GROUP BY type")   # read-only connection
```

**CLI:**
```
mosaix index [--rebuild]
mosaix query 'type:decision entity:"Northline Foods" status:sourced as_of>=2026-01-01' [--json|--table] [--fields title,as_of]
mosaix triples --type supplies --to "Northline Foods"
mosaix sql "SELECT …"
```
The one-line syntax is sugar that compiles to the §3 JSON (`key:value`, `key>=value`, `-key:value` for `!=`, quoted values, bare words → `text`). It is not normative.

**MCP (`mosaix_mcp`):** three new read tools, documented in MCP-TOOL-SURFACE.md:
- `query` — §3 filter + `fields`, `order_by`, `limit` (default 50) → rows with `path`, `title` and requested fields. No bodies, to protect the context budget; the agent then calls `read_note` / `compose`.
- `triples` — §4.
- `neighbours` — §4.
`sql` is **not** exposed over MCP by default (`--allow-sql` flag): a model writing SQL against an internal schema couples agents to the index layout, which is exactly what §2 avoids.

**Dossiers:** `update_dossier` gains `recompute: true`: evaluates `criterion.filters` with the §3 engine, sets `members`, never touches `added`/`excluded` (§6.1 rules), updates `members_rev`. A checker info finding can report dossiers whose stored `members` differ from the computed set.

## 7. Code layout

Today `_audit.py` is vendored in three places and must be re-copied by hand. The query engine should not repeat that: it lives once, in `mosaix-py/src/mosaix/query/`, and `mosaix_mcp` depends on the `mosaix-format` package. The checker stays standalone (`audit_reference.py`, no dependencies) because the GitHub Action and the skill run it as a single file.

## 8. Spec impact (2.1, MINOR)

- New §12 "Query model": §2 and §3 of this RFC; §4 semantics.
- §3.1: `relations` admits the note-to-note form `{target, type}` (§2, Q5).
- §6.1: `criterion.filters` defined as a §3 query (existing four keys unchanged; new keys allowed).
- §8 "Out of scope": ranking, indexing and storage of indexes stay out; filtering is in.
- `spec.yaml`: query keys and operators. No new errors; one info code for dossiers out of sync with their criterion.
- Non-breaking: no vault changes meaning or verdict.

## 9. Increments

1. **Done (2026-12-06).** Data model + filter engine (scan path) in the library (`mosaix-py/src/mosaix/query/`), corpus (`tests/query/`, 28 cases + 3 rejected), CLI `query` / `triples` / `entities`, MCP `query` / `triples` / `entities`. The MCP server finds the engine in the installed package or, in a clone, in `mosaix-py/src`.
2. **Done (2026-12-06).** SQLite index with incremental refresh (size+mtime, then sha1; only changed files are parsed), FTS5 with BM25 (title ×4, summary and keywords ×2); `Vault(path, index=True)`, `.sql()`, `.search()`; CLI `index`, `sql`, `search`; MCP `--index` and `--allow-sql` (adds the `sql` tool). The index directory carries its own `.gitignore`. Measured on a synthetic 2,000-note vault: full scan 0.3 s, cold index 0.7 s, warm refresh 0.25 s, search 5 ms. At this size the index buys SQL and ranked search, not load time: building the records dominates, not parsing. Filters are still evaluated on the records, so the corpus passes unchanged against the index (tested).
3. **Done (2026-12-06).** Graph: `triples` (increment 1) and `neighbours` (library, CLI `mosaix neighbours`, MCP).
4. **Done (2026-12-06).** Dossier `recompute`: library `Vault.dossier_members()` (computed vs stored, `missing`, `extra`), MCP `update_dossier(recompute=true)` (never touches `added`/`excluded`). Spec 2.1 text (it/en) as a draft: `Mosaix-Format-v2.1.{en,it}.md`, with the query model as §4.1 (not a new §12, so the numbering of §12 Provenance, cited by the example vault and the site, stays). `spec.yaml` and the site stay at 2.0 until 2.1 is released: the site publishes them as they are on `main`. Not yet: the checker info code for dossiers out of sync (needs the engine inside the single-file checker), the site.
5. (Later RFC) embeddings table; query-driven proposals for bulk edits under R8.

## 10. Open questions

- **Q1. Decided 2026-12-06 (author):** JSON filter normative, one-line syntax as CLI sugar, SQL only as a local power tool.
- **Q2.** Is filtering normative (spec 2.1) or tooling only?
- **Q3.** Entity identity by name across notes (proposed), or require an entity registry with ids before entities join across notes?
- **Q4.** Should `mosaix_mcp` depend on the PyPI package (proposed), or stay a zero-install folder?

- **Q5. Decided 2026-12-06 (author):** relations written `{target, type}` stay readable as note-to-note relations (§2), and vaults are migrated to the full form `{from: <note title>, type, to}` (`mosaix_migrate.py --relations`, also a step of `--to 2.0`). The Mnemora vault is migrated.

## Appendix — what the current vaults hold (measured 2026-12-06)

| Vault | Notes | Entity mentions | Relations | Links |
|---|---|---|---|---|
| example-vault | 49 | 57 | 9 | 149 |
| example-vault-bakery | 27 | 39 | 15 | 97 |
| Mnemora | 71 | 147 | 19 | 224 |

Of the 19 relations in Mnemora, 14 are written as `{target, type}`: a note-to-note relation with no `from`, which §3.1 does not define and the checker does not flag. Q5: the engine reads them as note-to-note relations and the migrator rewrites them to the full form; all 19 are queryable either way.

Relations are still sparse: the graph queries are worth less than the record filters until enrichment writes more relations. The Mnemora vault also shows why the index must be built by the same parser as the checker: one note without a closing `---` today turns body sentences into frontmatter keys.
