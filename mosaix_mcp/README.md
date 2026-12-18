# Mosaix Reference MCP Server

Minimal, stdlib-only Python MCP server for [Mosaix Format](../Mosaix-Format-v2.1.en.md) vaults.

**No dependencies** — Python 3.10+ standard library only.  
**Read-only by default** — writes require `--writable`.  
**~430 lines** across four files.

## Install

```bash
uvx mosaix-format mcp /path/to/vault       # nothing to install (uv)
pip install mosaix-format                  # gives the `mosaix-mcp` command and the query tools
```

From a clone of the repository, `python -m mosaix_mcp` runs the same server with no install.

## Usage

```bash
# Installed: mosaix-mcp takes the same arguments as python -m mosaix_mcp
mosaix-mcp /path/to/vault --index

# Start without a vault — choose which vault to load via switch_vault tool
python -m mosaix_mcp --writable

# Start with a default vault (still switchable at runtime)
python -m mosaix_mcp /path/to/vault --writable

# Read-only (safe default, no --writable)
python -m mosaix_mcp /path/to/vault

# Query tools with the index cache (<vault>/.mosaix/index.sqlite), and the read-only sql tool
python -m mosaix_mcp /path/to/vault --index
python -m mosaix_mcp /path/to/vault --allow-sql

# 4 tools instead of the full set (search, read_note, query, write_note); also MOSAIX_MCP_PROFILE=lite
python -m mosaix_mcp /path/to/vault --writable --profile lite

# Verbose error output on stderr
python -m mosaix_mcp /path/to/vault --verbose
```

## Tools

| Tool | Description |
|---|---|
| `switch_vault` | Load or switch to a different vault at runtime — re-indexes the new path |
| `reindex` | Rebuild the in-memory index from disk — needed after writes made outside the server |
| `read_note` | Read a note — returns parsed frontmatter (JSON) and body |
| `history` | Version chain of a note, following the R7 supersession arcs — metadata only |
| `write_note` | Write a validated note; applies R7 supersede if file exists (requires `--writable`) |
| `move_note` | Move or rename a note, rewriting every incoming wikilink and `links` entry |
| `delete_note` | Delete a note; refuses if other notes link to it unless `force: true` |
| `search` | Case-insensitive substring search across summary, keywords, title (or any field) |
| `compose` | Assemble a `type: document` note or a dossier (§6.1) from its fragments |
| `list_dossiers` | List the dossiers (§6.1): kind, basis, criterion, number of notes, stale flag |
| `read_dossier` | One dossier with its resolved notes (members + added − excluded): title, path, summary, status |
| `update_dossier` | Change a dossier (add, exclude, new members, criterion, basis) and save it as a new version (R7) |
| `check` | Run the §10 check with the reference checker, by the version the vault declares (or `target`) |
| `list_notes` | List notes with optional `tag` / `type` filter, sorted by `updated` |
| `query` | Query the vault as a database (RFC 0002): JSON `filter` or one-line `q`, returns rows, never bodies. Needs the `mosaix-format` library (found automatically in a clone) |
| `triples` | Typed relations across the vault as `(from, type, to, note)` |
| `entities` | Entities named in the vault and the notes naming them |
| `neighbours` | Notes and entities within 1–3 hops of a note or an entity (relations, mentions, links) |
| `sql` | Read-only SQL on the index; listed only with `--allow-sql` |

### `read_note`

```json
{"path": "spec/§3 The note.md"}
```

Returns `{frontmatter: {...}, body: "...", path: "..."}`.  
Accepts relative paths from vault root or bare stem names (`§3 The note`).
`view: "lite"` returns text instead: the body, `status` when not the vault's default,
`source_ref` and, only when the sources disagree, each value with its source. It has no `version`:
read with the default `view: "full"` before `write_note`.

### `history`

```json
{"path": "notes/my-topic.md"}
```

Returns the version chain of a note: follows `superseded_by` forwards and backwards (every
note that points to this one), resolving each arc by stem or by ULID `id`. Metadata only —
`id`, `updated`, `status`, `title`, `superseded_by`, `current` — sorted oldest first, capped
at 50 entries, with `chain_length`. The bodies are not included: read them with `read_note`
when you need one.

```json
{"path": "notes/my-topic.md", "chain_length": 2,
 "chain": [{"stem": "my-topic_001", "status": "superseded", "superseded_by": "my-topic", …},
           {"stem": "my-topic", "status": "", "current": true, …}]}
```

### `write_note`

```json
{
  "path": "notes/my-topic.md",
  "frontmatter": {
    "title": "My topic",
    "updated": "2026-01-01",
    "tags": ["research"],
    "summary": "...",
    "keywords": ["a", "b", "c", "d", "e", "f"],
    "rev": "abc123def456"
  },
  "body": "# My topic\n\n..."
}
```

