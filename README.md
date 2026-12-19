<p align="center">
  <a href="https://mosaixformat.org"><img src="brand/mosaix-wordmark.svg" alt="Mosaix" width="320"></a>
</p>

<h3 align="center">Turn a folder of Markdown notes into a database your agents can query.</h3>

<p align="center">
  An open format for knowledge vaults: atomic, self-describing Markdown notes that machines retrieve one at a time,<br>
  query like tables, and people read as composed documents. No server or vector DB required, no lock-in.
</p>

<p align="center">
  <a href="https://pypi.org/project/mosaix-format/"><img src="https://img.shields.io/pypi/v/mosaix-format?label=pypi%20mosaix-format" alt="PyPI"></a>
  <a href="https://pypi.org/project/mosaix-format/"><img src="https://img.shields.io/pypi/pyversions/mosaix-format" alt="Python versions"></a>
  <a href="Mosaix-Format-v2.1.en.md"><img src="https://img.shields.io/badge/spec-v2.1-1f1f1f" alt="Spec v2.1"></a>
  <a href="https://github.com/mosaix-format/spec/actions/workflows/self-check.yml"><img src="https://github.com/mosaix-format/spec/actions/workflows/self-check.yml/badge.svg" alt="Self-check"></a>
  <a href="https://glama.ai/mcp/servers/mosaix-format/spec"><img src="https://glama.ai/mcp/servers/mosaix-format/spec/badges/score.svg" alt="Mosaix MCP server on Glama" height="20"></a>
  <a href="https://doi.org/10.5281/zenodo.24900348"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.24900348.svg" alt="DOI"></a>
  <a href="LICENSE.md"><img src="https://img.shields.io/badge/spec-CC_BY--SA_4.0-lightgrey" alt="Spec license: CC BY-SA 4.0"></a>
  <a href="LICENSE.md"><img src="https://img.shields.io/badge/tools-MIT-lightgrey" alt="Tools license: MIT"></a>
</p>

<p align="center">
  <a href="https://mosaixformat.org">Website</a> ·
  <a href="https://mosaixformat.org/spec.html">Specification</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#query-the-vault-like-a-database">Query</a> ·
  <a href="#reference-mcp-server">MCP server</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <img src=".github/assets/mosaix-demo.gif" alt="Terminal demo: pip install mosaix-format, then check, query, triples and neighbours on the example bakery vault" width="820">
</p>

---

**Every note is a tile that stands on its own. The picture exists only in the whole.**

Most knowledge bases are either a pile of Markdown that only people can read, or a database that only one app can read. Mosaix is the middle ground: plain Markdown + YAML frontmatter + wikilinks, plus a small set of rules, so that the same folder of files is

- **readable by people** in any editor (Obsidian is the reference host, not a dependency);
- **retrievable by agents** one atomic note at a time, instead of whole documents stuffed into a context window;
- **queryable like a database**: types, tags, entities, typed relations and dates become filters, triples and a graph, with an optional SQLite + FTS5 index that is only a cache;
- **honest about what it knows**: contradictions are recorded, never silently resolved; superseded notes are marked, never deleted; automated writes are proposed, never applied.

## Why Mosaix

| | A folder of Markdown | A notes app or a database | **A Mosaix vault** |
|---|---|---|---|
| Readable in any editor, diffable in git | ✅ | ❌ | ✅ |
| An agent can fetch one fact without the whole document | ❌ | ⚠️ through its API | ✅ one atomic note, with a summary first |
| Query by type, entity, relation, date | ❌ | ✅ | ✅ `mosaix query`, triples, graph |
| Contradictions and old versions kept | ❌ last edit wins | ⚠️ depends | ✅ recorded, never silently resolved |
| Validated in CI | ❌ | ❌ | ✅ checker + GitHub Action |
| Infrastructure | none | a server or a vendor | **none**: files + an optional SQLite cache |

