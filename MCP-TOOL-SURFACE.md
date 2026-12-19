# MCP Tool Surface — Formal Definitions

**Mosaix Format v1.2.0 — Non-normative**

This document defines the formal input/output schema for the six tools exposed by a Mosaix MCP server. It complements the reference implementation in `mosaix_mcp/` and the architectural guide in `MULTIAGENT-INTEGRATION.md`.

---

## Transport

The reference server uses **stdio** (JSON-RPC 2.0 over standard input/output). This is the required transport for local, single-process deployments.

Implementations MAY additionally support **HTTP with Server-Sent Events (SSE)** for remote or multi-client deployments. When HTTP/SSE is used, the server MUST expose the same six tools with identical input/output schemas. Authentication and authorisation over HTTP are implementation-specific and outside the scope of this document.

---

## Error codes

How the **reference server** reports failures:

- **Tool-level errors** are returned as a normal tool result with `isError: true` and a
  human-readable message. When a client has to distinguish a case programmatically, the
  message starts with a stable token: e.g. `PERMISSION_DENIED:` for deleting a note with
  incoming links without `force: true`.
- **Unexpected exceptions** are returned as a JSON-RPC error with code `-32000`.
- **Malformed requests** use the standard JSON-RPC codes (`-32600`–`-32603`).

The names below are the error vocabulary implementations SHOULD use as the message token.
The numeric `-320xx` codes are **reserved for HTTP/SSE deployments**, where an application
error can be carried in the JSON-RPC error object itself; the stdio reference server does not
emit them.

| Name | Meaning |
|------|---------|
| `NOT_FOUND` | The requested note does not exist at the given path. |
| `VALIDATION_ERROR` | The note fails one or more conformance checks (§10). |
| `CONFLICT` | The note has been modified since the caller last read it. |
| `PERMISSION_DENIED` | The operation is not permitted — e.g. writing to a read-only vault, or deleting a note with incoming links without `force: true`. |

---

## Tool definitions

### `read_note`

Read a single note. The returned frontmatter is **stripped** of `id`, `rev`, `status`, `updated`, and `mosaix` keys before delivery. These keys are housekeeping metadata that wastes tokens and invites hallucination when injected into an LLM context. If the caller needs these keys (for orchestration or staleness checks), it should use `list_notes`.

**Input:**