Validates §10 rules **and the vault** before writing, and writes nothing if a check fails
(`VALIDATION_ERROR:`): the `id` must not be on another live note (E020), and every `links`
entry, body wikilink and `fragments` entry must resolve (E006, E008, E009, E011).
`allow_unresolved_links: true` lets a draft link to notes not written yet; a duplicate `id` is
refused anyway. Returns `{path, created, superseded, overwritten, version}`.  
If the target already exists, the old file is renamed `<stem>_superseded.md` with
`status: superseded` and `superseded_by: <id of the new version>` added to its frontmatter —
unless `supersede` is `false`, in which case the file is overwritten **in place**, with no
copy: use it for corrections that do not deserve a version (typos, formatting).

**A new version is a new note, and carries a new `id`.** R7 copies the previous frontmatter
verbatim, so if the caller reuses the old ULID the two versions share it and `superseded_by`
becomes ambiguous. Generate a fresh ULID for the new version; `history` resolves the chain
either way (it prefers the live note over a retired copy), but the distinct id is what makes
the arc unambiguous and rename-proof.

```json
{"path": "notes/my-topic.md", "frontmatter": {…}, "body": "…", "supersede": false}
```

#### Safe writes

- **Atomic.** Every file is written to a temporary file in the same folder and renamed over the
  target: a reader, or a crash, sees the old note or the new one, never half of it.
- **All or nothing.** A change that touches several files (`write_note` with R7, `move_note`)
  saves the original bytes in `.mosaix/journal.json` first. If a step fails, every file is put
  back; if the process dies, the next server that opens the vault (or the next write) puts them
  back.
- **Concurrent writers.** `read_note` returns `version` (a hash of the file). Pass it back as
  `if_version` to `write_note`, `move_note`, `delete_note` or `update_dossier`: if the file
  changed since, the server refuses with `CONFLICT:` and writes nothing; read again, merge,
  retry. Without `if_version` the write is unconditional. Every write also holds an
  inter-process lock (`.mosaix/write.lock`), so two server processes on one vault never
  interleave their changes; a writer that waits more than 10 s (`MOSAIX_LOCK_TIMEOUT`) gets
  `CONFLICT:`.
- Paths are kept inside the vault; `.mosaix/` is the server's own folder, never a note.

### `move_note`

```json
{"from": "Product/Hydraulic hoses.md", "to": "Product/Hoses/Hydraulic hoses.md"}
```

Moves or renames a note and rewrites every incoming reference: wikilinks in bodies
(`[[stem]]`, with alias, anchor or folder prefix), entries in `links:` and `fragments:`, a
dossier's `members`, `added` and `excluded`, note-to-note relations `{target, type}`, and
`superseded_by` arcs written by stem or path. The destination must not already exist, and its
name must not already belong to another note. All the files change together or none does (see
*Safe writes*). Returns `{from, to, updated_refs, version}`. It does **not** version the note:
use `write_note` for that.

```json
{"from": "Product/Hydraulic hoses.md", "to": "Product/Hoses/Hydraulic hoses.md", "updated_refs": 3}
```

### `delete_note`

```json
{"path": "Product/Obsolete widget.md", "force": false}
```

Deletes the note file. If other notes link to it, the server refuses with
`PERMISSION_DENIED` unless `force` is `true`. Forcing leaves dangling references, which the
checker reports as `E009`. Per R7, prefer marking a note `status: superseded` over deleting
it: deletion is not recoverable.

```json
{"path": "Product/Obsolete widget.md", "deleted": true, "incoming_refs": 0}
```

### `search`

```json
{"query": "atomic notes", "field": "summary"}
```

`field` is optional. Without it, searches `summary + keywords + title`.  
Allowed values: `summary`, `keywords`, `entities`, `title`, `body`.  
Returns up to 20 results: `[{path, title, summary, score}]`.  
`format: "text"` (also on `query` and `list_notes`) returns one line per note, each value after
its field name, instead of JSON: shorter for a model to read. When the query is exactly a note's
title, the other hits come as titles only.  
Retired notes (`status: superseded`) are **excluded by default** — they are history, not
current content. Pass `include_superseded: true` to search them too, or use `history` to see
a note's version chain.

### `compose`

Assembles a `type: document` note by concatenating its `fragments` bodies, separated by a blank line with three dashes.

**Modes:**
- **`text`** (default): Unchanged behavior. Returns `{path, title, fragments: [...], composed_text: "..."}`.
- **`structure`**: Returns `{path, title, fragments: [{stem, rel, title, bytes, words}], total_bytes, total_words}` without the text content.
- **`file`**: Writes the composed document to `<vault>/_composed/<stem>.txt` and returns `{path, title, fragments: [...], composed_path, bytes, sha256}`.

**Parameters:**
- `fragments`: A list of fragment stems to include (e.g., `["stem1", "stem2"]`). If omitted, all fragments are used.
- `mode`: Must be one of "text", "structure", or "file". Unknown modes raise a `ValueError`.

**Examples:**

### `list_dossiers` / `read_dossier`