Agents need knowledge they can read in small, trustworthy pieces. People need documents. Mosaix keeps both on the same files: an agent fetches one atomic note and its direct links instead of a whole document, and a person still opens a normal Markdown file.

**What has been measured so far, and what has not.** All numbers are ours and not yet replicated by a third party.

- On a vault: the [MCP benchmark](https://mosaixformat.org/mcp-benchmark-v120.html) compares an MCP server over atomic Mosaix notes with one monolithic file of the same content (industrial catalogue, 35 to 558 notes, 7 models, N=1 per arm, so directional only). The atomic arm was cheaper for most models, with two documented exceptions.
- The ~5.7× token reduction quoted elsewhere comes from a [code-generation study](https://mosaixformat.org/why-one-note-at-a-time.html) (one task per note vs the whole specification in one prompt). It is evidence for bounded context, not a measurement of knowledge retrieval.
- Against a standard RAG pipeline on the same documents and questions ([article](https://mosaixformat.org/mosaix-vs-rag-benchmark.html), [code and results](bench/rag-vs-mosaix/RESULTS.md)), where two sources give different values for the same item:
  - on the private corpus (one anonymised product catalogue, 100 frozen questions, N=3 runs per arm, GPT-6 Luna and Claude Haiku 5.5), plain RAG surfaced 0% of the contradictions, an agent with grep on the raw files 53%, agents on the Mosaix vault 100% in every run;
  - on the public synthetic corpus anyone can rebuild (same shape, GPT-6 Luna, Ministral 8B and DeepSeek V4 Flash, 1 to 5 runs per arm, not yet a counted run), plain RAG surfaced 18–27%, the grep agent 0–12%, the Mosaix agent 90–100%.

  What this measures: reading a vault in which the two sources were already joined per item, against retrieval over the raw documents. The gold set comes from the same reconciliation that built the vault, no RAG arm was given the joined table, and the cost and accuracy of building the vault are not measured yet. Reading the matching note and answering in one call cost $0.00018 per question, half of plain RAG, when the question names the item. In a concurrent-write test, a document store lost 44 of 120 updates, 40 of them because it keeps one value per attribute; Mosaix with `if_version` lost none.

## How Mosaix compares

Two nearby projects also keep knowledge for agents in Markdown files. They make different choices, and each is a reasonable answer to a different question.

- **[Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format) (OKF, v0.3)**, started at Google Cloud and now in its own organisation, is a format for sharing knowledge bundles. It is lenient by design: `type` is the only required field, a concept is identified by its path in the bundle, links are plain untyped Markdown links, and a bundle never fails because a link is broken. It adds trust and lifecycle metadata (verification tiers, `superseded_by`).
- **[Basic Memory](https://github.com/basicmachines-co/basic-memory)** is a local-first application and MCP server (AGPL-3.0). Notes are Markdown with observations (`- [category] …`) and relations (`- relation_type [[Target]]`), identified by a permalink and indexed in a local SQLite database. A relation to a note that does not exist yet is kept as unresolved.
- **Mosaix** treats the folder as a **database made of files**: the atomic note is the record, a ULID `id` is the key, relations must resolve, and a checker enforces this before anything reaches an agent.

| | OKF v0.3 | Basic Memory | **Mosaix 2.1** |
|---|---|---|---|
| What it is | an exchange format | an app + MCP server | a format + checker + library + MCP server |
| Unit | a concept file | an entity file with observations | an atomic note that answers one question (R1) |
| Identity | path in the bundle | permalink | ULID `id`, unique, kept across renames |
| Links and relations | untyped Markdown links; broken links accepted | free-text relation types over wikilinks; unresolved allowed | wikilinks + typed relations `{from, type, to}`; a broken link or duplicate `id` is a checker error |
| Validation | consumers tolerate malformed input; validators warn | schema infer / validate tools | normative checker with exit code, GitHub Action |
| Query | not part of the format | search and graph context over its index | normative filter model (§4.1), triples, neighbours, SQL on an optional cache |
| Contradictions | no dedicated mechanism | no dedicated mechanism documented | recorded in the open-questions ledger, never silently resolved (R6) |
| Composed documents | no | no | `document` notes and rule-based dossiers (§6.1) |

Mosaix is not a layer on top of OKF: the identity model (path vs `id`), the link syntax and the tolerance of broken links are deliberately different. To hand a vault to OKF tools, `mosaix export <vault> <out> --okf` writes an OKF v0.3 bundle: wikilinks become relative Markdown links, `summary` becomes `description`, `status` is mapped (sourced → stable, to-confirm → draft, superseded → deprecated, with `superseded_by`), `id`, entities and relations are kept as `x-mosaix-*` keys, and every folder gets an `index.md`. The export is **one-way and lossy**: typed relations become extension keys that OKF tools ignore, a wikilink to a missing note becomes plain text, and nothing reads the bundle back into a vault. Facts about OKF and Basic Memory are taken from their own documentation as of December 2026; corrections are welcome.

## Quickstart

```bash
pip install mosaix-format                        # Python 3.10+, no dependencies

mosaix check  path/to/vault                      # conformance check (exit 0 = conformant)
mosaix query  path/to/vault 'type:decision -status:sourced'
mosaix triples path/to/vault --type supplies
mosaix neighbours path/to/vault "Mulino Cerrina"
```

No vault yet? Try the [bakery example](example-vault-bakery/) (26 notes about a fictional bakery), or create one:

```bash
git clone https://github.com/mosaix-format/spec && cd spec
python mosaix_init.py my-vault                   # empty vault with the standard structure
mosaix check example-vault-bakery/vault          # → errors: 0  warnings: 0  CONFORMANT
```

## What a note looks like

```markdown
---
title: Closed on Mondays
id: 01JVTQ8YBNHPFTGWXBDKVRNMQY
type: decision
updated: 2026-09-05
tags: [decision]
status: sourced
summary: "Decided at opening in 2019: the bakery is closed every Monday for rest, oven maintenance and dough preparation."
keywords: [closed monday, rest day, oven maintenance, weekly rhythm]
entities:
  - {name: Forno Vialetto, type: company}
relations: []
links: [Marco Trevisan, Latteria Voss, The wood-fired oven]
rev: 3e4f5a6b7c8d
---

# Closed on Mondays

Monday has been the rest day since opening in 2019. [[Marco Trevisan]] uses it for oven maintenance…
```

One note answers one question. Every note carries a stable `id` (ULID), a summary, keywords, typed entities and relations, and a revision hash. A `document` note composes many atomic notes into one readable document without duplicating them; a dossier (§6.1) gathers the notes that match a criterion.

## Query the vault like a database

The files stay the source of truth; nothing is written unless you ask for the index.

```console
$ mosaix query example-vault-bakery/vault 'type:decision' --fields status,updated
path                                   title                  status      updated
-------------------------------------  ---------------------  ----------  ----------
06-Decisions/Closed on Mondays.md      Closed on Mondays      sourced     2026-09-05
06-Decisions/No delivery policy.md     No delivery policy     sourced     2026-09-05
06-Decisions/Organic certification.md  Organic certification  to-confirm  2026-09-05

$ mosaix triples example-vault-bakery/vault
from               type           to                 note
-----------------  -------------  -----------------  ----------------------------------
Elsa Nordgren      owns           Forno Vialetto     01-People/Elsa Nordgren.md
Ciabatta Vialetto  depends on     Mulino Cerrina     02-Products/Ciabatta Vialetto.md
…

$ mosaix sql example-vault-bakery/vault "SELECT type, count(*) n FROM notes WHERE superseded = 0 GROUP BY type ORDER BY n DESC"
```

The same from Python:

```python
from mosaix import Vault

v = Vault("path/to/vault")
v.query('type:decision entity:"Northline Foods" status:sourced as_of>=2026-01-01')
v.query({"types": ["decision"], "where": {"as_of": {">=": "2026-01-01"}}}, order_by="-as_of", limit=20)
v.triples(type="supplies", to="Northline Foods")
v.neighbours("Northline Foods", depth=2)

with Vault("path/to/vault", index=True) as v:      # cache in .mosaix/index.sqlite
    v.search("valve price", "type:decision")         # FTS5 / BM25 inside a query
```

The query model is normative (§4.1 of the [specification](Mosaix-Format-v2.1.en.md), [RFC 0002](rfcs/0002-queryable-vault.md)) and has its own [test corpus](tests/query/), so other implementations can return the same rows. Full CLI and API: [`mosaix-py/README.md`](mosaix-py/README.md).

## Use it with AI agents

- **MCP server** ([`mosaix_mcp/`](mosaix_mcp/)): give Claude, or any MCP client, tools to read, search, query and safely write a vault. See [below](#reference-mcp-server).
- **Claude skills** ([`skill/`](skill/)): instructions for writing conformant notes, ingesting documents, composing and auditing. See [Skills](#skills).
- **`llms.txt`**: [mosaixformat.org/llms.txt](https://mosaixformat.org/llms.txt) and [llms-full.txt](https://mosaixformat.org/llms-full.txt) give an agent the whole format in one fetch.

## What's in this repository

| | |
|---|---|
| Specification (normative, English) | [`Mosaix-Format-v2.1.en.md`](Mosaix-Format-v2.1.en.md) · previous: [2.0](Mosaix-Format-v2.0.en.md), [1.3](Mosaix-Format-v1.3.en.md) |
| Specifica (italiano) | [`Mosaix-Format-v2.1.it.md`](Mosaix-Format-v2.1.it.md) · precedenti: [2.0](Mosaix-Format-v2.0.it.md), [1.3](Mosaix-Format-v1.3.it.md) |
| Machine-readable spec | [`spec.yaml`](spec.yaml): every core key, rule, conformance check, alias and the query model |
| Python library + CLI | [`mosaix-py/`](mosaix-py/), on PyPI as [`mosaix-format`](https://pypi.org/project/mosaix-format/) |
| Reference checker | [`audit_reference.py`](audit_reference.py): one file, standard library only, read-only, offline |
| Conformance corpus | [`tests/conformance/`](tests/conformance/) (52 cases) and [`tests/query/`](tests/query/) (query semantics) |
| Reference MCP server | [`mosaix_mcp/`](mosaix_mcp/): stdlib only, JSON-RPC 2.0 over stdio |
| Vault tools | [`mosaix_init.py`](mosaix_init.py) (scaffold), [`mosaix_migrate.py`](mosaix_migrate.py) (migrate an existing Markdown vault) |
| Example vaults | [`example-vault/`](example-vault/) (the specification itself as a vault) and [`example-vault-bakery/`](example-vault-bakery/) |
| GitHub Action | [`action.yml`](action.yml): the checker on every push and pull request |
| Design docs | [`rfcs/`](rfcs/), [`GOVERNANCE.md`](GOVERNANCE.md), [`OBSIDIAN-PLUGIN-SPEC.md`](OBSIDIAN-PLUGIN-SPEC.md), [`MCP-TOOL-SURFACE.md`](MCP-TOOL-SURFACE.md) |
| Website | [`site/`](site/), served at [mosaixformat.org](https://mosaixformat.org) |

Both example vaults are generated from a single `vault-data.js` by `export_vault.py`, which also runs the checker and refreshes the copies the site serves. Edit the `.js`, not the `.md` files.

Any Markdown tool can read a Mosaix vault. Vaults written with other key names (the Italian `mcp_entita`, `tipo`, `stato`… of the source vaults) are conformant unchanged: they are default aliases, and any other alias can be declared in the vault's meta note.

## Check a vault

With the library (`mosaix check`) or with the single-file reference checker, which gives the same verdict:

```
python audit_reference.py /path/to/vault
python audit_reference.py /path/to/vault --verbose --exclude=exports/
python audit_reference.py /path/to/vault --json > report.json
```

Exit code 0 means conformant. Errors and warnings map to §10 of the specification. The checker validates against the version the vault declares in its meta note (`mosaix: "1.3"` → 1.x rules, and it lists what 2.0 would report); `--target=2.0` checks a 1.x vault against 2.0. The checker reads the vault from disk, writes nothing and opens no network connection.

## Start a new vault

```
python mosaix_init.py my-vault
python mosaix_init.py my-vault --with-examples
```

Creates the standard directory structure (`_meta/`, `_synthesis/`, `_inbox/`), a meta note with an empty taxonomy, an open-questions ledger, and a GitHub Actions workflow. Pass `--with-examples` to copy the example vault as a reference.

## Migrate an existing vault

```
python mosaix_migrate.py /path/to/existing/vault --dry-run
python mosaix_migrate.py /path/to/existing/vault --git-dates
python mosaix_migrate.py /path/to/vault --to 2.0            # dry run: what moving to 2.0 changes
python mosaix_migrate.py /path/to/vault --to 2.0 --apply
```

Reads every `.md` file, preserves existing frontmatter, and adds the missing CORE keys with best-effort inference (title from H1, summary from body, keywords from term frequency, tags from Obsidian `#tags`, links from wikilinks, rev from body hash). The body is never modified. Every migrated note gets `reliability: to-confirm`. Use `--dry-run` to preview without writing. Use `--git-dates` to pull `updated` from `git log` instead of filesystem mtime.

## Reference MCP server

```bash
uvx mosaix-format mcp /path/to/vault --index    # nothing to install; read-only, --writable to allow writes
# or: pip install mosaix-format && mosaix-mcp /path/to/vault --index
```

Register it in Claude Desktop, Claude Code, Cursor, VS Code or any MCP client:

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

It is also listed on [Glama](https://glama.ai/mcp/servers/mosaix-format/spec), where you can browse its tools and try it in the browser before installing. Every release publishes it to the [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.mosaix-format/mosaix` ([`server.json`](server.json)), where MCP clients and directories find it. From a clone of this repository, `python -m mosaix_mcp /path/to/vault` runs the same code.

A minimal MCP server (JSON-RPC 2.0 over stdio, stdlib-only Python). Six core tools are the portable contract: `read_note`, `search`, `list_notes`, `write_note`, `move_note`, `delete_note` ([`MCP-TOOL-SURFACE.md`](MCP-TOOL-SURFACE.md)). Extensions add `query`, `triples`, `entities`, `neighbours` (rows, never bodies), `compose`, `check`, `history`, dossiers (`list_dossiers`, `read_dossier`, `update_dossier`), `switch_vault`, `reindex`, and a read-only `sql` with `--allow-sql`. Writes are validated against §10 before they are saved, and a replaced note is kept as a superseded version. No vector DB, no network: the "SQLite" of Mosaix, not the "PostgreSQL". Details: [`mosaix_mcp/README.md`](mosaix_mcp/README.md).

## Status

Specification 2.1.0 (frozen until 2027-06-07) and `mosaix-format` 2.1.4, December 2026: the queryable vault (RFC 0002). 2.0.0 made `id` required and unique (RFC 0001). The format was extracted from three vaults in production use (code documentation, industrial market intelligence, education marketing). See the [changelog](CHANGELOG.md).

**Stability:** 2.1 is frozen until 2027-06-07. Until then only 2.1.x patch releases ship (clarifications, errata, conformance cases); no new normative requirement. Tools, tests and docs keep moving. See [`GOVERNANCE.md`](GOVERNANCE.md) §6.

Mosaix is an open format. The specification is open (CC BY-SA 4.0); the tools (library, CLI, MCP server, scripts, skills) are MIT; the reference checker is under either. See [`LICENSE.md`](LICENSE.md). How vaults are produced, enriched, searched or composed is out of scope of the specification by design (§8). `skill/` is optional and non-normative: nothing in the specification or the checker depends on it.

## Check on every push

Add this workflow to your vault's repository. The action runs the reference checker and comments the result on every pull request.

```yaml
name: Mosaix
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    permissions: { contents: read, pull-requests: write }
    steps:
      - uses: actions/checkout@v4
      - uses: mosaix-format/spec@v2.1.0
        with: { vault: ., exclude: "exports/" }
```

### Exit codes and CI policy

| Code | Meaning | Recommended CI behaviour |
|------|---------|--------------------------|
| `0` | Fully clean — zero errors and zero warnings | Always green; merge freely |
| `1` | Broken — at least one error (E) | Block the merge; errors are violations of normative rules |
| `2` | Acceptable with warnings — zero errors, at least one warning (W) | Merge allowed; warnings are advisory, not normative failures |

To block merges only on errors (code 1) but let warnings (code 2) through, use a shell step that treats exit code 2 as success:

```yaml
- name: Mosaix conformance check
  run: |
    python audit_reference.py . --json
    code=$?
    [ $code -eq 1 ] && exit 1 || exit 0
```

Alternatively, to require a fully clean vault (no warnings either), fail on any non-zero exit code — the default behaviour of `run:` steps in GitHub Actions.

### Conformance badge

Show that your vault passes the check on every push:

```markdown
[![Mosaix conformant](https://mosaixformat.org/badge.svg)](https://mosaixformat.org)
```

#### Rules for displaying the badge

- The badge is valid as long as the CI workflow above passes on the default branch.
- The badge is **not** a certification. It means the vault passed the reference checker at the time of the last push, nothing more.
- Remove or update the badge if the vault's default branch is in a broken state (exit code 1).
- Warnings (exit code 2) are compatible with displaying the badge.

## Skills

Six optional skills teach Claude how to read and write Mosaix-conformant notes. Each skill is a folder with a `SKILL.md` file — install only the ones you need.

| Skill | What it does |
|---|---|
| `skill/` (base) | Write conformant notes — the foundation |
| `skill/mosaix-audit/` | Verify a vault with the checker |
| `skill/mosaix-compose/` | Assemble notes into composed documents |
| `skill/mosaix-onboard/` | Bootstrap a vault from scratch |
| `skill/mosaix-ingest/` | Split documents into atomic notes |
| `skill/mosaix-enrich/` | Fill CORE frontmatter, validate quality |

**Install a skill** (personal, all projects):

```bash
npx degit mosaix-format/spec/skill ~/.claude/skills/mosaix-format
npx degit mosaix-format/spec/skill/mosaix-audit ~/.claude/skills/mosaix-audit
```

**Install for one project** (shared via repo):

```bash
npx degit mosaix-format/spec/skill .claude/skills/mosaix-format
```

Skills are non-normative: they encode the specification as agent instructions but add no rules beyond it. Nothing in the checker or the format depends on them.

## Contributing

Mosaix changes from concrete cases. Open an issue with a note or vault excerpt the current text gets wrong, then a pull request against the English file, which is normative. Bugs in the checker, the library or the MCP server are welcome too, as are implementations in other languages and tools that read or write Mosaix vaults. The process, and what counts as a PATCH, MINOR or MAJOR change, is in [`CONTRIBUTING.md`](CONTRIBUTING.md).

If Mosaix is useful to you, a ⭐ helps other people find it.

## Citing

Use GitHub's **Cite this repository** button ([`CITATION.cff`](CITATION.cff)), or:

> Fiorino, A. (2026). *Mosaix Format — Specification v2.1.0*. https://mosaixformat.org — source: `mosaix-format/spec@v2.1.0`

Cite the tag, not the branch: tags are immutable.

DOI (all versions, resolves to the latest): [10.5281/zenodo.24900348](https://doi.org/10.5281/zenodo.24900348). Each GitHub release is archived on Zenodo with its own DOI; the metadata is in [`.zenodo.json`](.zenodo.json) ([`ZENODO-UPLOAD-INSTRUCTIONS.md`](ZENODO-UPLOAD-INSTRUCTIONS.md)).