```json
{
  "path": "Product/Hydraulic hoses.md"
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `path` | string | yes | Vault-relative path to the note. |

**Output:**

```json
{
  "path": "Product/Hydraulic hoses.md",
  "frontmatter": {
    "title": "Hydraulic hoses",
    "tags": ["product", "hydraulics"],
    "question": "What types of hydraulic hoses does the company produce?",
    "summary": "The company manufactures three families of hydraulic hoses...",
    "keywords": ["hydraulic", "hose", "rubber", "coupling", "pressure", "SAE"],
    "entities": [
      {"name": "2SN hose", "type": "product"},
      {"name": "SAE 100R2", "type": "document"}
    ],
    "relations": [
      {"from": "2SN hose", "type": "complies with", "to": "SAE 100R2"}
    ],
    "links": ["Rubber compounds", "Pressure ratings"],
    "origin": "human",
    "as_of": "2026-08-15"
  },
  "body": "The company manufactures three families of hydraulic hoses..."
}
```

Note: `id`, `rev`, `status`, `updated`, and `mosaix` are **not present** in the output, even though they exist in the file on disk. This is the stratification rule — see MULTIAGENT-INTEGRATION.md §2.

---

### `search`

Full-text search across the vault. Returns results ranked by relevance.

**Input:**

```json
{
  "query": "hydraulic pressure rating",
  "limit": 10
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `query` | string | yes | Search query (plain text). |
| `limit` | integer | no | Maximum results to return. Default: 10. |

**Names first (reference server, #33).** Before ranking text, the reference server returns the notes the query names: a ULID equal to a note's `id`, a note title contained in the query as whole words (longer titles first; a title under 4 characters only when it is the whole query), and a code-like token such as `AB-1234/5` found as a whole token in a note's frontmatter, then in its body. These results come first and carry `match`: `id`, `title` or `code`; the text ranking follows. With `field`, only the text ranking runs. Text ranking alone finds a note named in the question badly (39% in the top 3 on the benchmark corpus, against 100% by title), and splits codes.

**Output:**

```json
{
  "results": [
    {
      "path": "Product/Hydraulic hoses.md",
      "summary": "The company manufactures three families of hydraulic hoses...",
      "score": 0.92
    }
  ],
  "total": 1
}
```

---

### `list_notes`

Enumerate notes in the vault, optionally filtered by folder or tag.

**Input:**

```json
{
  "folder": "Product/",
  "tag": "hydraulics"
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `folder` | string | no | Vault-relative folder path. Lists only notes under this folder. |
| `tag` | string | no | Filter to notes carrying this tag. |

**Output:**

```json
{
  "notes": [
    {
      "path": "Product/Hydraulic hoses.md",
      "title": "Hydraulic hoses",
      "updated": "2026-08-15",
      "tags": ["product", "hydraulics"],
      "id": "01J5M9KQXP3N7V8W2RTYH6FGDC",
      "rev": "a1b2c3d4e5f6",
      "status": "sourced"
    }
  ],
  "total": 1
}
```

Note: unlike `read_note`, `list_notes` **includes** `id`, `rev`, `status`, and `updated`. These fields are useful for orchestration (staleness checks, deduplication, cross-vault resolution) but should not be injected into LLM prompts.

---

### `write_note`

Create or update a note. The server validates the note against §10 conformance checks **before** persisting. If validation fails, the server returns a `VALIDATION_ERROR` with the list of errors and does not write the file.

The checks include the ones that depend on the rest of the vault: the `id` must not already be on another live note (E020), and every `links` entry, body wikilink and document fragment must resolve (E006, E008, E009, E011). The reference server accepts `allow_unresolved_links: true` for a draft written in several steps; a duplicate `id` is refused anyway.

On update, if the caller supplies `if_version` — the `version` returned by `read_note`, a hash of the file — the server checks it against the file on disk. A mismatch returns a `CONFLICT` error — the note has been modified since the caller last read it — and nothing is written. If no `if_version` is supplied, the server overwrites unconditionally. (`rev` is not used for this: it is the hash of the body the metadata was computed from, §3.1, and a caller legitimately sends a new one.) `move_note`, `delete_note` and `update_dossier` take the same `if_version`.

A write is atomic (temporary file and rename), and a write that touches several files — the R7 copy and the new version, or a move and the notes whose links it rewrites — is all or nothing: the reference server journals the original files in `.mosaix/journal.json` and restores them if a step fails or the process dies. Writers on the same vault are serialised by a lock (`.mosaix/write.lock`).

**Input:**

```json
{
  "path": "Product/Hydraulic hoses.md",
  "frontmatter": {
    "title": "Hydraulic hoses",
    "tags": ["product", "hydraulics"],
    "summary": "The company manufactures three families of hydraulic hoses...",
    "keywords": ["hydraulic", "hose", "rubber", "coupling", "pressure", "SAE"],
    "entities": [
      {"name": "2SN hose", "type": "product"}
    ]
  },
  "body": "The company manufactures three families of hydraulic hoses..."
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `path` | string | yes | Vault-relative path. Created if it does not exist. |
| `frontmatter` | object | yes | YAML frontmatter keys. The server adds `rev` (computed from body), `updated` (today), and `mosaix: true` automatically. |
| `body` | string | yes | Markdown body of the note. |

**Output:**

```json
{
  "path": "Product/Hydraulic hoses.md",
  "rev": "a1b2c3d4e5f6",
  "created": false
}
```

---

### `move_note`

Move or rename a note. The server updates all incoming wikilinks across the vault to point to the new path.

**Input:**

```json
{
  "from": "Product/Hydraulic hoses.md",
  "to": "Product/Hoses/Hydraulic hoses.md"
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `from` | string | yes | Current vault-relative path. |
| `to` | string | yes | Target vault-relative path. Must not already exist. |
| `confirm` | string or boolean | no | Reference server: leave out for a dry run that returns a `confirm_token`; pass the token (or `true`) to move. See [Response caps, lite profile and confirmation](#response-caps-lite-profile-and-confirmation). |

**Output:**

```json
{
  "from": "Product/Hydraulic hoses.md",
  "to": "Product/Hoses/Hydraulic hoses.md",
  "updated_refs": 3
}
```

---

### `delete_note`

Delete a note from the vault. If other notes link to this note (incoming wikilinks), the server returns a `PERMISSION_DENIED` error unless `force: true` is passed. Per R7 (Supersede, don't delete), prefer marking a note as `status: superseded` over deleting it.

**Input:**

```json
{
  "path": "Product/Obsolete widget.md",
  "force": false
}
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `path` | string | yes | Vault-relative path to delete. |
| `force` | boolean | no | If `true`, delete even if incoming links exist. Default: `false`. |
| `confirm` | string or boolean | no | Reference server: leave out for a dry run that returns a `confirm_token`; pass the token (or `true`) to delete. |

**Output:**

```json
{
  "path": "Product/Obsolete widget.md",
  "deleted": true
}
```

---

## Implementation extensions

The six tools above are the **portable core**: a client that speaks them can work against any
conforming server. The reference implementation additionally exposes the tools below. They are
not part of the portable contract — treat them as extensions, and do not assume another
implementation has them.

| Tool | Purpose |
|------|---------|
| `switch_vault` | Load or switch the active vault at runtime, re-indexing it. Session management, not knowledge. |
| `reindex` | Rebuild the in-memory index from disk. Needed after writes made outside the server: the reference server indexes once at `switch_vault` and updates only the notes it writes itself. |
| `compose` | Assemble a `type: document` note from its `fragments`. Modes: `text` (default), `structure` (metadata only, no text), `file` (write the text to `_composed/<stem>.txt`), plus an optional `fragments` selection. |
| `check` | Run the §10 conformance check on one note or the whole vault, with the reference checker and by the version the vault declares (`target` overrides). |
| `list_dossiers`, `read_dossier` | Read the dossiers (§6.1) and their resolved notes. |
| `update_dossier` | Change a dossier and save it as a new version (R7, same `id`); `fragments` and `links` recomputed. |
| `history` | Version chain of a note, following the R7 supersession arcs. Metadata only — cheap by design. |

Two consequences worth knowing when implementing a server:

- **Retired notes are history, not content.** `search` and `list_notes` exclude notes marked
  `status: superseded` by default; `include_superseded: true` includes them, and `history`
  walks them explicitly.
- **A new version is a new note.** R7 copies the previous frontmatter verbatim, so the caller
  must give the new version a fresh `id`; otherwise both versions share a ULID and the
  `superseded_by` arc becomes ambiguous. Arcs written as ULIDs survive renames by
  construction; stem and path arcs are accepted for compatibility and `move_note` rewrites
  them.

---

### Query tools (RFC 0002, draft)

The reference server adds three read tools that evaluate the query model of RFC 0002 (`rfcs/0002-queryable-vault.md`). The engine lives in the `mosaix-format` library; the server imports it (installed package, or `mosaix-py/src` in a clone).

| Tool | Input | Output |
|---|---|---|
| `query` | `filter` (JSON filter: `types`, `tags`, `folders`, `entities`, `entity_types`, `documents`, `paths`, `relations`, `links_to`, `linked_from`, `where`, `text`, `stale`, `include_superseded`) or `q` (one-line syntax); `fields`, `order_by`, `limit` (default 50) | `{total, returned, rows: [{path, title, …fields}]}`. Never bodies. |
| `triples` | `from`, `type`, `to`, `include_superseded` (all optional) | `[{from, type, to, from_type, to_type, note}]` |
| `neighbours` | `start` (note or entity), `depth` 1–3, `via` (`relations`·`mentions`·`links`), `types`, `limit` | `{start, total, results: [{kind, name, depth, path: [{from, edge, dir, to, note}], note?}]}` |
| `entities` | `type`, `limit` | `[{name, types, notes}]`: entities are identified by name across notes |

With `--allow-sql` the server also lists `sql` (`statement`, `limit`): read-only SQL on the index tables. It is off by default because it couples an agent to the index layout, which is not part of the format.

A malformed filter (unknown key or operator) is a tool error starting with `VALIDATION_ERROR:`. Superseded notes are left out unless asked for, as in `search` and `list_notes`.

---

## Response caps, lite profile and confirmation

How the reference server keeps answers and tool lists small and asks before a destructive call (#35). A client written for the six portable tools keeps working: a listing that fits in one page and asks for no page is returned as before.

**Caps.** Every tool answers within a bound:

| Tool | Cap | Paging |
|------|-----|--------|
| `list_notes` | 200 entries | `limit`, `cursor` |
| `search` | 20 entries | `limit`, `cursor` |
| `list_dossiers` | 100 entries | `limit`, `cursor` |
| `triples` | 200 entries | `limit`, `cursor` |
| `entities` | 100 entries | `limit`, `cursor` |
| `query`, `neighbours`, `sql` | 50, 100, 200 rows | `limit`; the answer already carries `total` |
| `read_note` | 20,000 characters of `body` | `offset`, `max_chars` |
| `compose` (`text`) | 40,000 characters of `composed_text` | `offset`, `max_chars` |

A page is never larger than 1,000 entries or 100,000 characters, whatever the client asks. When a listing does not fit, or the client passes `limit` or `cursor`, the answer is `{items, total, returned, truncated, next_cursor}`; pass `next_cursor` back to get the next page. A capped text carries `offset`, `total_chars`, `truncated` and `next_offset`. Listings never carry bodies: `list_notes` entries have `path`, `title`, `type`, `tags`, `updated`, `summary` and `version`, and `search` hits have `path`, `title`, `summary`, `score` and `version`, so an agent can pass `if_version` without reading the note first.

**Lite profile.** `--profile lite` (or `MOSAIX_MCP_PROFILE=lite`) lists 4 tools: `search`, `read_note`, `query` and, on a writable server, `write_note`. Tool definitions travel with every model call, so a shorter list costs fewer tokens on every turn. Calling another tool on a lite server is refused with `PERMISSION_DENIED`.

**Confirmation.** `delete_note` and `move_note` work in two steps. The first call changes nothing: it answers with what would happen (`would_delete` and `incoming_refs`, or `would_update_refs` and `files_changed`), the note's `version` and a `confirm_token`, a hash of that preview. The second call passes `confirm: <token>` and makes the change, unless the note or its links changed in between: then the token no longer matches and the call fails with `CONFLICT`. `confirm: true` skips the preview, for scripts that have already decided.


**Text for the model** (#60). Tool definitions say what the model calls; the answer is what it reads on every later turn, so the reference server can answer in plain text. `search`, `query` and `list_notes` take `format`: `json` (default) or `text`. `text` prints one line per note, each value after its field name (`title R1 Atomicity · path rules/R1 Atomicity.md · summary ...`), without `score` and `version`; a `values_by_source` asked in `query` prints only the attributes the same call asked for, or `none` when the sources agree. When the `search` query is exactly a note's title or file name, that note gets its full line and the other hits only their titles. A page that does not fit ends with `N of M shown; more with cursor C`, a `query` cut by `limit` with `N of M shown; raise limit for more`. `read_note` takes `view`: `full` (default, the answer above) or `lite`: the body, `status` when it is not the vault's default (the first value of the meta note's reliability key), `source_ref` and, only when the sources disagree, `conflict: attribute — source value; source value`. The lite text is capped as the body is and ends with `[N characters; more with offset K]` when cut. Its last line is `version <hash>`, added after the cap so it is never cut: pass it to `write_note` as `if_version` (since 2.1.4; up to 2.1.3 a lite read had no version and a full read was needed before a write). The rendering is `mosaix.read` in the library.

**When nothing is found** (since 2.1.4, additive). An empty answer says what to try. `query` with no matching note adds `suggestions`, a list of sentences: the condition that matches no note on its own, the closest value or field name, and the values the field has (`no note has status 'sourcd'; closest: sourced; status has 2 value(s): sourced, to-confirm`); for a range, the range the field covers; when every condition matches some notes, how many each one matches. `search` with no hit gives the closest titles, the words no note contains and the fields a `query` can filter on. In `format: text` the hints are lines starting with `try: `. In JSON, `query` and a paged `search` carry them as `suggestions`; a `search` that answers a bare `[]` keeps it and adds a second text block, so a client that parses the first block sees no change. No key is added when something is found. The hints are `mosaix.query.suggest` in the library; they read the vault and never change a result.
---

## Stratification summary

The stratification rule is the single most important design decision in the tool surface. It exists because LLMs treat everything in their context as content to reason about and reproduce. A ULID in the prompt becomes a ULID in the output — fabricated, mangled, or echoed without understanding. A revision hash becomes something the model "knows" and may assert as current when it is stale.

| Key | In `read_note` | In `list_notes` | In `write_note` (input) | In file on disk |
|-----|:-:|:-:|:-:|:-:|
| `id` | stripped | included | optional | present |
| `rev` | stripped | included | optional | present (computed) |
| `status` | stripped | included | optional | present |
| `updated` | stripped | included | auto-set | present (auto-set) |
| `mosaix` | stripped | — | auto-set | present (auto-set) |
| All other keys | included | — | required/optional per §3.1 | present |

---

## References

- Mosaix Format Specification v1.2.0: [Mosaix-Format-v1.2.en.md](Mosaix-Format-v1.2.en.md)
- Multi-Agent Integration Guide: [MULTIAGENT-INTEGRATION.md](MULTIAGENT-INTEGRATION.md)
- Reference MCP server: [mosaix_mcp/](mosaix_mcp/)
- Machine-readable spec: [spec.yaml](spec.yaml)
