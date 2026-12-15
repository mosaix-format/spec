# Changelog — Mosaix Format

## Unreleased

- **Benchmark, vault methods** (benchmark only, no format change): `bench/vault-methods/` compares the same synthetic corpus kept six ways (plain Markdown, Basic Memory, Mosaix and others) with the raw format and no MCP server; competitors are run as they work, with no aid. Question sets: single questions, provenance, chains, hard chains and schema chains (sources and filter turns, and a fresh draw with items the catalogue does not print). Level A3 lets Mosaix use its own schema: the meta note in the instructions, fields chosen by the model and `--where` queries. `build_vaults.py` now declares the family codes and `cataloghi` in the Mosaix meta note. Local runs answer the cells with Claude Code subagents on the owner's plan (`local_runs.py`, `local_logs.py`) or with models served locally (`local_models.py`, the model ladder). Results of 2026-12-12 in `RESULTS-local-2026-12-12.md`: on fresh questions Mosaix with a conformant meta note answers 160 of 160 turns right with Sonnet 5.5, Basic Memory 0.86; below about 9B parameters the plain format does as well or better.
- **Benchmark, `mosaix-pipeline` and questions without the item's name** (benchmark only, no format change): a seventh arm, one agent per operation as SLIM does: a query agent that sees the conversation and has only `search_notes` writes the search and the question rewritten to stand alone; the code reads the notes found; an answer agent with no tools and no history answers. `make_variants.py` asks the frozen questions two more ways, same ids and gold: `vague` (the item described by family, size and packaging) and `followup` (the last turn of a conversation that named the item earlier; every arm sends the earlier turns). `run_qa.py --questions` picks the set and records it in the manifest; `score.py` reads it from there. Dry runs: title matching (`mosaix-direct`) finds both conflicting values for 0% of conflict questions on both new sets, the pre-retrieval on the last turn for 3% of follow-ups, the pipeline (with a stand-in query) for 100% on all three sets.
- **Benchmark, a sixth arm: `mosaix-preretrieval`** (benchmark only, no format change): Mnemora's chat turn. Before the first model call, the runtime searches the vault with the question (the same embedding as the RAG arms, over whole notes) and puts the 5 most similar notes in the prompt; the model keeps the read tools of `mosaix` as a fallback. It measures the cost of the agent loop when the runtime, not the model, does the first search. `RagIndex` takes the chunks to index as an argument. On the synthetic corpus, dry run: both conflicting values in the context for 100% of conflict questions, the item's note first in 100 of 100 searches (TF-IDF), about 2,500 estimated input tokens before the tool definitions.
- **Benchmark, how each arm is built** (docs only): `bench/rag-vs-mosaix/ARMS.md` describes the arms as the code runs them: shared model settings and system prompt, the agent loop, chunking and embeddings of the RAG store, the tools each agent gets with their limits, how `mosaix-direct` links the question to notes, and which models can run the agent arms.
- **Benchmark, public synthetic corpus** (benchmark only, no format change): `bench/rag-vs-mosaix/synthetic_corpus.py` writes a corpus anyone can rebuild, with the same layout and shape as the private one (issue #39): an invented hose range (fictional brands, real public standards and physical values) known from ERP API records and a 2022 catalogue printed by family and size, a Mosaix vault with `values_by_source` and `to-confirm` that passes the checker, and planted disagreements, so the gold is known by construction (default seed: 180 contradictions on 114 item notes, 2,602 controls). It goes through the same `build_corpus.build` as the private corpus and fails if the extracted gold differs from what it planted; same seed, same hashes. `build_corpus.py` now exposes `build()` and writes the corpus with LF line ends on every platform (the write task read CRLF notes as empty tables); `make_questions.py` writes LF too. README: the commands to rerun the benchmark on it; PROTOCOL: the synthetic corpus as the public one, and its dry runs. The real corpus, anonymised or not, is not published.
- **mosaix-format 2.1.2, MCP server on PyPI and in the MCP Registry** (packaging, no format change): the package now contains the reference MCP server, so `uvx mosaix-format mcp <vault>` starts it with nothing installed, and `pip install mosaix-format` gives `mosaix-mcp` and `mosaix mcp`. `server.json` describes it for the [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.mosaix-format/mosaix`; the release workflow builds with `mosaix-py/build_dist.py`, smoke-tests the wheel (CLI and an MCP handshake), publishes to PyPI, then to the registry with GitHub OIDC. `project.license` is now an SPDX string (setuptools ≥ 77).
- **README, honest evidence** (docs only): the "~5× less text" line linked a code-generation study, not a retrieval measurement; the README now says what each number measures (vault MCP benchmark, N=1; code-generation study) and that a comparison with standard RAG is not done yet. The site's evidence figures get a source caption. New section "How Mosaix compares" with Open Knowledge Format v0.3 and Basic Memory.
- **MCP server, safe writes** (no format change): `write_note` validates against the vault before writing and refuses a duplicate `id` (E020) or a link, wikilink or fragment to a note that does not exist (E006, E008, E009, E011), with `allow_unresolved_links` for drafts; every write is atomic (temporary file and rename); `read_note` returns a `version` and the write tools take `if_version`, refusing with `CONFLICT` a note changed since it was read; a vault lock (`.mosaix/write.lock`) serialises writers; `move_note` and R7 writes are all or nothing, journalled in `.mosaix/journal.json` and restored after a failure or a crash. `move_note` now also rewrites `fragments`, dossier lists and `{target}` relations, and refuses a name another note already has. `update_dossier` was callable on a read-only server; paths outside the vault are refused.
- **Citation metadata for a DOI:** `zenodo.json` renamed `.zenodo.json` (the name Zenodo's GitHub integration reads) and brought to 2.1.0; `CITATION.cff` at 2.1.0; README Citing points to the DOI instructions. `ZENODO-UPLOAD-INSTRUCTIONS.md` rewritten for the GitHub integration: once the repository is enabled on Zenodo, every release gets a DOI. Concept DOI (all versions): [10.5281/zenodo.24900348](https://doi.org/10.5281/zenodo.24900348); v2.1.1 is 10.5281/zenodo.24900349, spec-v2.1.0 is 10.5281/zenodo.24900397.

## mosaix-format 2.1.1 — 2026-12-06 (packaging, license and docs, no format change)

The specification stays at 2.1.0; nothing the checker or the query engine reports changes.

- **PyPI metadata:** description, keywords, classifiers and project URLs (homepage, docs, source, issues, changelog); the PyPI page README now starts with `pip install mosaix-format` and uses absolute links (it pointed to a wrong domain).
- **README:** rewritten around the quickstart and the queryable vault; current badges (PyPI, Python, spec 2.1, CI); MCP client configuration; the Action example points to `@v2.1.0`.
- **Community files:** `CODE_OF_CONDUCT.md`, `SECURITY.md`, a bug report form and a "Built with Mosaix" form; `CONTRIBUTING.md` and the PR template name the current spec file and the test commands.
- **License:** the tools (library, CLI, MCP server, `mosaix_init.py`, `mosaix_migrate.py`, skills) are MIT; `audit_reference.py` is CC BY-SA 4.0 or MIT at your choice. The specification stays CC BY-SA 4.0.
- **README demo:** an animated terminal demo (`.github/assets/mosaix-demo.gif`) and a "Why Mosaix" comparison.
- **Site:** landing page lists 2.1 and the library on PyPI, JSON-LD structured data, `spec.html` title and Open Graph tags at 2.1, sitemap with the 2.x files, `llms.txt` with the library.

## 2.1.0 — 2026-12-06 (queryable vault, RFC 0002)

`mosaix-format` 2.1.0 on PyPI and `mosaix-mcp` 2.1.0 add the query engine. Nothing in the 2.0 checker changes: a vault keeps its verdict. Specification: `Mosaix-Format-v2.1.en.md` (normative) and `.it.md` (MINOR, GOVERNANCE §1): §4.1 query model, `criterion.filters` as a query, the note-to-note relation form. `spec.yaml` (`query_model`), the site and `llms-full.txt` are at 2.1.

- **RFC 0002** (`rfcs/0002-queryable-vault.md`): data model (notes, tags, entities, relations, links), JSON filter semantics, index as a disposable cache, surfaces.
- **Library:** `mosaix.Vault` with `query`, `records`, `count`, `triples`, `entities`, `dossier_query`; one-line syntax (`mosaix.query.parse`). Reads with the reference checker's parser, so it sees what the checker sees. CLI `mosaix query`, `triples`, `entities`.
- **Note-to-note relations** `{target, type}` (RFC 0002 Q5) are read with `from` = the note itself; their target counts as a link. `mosaix_migrate.py <vault> --relations [--apply]` rewrites them to `{from: <title>, type, to}` (also a step of `--to 2.0`).
- **MCP server:** `query`, `triples`, `entities` (rows, never bodies), using the library's engine.
- **Graph:** `neighbours` (library, CLI `mosaix neighbours`, MCP): notes and entities within 1–3 hops of a note or an entity, over relations, mentions and links, with the path that reached each.
- **Dossiers:** `Vault.dossier_members()` compares the members a criterion selects now with the stored ones; MCP `update_dossier(recompute=true)` sets `members` from `criterion.filters`, leaving `added` and `excluded` alone.
- **Index** `.mosaix/index.sqlite` (a cache, self-ignored by git): incremental refresh, tables for notes, tags, keywords, fields, entities, relations, links, and FTS5. Library `Vault(path, index=True)`, `.sql()` (read-only), `.search()` (BM25, optionally inside a query). CLI `mosaix index [--rebuild]`, `mosaix sql`, `mosaix search [--in QUERY]`. MCP server `--index`, and `--allow-sql` for a read-only `sql` tool.
- **Packaging:** build output (`mosaix-py/dist/`, `*.egg-info`) no longer committed; the PyPI workflow builds from source.
- **Query corpus** `tests/query/`: 28 cases (24 also written in the one-line syntax) and 3 rejected queries.

## 2.0.0 — 2026-12-06

MAJOR (GOVERNANCE §1). A vault that declares 1.x keeps its verdict: the checker validates against the declared version. Specification: `Mosaix-Format-v2.0.en.md` (normative) and `.it.md`; the 1.3 files stay.

- **`id` required** (E018 missing, E019 invalid; W003/W004 in 1.x mode).
- **`id` unique** among notes that are not superseded (E020). A superseded version (R7) may keep the id of the note that replaced it, as the reference MCP server writes it; an id reference resolves to the current version. The checker used to resolve it to whichever note it read last.
- **`question`, `origin`, `as_of` validated when present** (E021, E022, E023). `updated` that is not a date is a warning (W014).
- **A declared relation vocabulary is closed** (E024; W002 in 1.x mode). Declaring one stays optional; a mandatory vocabulary was considered and rejected.
- **`dossier.origin` → `dossier.basis`**, Italian `base`. `origin`/`origine` inside the `dossier` map are still read, with a warning (W012). W011 now names `basis`.
- **Version-aware checker.** Reads `mosaix:` from the meta note: 1.x → 1.x rules, same verdict and exit code, the 2.0 findings listed as info I004 and counted in `would_fail_2_0`; 2.x or nothing → 2.0. `--target=1.3|2.0` overrides. GOVERNANCE §5 rewritten: one declaration per vault, the per-note `mosaix_version` is dropped.
- **`mosaix_migrate.py --to 2.0 [--apply]`:** adds missing ids, re-ids duplicates (the oldest keeps the id) and lists the links to check, renames `origin` → `basis` in dossiers, lists what needs a person, and declares 2.0 only when the vault checks clean.
- **Superseded versions are not orphans** (E007): R7 keeps them in place, and the copy a tool makes when it replaces a note has no incoming link by construction. Applies in 1.x mode too (it only removes errors).
- **Checker output:** every finding carries its code (`findings` in the JSON report).
- **`mosaix_init.py`** scaffolds vaults declaring 2.0.
- **MCP server 2.0.0:** new `update_dossier` (members / add / exclude / criterion / basis; fragments and links recomputed; saved as a new version, the previous one kept as `*_superseded` with the same id). `check` runs the reference checker (vendored as `mosaix_mcp/_audit.py`), by declared version or `target`. `write_note` gives a note without `id` one (the replaced version's, or a new ULID) and rejects malformed `id`, `question`, `origin`, `as_of` and dossiers without kind or criterion. Nested maps are written as flow maps (the `dossier` block was written as a Python dict). `list_dossiers` skips superseded versions; dossiers return `basis` and, for 1.x clients, `origin`.
- **PyPI library `mosaix-format` 2.0.0:** `validate_vault` runs the reference checker (vendored as `mosaix/_audit.py`, kept identical by a test), so it validates dossiers and follows the declared version; `Report` gains `info`, `target`, `declared`, `would_fail_2_0`; `validate_note` checks the dossier map and the 2.0 key rules; CLI `--target`.
- **Example vaults** declare 2.0 and pass with zero warnings. **Skills** updated (2.0 rules, dossiers and `basis`, versions). **Site:** `spec.html`, landing page and `llms.txt` point to 2.0; the 1.3 text stays downloadable.
- **Conformance corpus:** `v2_clean`, `v2_broken`, `v1_declared_broken`; 51/51 pass.

## 1.3.1 — 2026-12-05

Patch release (GOVERNANCE §1): the text now says what the reference checker already does. No rule changes; no vault changes conformance.

- **§5.4:** `entity_registry` and `relation_vocabulary`, optional meta-note blocks read by the checker since 1.2, are now described in the normative text, with an example.
- **§10 and §3.1, §5.4:** more than 12 `entities`, a missing reliability marker and an undeclared tag are **notices** (I001, I002, I003), not warnings: the checker has reported them that way since 1.2.2. `spec.yaml` gains an `info` section and retires W001, W005 and W007. The §10 warning list now also names undeclared entity types (W009) and relation types (W002). "Mosaix 1.0 conformant" in §10 now reads "Mosaix 1.3 conformant".
- **§6.1:** `dossier.origin` (`document` · `model` · `owner`) is told apart from the note-level `origin` of §3.1 (`human` · `distilled` · `observed`).
- **§11:** `question` is listed as shipped in 1.2.0, not as under discussion.
- **Checker:** `domanda`, `origine` and `data_fatto` are now default aliases in `audit_reference.py` too, as §3.1 already stated; `domanda` added to `spec.yaml`.
- **Conformance corpus:** the three tests for the retired warnings now expect the info codes; the runner checks `info`. 48/48 pass (45/48 before).
- README, `CITATION.cff` and `zenodo.json` point to 1.3.1; the GitHub Action examples pin `@v1.3.1`.
- **Site:** `spec.html` carries the same corrections (and W004 for an invalid `id`, where it said W003); `export_vault.py` now copies the 1.3 specification to `site/`, not the 1.2 one; `llms-full.txt` regenerated.

## 1.3.0 — 2026-11-04

- **Dossiers (§6.1).** A dossier is a composed document whose fragments are chosen by a saved **criterion**: it gathers the notes around a topic, a customer, a project, an application or a source document. It lives in the new reserved folder `_dossier/` (recommended `_dossier/<kind>/<title>.md`) and carries a `dossier` map — `kind` (free word), `criterion.description` (+ optional `filters`: `folders`, `types`, `entities`, `documents`), `origin` (`document` · `model` · `owner`) — plus `members`, `added`, `excluded`, `external_links`, `members_rev`. `fragments` = `links` = members ∪ added − excluded, restricted to existing notes. An exclusion is a decision: no automated step undoes it. Italian aliases (`tipo`, `criterio`, `descrizione`, `filtri`, `origine`, `membri`, `aggiunte`, `esclusioni`, `link_esterni`, …) are defaults, so dossiers written by vault-mcp are conformant unchanged.
- **Checker:** E016 (dossier without `kind` or criterion), E017 (excluded note listed in `fragments`/`links`), W010 (stale dossier), W011 (unknown `origin`). The frontmatter parser now reads nested maps, both flow (`{a: {b: "x, y"}}`) and block style; W009 is now listed in `spec.yaml`. Fixed a YAML error in `spec.yaml` (line 74).
- **MCP server:** `list_dossiers` and `read_dossier`; `compose` accepts a dossier and uses its resolved notes; `check` reports the dossier codes. Server version 1.3.0.
- **Conformance corpus:** `edge-cases/dossier_valid/` and `edge-cases/dossier_broken/`.
- **Site:** new "Dossiers" section on the landing page and §6.1 in `spec.html`. Fixed the mobile layout: the four numbers of "Why it matters" were an inline 4-column grid that the media queries could not reach, and the page scrolled sideways on phones; the hero mosaic now sizes its tiles to the column.
- Labelled MINOR per GOVERNANCE §1: a new optional note shape and reserved folder; no 1.2 vault loses conformance.

## 1.2.1 — 2026-09-12

- **MCP server enhancements:**
  - `compose` tool now supports three modes: `text` (default, returns full text), `structure` (returns metadata only: bytes, words per fragment), and `file` (writes to `_composed/<stem>.txt` with SHA256 hash).
  - Added `fragments` parameter to `compose` for selective fragment inclusion.
  - UTF-8 encoding fix for Windows stdio (`_configure_stdio()`) — resolves `UnicodeEncodeError` on characters outside cp1252.
- **Zenodo archival metadata** (`zenodo.json`, `ZENODO-UPLOAD-INSTRUCTIONS.md`) for persistent DOI assignment.
- **Multiagent integration guides** (`MULTIAGENT-INTEGRATION.md`) — best practices for using Mosaix vaults in multi-agent systems with MCP.
- **MCP tool surface documentation** (`MCP-TOOL-SURFACE.md`) — complete tool schemas, examples, and error handling for the six MCP tools.

## 1.2.0 — 2026-09-09

- **`question` — optional CORE key.** A string field that records the single question this note answers (R1: atomicity). MUST end with `?`. Alias: `domanda`. Positioned before `summary` in canonical order; if present, `summary` SHOULD answer it. Documentation-only in v1.2: the checker does not validate it.
- **`origin` — optional, recommended CORE key.** Enum string: `human` (written by a person), `distilled` (synthesised or generated from other notes/sources), `observed` (captured from an external system or event). Records who wrote the note. Default alias: `origine`. Not validated by the checker in v1.2.
- **`as_of` — optional, recommended CORE key.** Date `YYYY-MM-DD`. When the described fact was true, distinct from `updated` which records when the note was last edited. Useful for market data, prices, decisions, and anything that changes over time. Default alias: `data_fatto`. Not validated by the checker in v1.2.
- Both `origin` and `as_of` sit after `rev` in the canonical key order: `title · id · updated · [domain keys] · question · summary · keywords · entities · relations · links · rev · origin · as_of`.

## 1.1.0 — 2026-09-08

- **`id` — tenth CORE key.** ULID (26 chars, Crockford Base32). Missing or invalid `id` is a warning (W003) in 1.x and becomes an error in 2.0 (GOVERNANCE §4). Links resolve id-first, filename as fallback.
- Labelled MINOR per GOVERNANCE §1: new optional key, new tooling, R8 relaxed from rule to recommendation. No 1.0 vault loses conformance.
- **R8 moved from normative rule to agent workflow recommendation (§7.1).** R8 ("Propose, don't apply") is now a non-normative SHOULD recommendation rather than a conformance rule. Rationale: a file cannot prove it was proposed rather than applied directly, so the checker cannot verify it; making it non-normative strengthens the claim that every remaining rule is machine-verifiable. The content and identifier are unchanged. Skills carry it as SHOULD. The checker is unaffected.
- **Cluster model clarified as observed average, not prescribed limit.** The ~600 token figure in §7 (site §07) is an observed average on production vaults, not a ceiling. Wording updated to prevent misinterpretation.
- **`spec.yaml` — machine-readable single source of truth.** Every CORE key, rule (R1–R7), recommendation (R8), conformance error (E001–E015) and warning (W001–W008) encoded in one parseable YAML file. The checker loads conformance messages from it (with hardcoded fallback).
- **Conformance test corpus** (`tests/conformance/`). 39 test cases across `valid/`, `invalid/`, `warnings/` and `edge-cases/`, with `expected.json` and a runner (`run_conformance.py`). All 39 pass.
- **Reference MCP server** (`mosaix_mcp/`). Stdlib-only Python package (~430 lines), JSON-RPC 2.0 over stdio, six tools: `read_note`, `write_note`, `search`, `compose`, `check`, `list_notes`. Writes validate against §10.
- **`mosaix_init.py`** — scaffold a new vault with the standard structure, a meta note, an open-questions ledger and a pre-configured GitHub Actions workflow. Optional `--with-examples`.
- **`mosaix_migrate.py`** — bring an existing directory of `.md` files toward Mosaix conformance with best-effort inference (title, summary, keywords, tags, links, rev). Body is never modified; every migrated note gets `reliability: to-confirm`. Supports `--dry-run` and `--git-dates`.
- **`GOVERNANCE.md`** — versioning policy (SemVer), RFC process with GitHub Issue template, backward compatibility guarantee, deprecation policy, version declaration, BDFL model.
- **`OBSIDIAN-PLUGIN-SPEC.md`** — functional specification for `obsidian-mosaix`: inline lint, scaffolding commands, graph enhancements (supersession chains, contradiction badges, orphan highlighting), status bar, sidebar panel, settings.

## 1.0.0 — 2026-09-04

First public version. Extracted from three production vaults. Working title "SLIM Vault Format" renamed to "Mosaix Format" on 2026-09-03; the format's frontmatter key is `mosaix`. Canonical vocabulary switched to English on 2026-09-04, before publication; the Italian names used by the source vaults are default aliases.

- GitHub Action (`mosaix-format/spec@v1.0.0`) wrapping the reference checker.
- Two example vaults, both conformant: the specification itself (with Obsidian templates and a minimal `.obsidian/`) and a fictional bakery.
- Site: `llms.txt`, `llms-full.txt`, `robots.txt`, `sitemap.xml`; "Compared with" reference section.
- CORE frontmatter: `title`, `updated`, `tags`, `summary` (120–240), `keywords` (6–8), `entities`, `relations`, `links`, `rev`.
- Default aliases: `mcp_entita → entities`, `mcp_relazioni → relations`, `mcp_collegamenti → links`, `mcp_rev → rev`, `mcp_frammenti → fragments`, `mcp_pool → pool`, `mcp_layout → layout`, `tipo → type`, `stato → status`, `aggiornato → updated`, `titolo → title`, `riassunto → summary`, `parole_chiave → keywords`; item keys `nome/tipo/da/a → name/type/from/to`; Italian entity types, note types and status values map to the English ones. A vault may declare further aliases in its meta note.
- `entities` SHOULD hold at most 12 items (warning above); `layout` example for composed documents.
- Two independent reliability axes (true? / exists?); recommended `status` key with `sourced · to-confirm · superseded`.
- Reserved folders `_meta/`, `_synthesis/` (alias `_sintesi/`), `_inbox/`; optional unversioned `_private/`; declared payload folders.
- Note types with format meaning: `moc`, `synthesis`, `document`.
- Composed documents (`type: document`, `fragments`, `pool`, `layout`).
- Rules R1–R7 (atomicity, self-description, connectedness, declared taxonomy, composition over duplication, record-don't-resolve, supersede-don't-delete); agent workflow recommendation R8 (propose-don't-apply, non-normative, §7.1).
- Meta note frontmatter (`mosaix`, `folders`, `reliability`, `tags`, `domain_keys`, `aliases`, `entity_types`, `relation_types`, `payload`, `maintainers`) read by the checker.
- Conformance checks (§10) and reference checker `audit_reference.py`.
- Obsidian host profile (§9): host features are outside the format.
- Explicit out-of-scope list (§8): enrichment, ingest, retrieval, editors, agent exposure, visualisation.

Available in English (normative) and Italian.