A dossier (spec §6.1) is a note in `_dossier/` with a `dossier` map: `kind`, `criterion.description`
(plus optional `filters`) and `basis` (`document`, `model`, `owner`; called `origin` before 2.0, still read). Its notes are
`members` + `added` − `excluded`; an exclusion is a decision no automated step undoes. Italian aliases
(`tipo`, `criterio`, `descrizione`, `membri`, `aggiunte`, `esclusioni`, `link_esterni`, …) are read
as canonical, so dossiers written by vault-mcp work unchanged.

- `list_dossiers({kind?})` → `[{path, title, kind, basis, origin, criterion, notes, stale, updated}]` (`origin` repeats `basis` for 1.x clients; superseded versions are not listed)
- `read_dossier({path})` → `{path, title, summary, kind, basis, origin, criterion, added, excluded, external_links, notes: [{stem, path, title, summary, status}], stale}`

`compose` on a dossier uses the resolved notes, not a possibly stale `fragments` list. `check`
reports E016 (no `kind` / criterion), E017 (an excluded note listed), W010 (stale), W011 (unknown basis), W012 (`origin` still written).

### `update_dossier`

`update_dossier({path, members?, add?, exclude?, unexclude?, remove_added?, criterion?, basis?, supersede?})`
recomputes `fragments` = `links` = members + added − excluded (existing notes only), refreshes
`members_rev` and `updated`, and writes the dossier as a new version: the previous one is kept as
`*_superseded.md` with the same `id`, so links by id keep pointing at the current one. The body is never
touched. `unexclude` is for a person's explicit request only: an exclusion is a decision.

From 2.0, `write_note` also gives a note without `id` one (the id of the version it replaces, or a new ULID),
and rejects a malformed `id`, `question`, `origin` or `as_of`, and a dossier without kind or criterion.

### `check`

```json
{}                            // full vault
{"path": "spec/§3 The note.md"}  // single note
```

Returns `{errors: [{id, message}], warnings: [{id, message}], notes_checked, conformant}`.  
Covers E001–E015 and W003–W004 from §10. The `id` field matches the spec code
(e.g. `"E002"`, `"W003"`).

Notes marked `status: superseded`, or whose filename carries the `_superseded` suffix, are
exempt from **E007**: R7 creates them without incoming links by construction, so flagging
them as orphans would be a false positive.

### `list_notes`

```json
{"tag": "synthesis"}
{"type": "document"}
{}
```

Returns `[{path, title, type, tags, updated}]` sorted by `updated` descending.  
Retired notes are **excluded by default**; pass `include_superseded: true` to list them.

### `switch_vault`

```json
{"vault_path": "/absolute/path/to/your/vault"}
```

Re-indexes the vault at the given path. All subsequent tool calls operate on
this vault until you call `switch_vault` again. Returns `{vault, notes_indexed, writable}`.

### `reindex`

```json
{}
```

Rebuilds the in-memory index from disk. The server indexes once at `switch_vault` and updates
the index only for notes it writes itself, so after any write made outside the server — or
after R7 renames a previous version to `*_superseded.md` — `check`, `search` and `list_notes`
describe a stale vault. Call `reindex` before trusting them again. Returns
`{vault, notes_indexed, reindexed}`.

## Claude Desktop config

Start **without** a hardcoded vault — choose which vault to load at the beginning
of each conversation via `switch_vault`:

```json
{
  "mcpServers": {
    "mosaix": {
      "command": "python",
      "args": ["-m", "mosaix_mcp", "--writable"],
      "cwd": "/path/to/repo/spec"
    }
  }
}
```

Or start with a default vault (still switchable at runtime):

```json
{
  "mcpServers": {
    "mosaix": {
      "command": "python",
      "args": ["-m", "mosaix_mcp", "/absolute/path/to/your/vault", "--writable"],
      "cwd": "/path/to/repo/spec"
    }
  }
}
```

The `cwd` must point to the directory where `mosaix_mcp/` lives, or add it
to `PYTHONPATH`.

## Design notes

- **Transport**: JSON-RPC 2.0 over stdio, newline-delimited (one JSON object per line).
  No HTTP, no SSE, no external MCP SDK.
- **Parser**: minimal YAML subset — flat scalars, inline lists, block list-of-dicts.
  Sufficient for all Mosaix frontmatter structures; no general YAML needed.
- **Aliases**: Italian key aliases (`titolo`, `riassunto`, …) are accepted transparently,
  same as the reference checker.
- **Check**: the reference checker, imported from the `mosaix-format` library
  (`mosaix._audit`, generated from `audit_reference.py`): same codes and verdict.
  From a clone, the sibling `mosaix-py/src` is used.
- **Scope**: read, write, search, compose, check, list, reindex. No enrichment, no vector
  store, no embedding, no retrieval ranking — those are implementation concerns (§8).

## Limitations

- ULID id-first link resolution (E008) is not checked — only filename-based links.
- Tag taxonomy warnings (W005–W006) and rev staleness (W008) are not checked.
- No streaming; the entire vault is indexed in memory at `switch_vault`. Writes made outside
  the server are not seen until `reindex` is called.
