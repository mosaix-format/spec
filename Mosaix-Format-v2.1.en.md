---
title: Mosaix Format — Specification v2.1
version: 2.1.0
status: draft
updated: 2026-12-06
license: CC BY-SA 4.0
author: Andrea Fiorino
summary: "A file-level format for knowledge vaults made of atomic, self-describing notes that machines can retrieve one at a time and humans can read as composed documents."
keywords: [knowledge vault, atomic notes, frontmatter, wikilinks, markdown, LLM context, bounded context, specification]
---

# Mosaix Format — Specification v2.1

## 0. Status of this document

This document specifies the **Mosaix Format**, version 2.1.0 (draft, RFC 0002). The name comes from the mosaic: every note is a tile that stands on its own, and the picture exists only in the whole. It is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): you may copy, adapt and redistribute it, including commercially, provided you credit the author and release derivatives under the same license. The name "Mosaix Format" and its version numbering are part of the specification: a vault may claim conformance to "Mosaix 1.0" only if it satisfies §10.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are to be interpreted as described in RFC 2119.

## 1. Purpose

A vault in this format is a body of knowledge about one domain (a client, a product, a codebase, a project) written so that:

1. **a machine can retrieve one note at a time** and have enough context to act, without reading the rest of the vault;
2. **a human can read many notes as one document**, without opening them one by one;
3. **nothing is silently lost or overwritten**: contradictions are recorded, superseded notes are marked, machine edits are proposed rather than applied.

The format is deliberately small. It fixes *what a note carries* and *which rules the vault obeys*. It does not fix how notes are produced, enriched, searched, ranked, composed or edited: those are implementations (§8).

## 2. Substrate

A Mosaix vault is a directory tree of plain-text files.

- Notes are UTF-8 files with the `.md` extension containing CommonMark Markdown.
- Each note MAY start with a YAML frontmatter block delimited by `---` lines.
- Notes reference each other with **wikilinks**: `[[Note title]]`, optionally `[[Note title|display text]]`, optionally with a heading `[[Note title#Heading]]`. A wikilink resolves by the target note's **basename without extension**, matched case-sensitively, anywhere in the vault.
- Embeds use `![[Note title]]` and `![[file.ext]]`, resolved the same way.
- Tags are `#tag` or `#namespace/tag` tokens in the body, or entries of the `tags` frontmatter list. The two forms are equivalent.

Any tool that reads Markdown files from disk can read a Mosaix vault. No application is required. Obsidian is the reference host application (§9), not a dependency.

## 3. The note (the "tile")

A **note** answers one question. If a draft answers two, it is two notes. The body length is not constrained; the *scope* is.

### 3.1 Frontmatter — CORE (required for conformance)

| Key | Type | Written by | Purpose |
|---|---|---|---|
| `title` | string | human, or derived from the filename | the name of the node |
| `id` | ULID (26 characters, Crockford Base32) | system | stable identifier for this note; survives renames; used as the primary reference target. Required; unique among notes that are not superseded |
| `updated` | date `YYYY-MM-DD` | human or system | last substantive change; drives staleness of the note. A value that is not a date is a warning |
| `tags` | list of strings | human | taxonomy and filtering |
| `question` | string | human | optional, recommended — the single question this note answers (R1: atomicity); MUST end with `?`. Alias: `domanda`. Validated when present |
| `summary` | string, 120–240 characters | human or enrichment | one declarative sentence saying what the note contains; the unit a machine reads first |
| `keywords` | list of 6–8 lowercase strings | human or enrichment | how someone would search for this note: synonyms, spoken-language phrasings, questions. MUST NOT duplicate `tags` |
| `entities` | list of `{name, type}`, at most 12 | enrichment or human | named things in the note; `type` MUST be one of `person`, `company`, `product`, `project`, `tool`, `place`, `document`, `event`, or a type declared in the meta note (§5.4) |
| `relations` | list of `{from, type, to}` | enrichment or human | typed links between named entities; `type` is a short verb phrase in the present tense (`owns`, `depends on`, `supplies`), or a value from the vault's relation vocabulary if one is declared. A relation between this note and another note MAY be written `{target, type}`: `from` is the note itself (§4.1); tools SHOULD write the full form |
| `links` | list of strings | enrichment or human | wikilink targets this note points to; each MUST resolve to an existing note |
| `rev` | string, 12 hex chars | system | hash of the body at the time `entities`, `relations` and `links` were last computed; a mismatch with the current body means the metadata is stale |
| `origin` | enum string (`human`, `distilled`, `observed`) | human or system | who wrote the note: `human` = written by a person; `distilled` = synthesised or generated from other notes/sources; `observed` = captured from an external system or event. Optional, recommended; when present MUST be one of the three values. Alias: `origine` |
| `as_of` | date `YYYY-MM-DD` | human | when the described fact was true, distinct from `updated` which records when the note was last edited. Optional, recommended; when present MUST be a date `YYYY-MM-DD`. Alias: `data_fatto` |

Notes:

- `summary` MUST NOT repeat the title and MUST NOT begin with "This note…" or its equivalent. It is written for a reader who has not opened the note. If `question` is present, `summary` SHOULD answer it.
- **`id` format and generation.** `id` MUST be a valid ULID: 26 characters in the Crockford Base32 alphabet (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`), with the first character in `0–7` so that the encoded 48-bit millisecond timestamp does not overflow. Generators MUST produce a new random ULID for each note at creation time; they MUST NOT reuse or derive it from the note's content or filename.
- **Reference resolution.** When a `links` entry (or any frontmatter field that references another note) is a valid ULID, checkers and tools MUST resolve it by matching against the `id` fields of other notes first. If no note with that `id` is found, the reference is an error. A string that is not a valid ULID is resolved by filename (basename without extension, case-sensitive), as in prior versions. This allows notes to be renamed without breaking references.
- **`id` is required and unique.** Every note outside `_inbox/`, `_private/` and declared payload folders MUST carry a valid `id`, and no two notes that are not superseded MAY carry the same one. A superseded version (R7) MAY keep the `id` of the note that replaced it: the `id` names the note across its versions, and a reference by `id` resolves to the version that is not superseded. Under 1.x a missing or invalid `id` was a warning; a vault that still declares 1.x keeps that treatment (§11).
- **Aliases.** A vault MAY write any CORE key under an alias declared in its meta note (§5.4); checkers treat a declared alias as the canonical key. The following aliases are recognised by default, so that vaults created before this version remain conformant: `mcp_entita` → `entities`, `mcp_relazioni` → `relations`, `mcp_collegamenti` → `links`, `mcp_rev` → `rev`, `aggiornato` → `updated`, `titolo` → `title`, `riassunto` → `summary`, `parole_chiave` → `keywords`, `origine` → `origin`, `data_fatto` → `as_of`, `domanda` → `question`; inside entity and relation items, `nome` → `name`, `tipo` → `type`, `da` → `from`, `a` → `to`; and the entity type values `persona azienda prodotto progetto strumento luogo documento evento` → `person company product project tool place document event`.
- `entities` SHOULD list at most 12 items. A note that names more things than that is usually answering more than one question (R1); a checker reports the excess as a notice (§10). MOCs and the meta note are exempt: listing is their job.
- The canonical key order is `title · id · updated · [domain keys] · question · summary · keywords · entities · relations · links · rev · origin · as_of`. Tools SHOULD preserve it.
- **The body is never touched by metadata operations.** Any process that rewrites frontmatter MUST leave the body byte-identical.

### 3.2 Frontmatter — reliability axes (recommended)

Two independent questions, answered by two independent markers. They MAY be expressed as frontmatter keys, as tags, or as inline symbols in the body; a vault MUST choose one convention and document it in its meta note (§5.4). The recommended convention is a `status` key.

**Axis A — is it true?**

| Marker | `status` value | Meaning |
|---|---|---|
| ✅ sourced | `sourced` | comes from a document, a system, or a working conversation; the source is named |
| ⚠️ to confirm | `to-confirm` | hypothesis, draft, placeholder; not yet validated |
| — superseded | `superseded` | no longer valid, kept in place (R7) |

**Axis B — does it exist?** (used where the vault describes something being built)

| Marker | Meaning |
|---|---|
| 🟢 implemented | exists and works as described |
| 🟡 decided | decided, not built |
| ⚠️ open | undecided |
| ❌ excluded | decided against |

A statement may be ✅ sourced and 🟡 not implemented: a verified fact about something that does not yet exist. Keeping the axes separate is what lets a reader, months later, tell an intention from a fact. Default aliases for `status` values: `ok` → `sourced`, `confermare` → `to-confirm`, `superato` → `superseded`; `stato` → `status`.

### 3.3 Frontmatter — domain keys (per vault)

A vault MAY add any keys it needs (`campaign`, `client`, `country`, `reliability`, `stage`…). Domain keys MUST be declared in the vault's meta note (§5.4) with their allowed values. Undeclared keys are a conformance warning, not an error.

### 3.4 Note types

The `type` key (or a `#type/...` tag) MAY classify notes. Four types have format-level meaning:

| `type` | Role |
|---|---|
| `moc` | *Map of Content*: an entry point that narrates an area and lists its notes. A vault MUST have at least one, usually `Home` or `00-Index`. |
| `synthesis` | a synthesis written to be read alone as context for a task; lives in `_synthesis/` (§5.2) |
| `document` | a **composed document**: a note whose frontmatter lists the notes it is assembled from (§6); a **dossier** is a composed document gathered by a criterion (§6.1) |
| `log` | a **chronological record**: one note that accumulates dated entries over time — what happened, in order. Append rather than rewrite; `updated` tracks the latest entry. Distinct from the open-questions ledger (§5.3), which records contradictions and unknowns, and from the supersession arcs (R7), which record how a single note changed. |

Default aliases: `tipo` → `type`; `sintesi` → `synthesis`; `documento` → `document`.

### 3.5 Example

```markdown
---
title: Westguard — player card
id: 01JVKE4X2PFNRW8BQDP5MHCG2X
updated: 2026-08-12
tags: [player, industrial-coatings, competitor]
status: sourced
summary: "Nordic industrial coatings manufacturer present in 130+ countries with an own-brand line that undercuts distributors on price; the reference competitor for price."
keywords: [westguard, price competitor, own brand, nordic industrial coatings manufacturer, 130 countries, private label]
entities:
  - {name: Westguard, type: company}
relations:
  - {from: Westguard, type: competes with, to: Meridian}
links: [Coatings consolidation 2025, Strategic scenarios]
rev: a81c0d33ef21
---

# Westguard — player card

Sells in 130+ countries. Own-brand line undercuts distributors. ✅ sourced (company site, 2026-07).
See [[Coatings consolidation 2025]] and [[Strategic scenarios]].
```

## 4. Links and the graph

- A note MUST have at least one incoming wikilink from another note, or from a MOC. A note with no incoming link is an **orphan** and is a conformance error.
- Every wikilink MUST resolve. An unresolved wikilink is a conformance error.
- `links` is the machine-readable mirror of the note's outbound wikilinks. It MAY be a subset of the wikilinks in the body; it MUST NOT contain targets that do not exist.
- The notes, their `entities`, `relations` and wikilinks together form the vault graph. The graph is derived from files; it is never the source of truth.

### 4.1 The vault as a database (query model)

A vault can be queried like a database without leaving the files. This section fixes **what a query means**, so that every tool returns the same notes for the same query. How a tool evaluates it (scanning files, an index, a database) is out of scope (§8); an index is a cache that can be deleted without losing anything.

**Data model.** After aliases (§3.1, §5.4) are resolved, a vault is read as five relations:

| Relation | One row per | Columns |
|---|---|---|
| notes | note outside `_inbox/`, `_private/` and payload folders | `id`, path, `title`, `type`, `status`, `updated`, `as_of`, `origin`, `question`, `summary`, `keywords`, `tags`, `rev`, whether `rev` matches the body, whether the note is superseded, and every other frontmatter key (domain keys included) |
| tags | note and tag | a hierarchical tag also yields its prefixes: `dossier/client` → `dossier` |
| entities | note and entity | `name`, `type` (canonical) |
| relations | note and relation | `from`, `type`, `to` |
| links | resolved link | source and target note |

An **entity is identified by its name** across the vault, ignoring case and surrounding spaces: two notes naming `Northline Foods` name the same entity. A relation written `{target, type}` has `from` = the note itself and `to` = the target note, and its target counts as a link. Superseded notes (R7) are left out of every query unless it asks for them.

**Filters.** A query is a map; every key present must hold (AND), and the values listed under one key are alternatives (OR):

| Key | Selects the notes |
|---|---|
| `types` | whose `type` is one of the values |
| `tags` | carrying one of the tags (or a tag under it) |
| `folders` | under one of the folders |
| `paths` | named by path, file name or `id` |
| `entities` | naming one of the entities |
| `entity_types` | naming an entity of one of the types |
| `documents` | naming one of the source documents (an entity of type `document`) |
| `relations` | carrying a relation matching one of the patterns `{from?, type?, to?}` |
| `links_to` | linking one of the notes |
| `linked_from` | linked by one of the notes |
| `where` | whose columns satisfy every condition: `{column: value}` or `{column: {op: value}}` with `=` `!=` `<` `<=` `>` `>=` `in` `exists` `contains`. Equality ignores case; dates compare as `YYYY-MM-DD` and a value that is not a date never satisfies a date comparison; numbers compare as numbers; a list column matches if any value does |
| `text` | where every word appears in the title, summary, question, keywords or body |
| `stale` | whose `rev` does (or does not) match the body |
| `include_superseded` | also superseded notes, when true |

A key or operator not in this table is an error, never an empty condition. Ranking, ordering and limits are tool options, not part of the meaning of a query.

**Graph.** Two operations read the graph: *triples* (relations matching `{from?, type?, to?}`) and *neighbourhood* (what is reachable from a note or an entity within a number of hops, over relations, mentions and links). A name that is a note stands for that note.

The reference implementation (`mosaix-format` on PyPI: `Vault.query`, `mosaix query`, MCP `query`) passes the query corpus in `tests/query/`.

## 5. Vault structure

### 5.1 Free layout, reserved names

Folders are free. Numbered prefixes (`00-Index`, `01-Company`, …) are a common convention and are read as a **reading order**, not a build order. Four folder names are reserved:

| Folder | Content |
|---|---|
| `_meta/` | the vault's own governance: meta note, taxonomy, open questions (§5.4) |
| `_synthesis/` | synthesis notes written to be consumed alone as context |
| `_dossier/` | dossiers: notes that gather other notes by a criterion (§6.1) |
| `_inbox/` | material that has entered the vault but has not yet been turned into notes; nothing in `_inbox/` counts toward conformance |

`_sintesi/` is recognised as an alias of `_synthesis/`. A vault MAY additionally keep a `_private/` folder excluded from version control for personal working material. Nothing in `_private/` is part of the vault. Folders holding content exports that are not notes MAY be declared as **payload** in the meta note and are then excluded from the frontmatter check.

### 5.2 Synthesis notes

A `_synthesis/` note condenses an area of the vault into a text that can be read alone. It MUST link to the notes it summarises. It is the recommended unit to hand to a machine or a newcomer before any task in that area. It is *not* a substitute for the notes: when it disagrees with a note, the note wins and the synthesis is stale.

### 5.3 Open questions ledger

The vault MUST have one note that lists what is not yet known or is contradictory. Its canonical location is `_meta/Open questions.md`. Each entry records: the question, the competing versions with their dates and sources, the practical consequence of choosing one over the other, and who is expected to resolve it. `Assunzioni da confermare.md` and `Domande aperte.md` are recognised as aliases.

### 5.4 Meta note

The vault MUST have a note (`_meta/Conventions.md`, or a `README.md` / `CLAUDE.md` at the root) that states: the folder contract (which question each folder answers), the reliability convention chosen (§3.2), the domain keys and their values (§3.3), the tag taxonomy with every tag in use, any aliases for CORE keys, any additional entity types, an optional closed relation vocabulary, any payload folders, and the people responsible for areas. The taxonomy MAY live in its own note inside `_meta/`. **A tag used in a note and absent from the taxonomy is reported as a notice (§10).** The taxonomy is updated in the same change that introduces the tag.

The meta note declares these in its frontmatter so that tools can read them. This block is part of 1.0: the reference checker reads it (`aliases`, `entity_types`, `entity_registry`, `relation_types`, `relation_vocabulary`, `payload`, and `tags` as the taxonomy).


```yaml
mosaix: "2.0"
folders: {01-Company: who they are, 02-Market: where they sell}
reliability: {key: status, values: [sourced, to-confirm, superseded]}
tags: [moc, meta, ledger, player, market]
domain_keys: {client: string, country: ISO-3166 alpha-2}
aliases: {aggiornato: updated}
entity_types: [department, regulation]
relation_types: [owns, supplies, competes with, depends on]
payload: [exports/]
maintainers: [{name: A. Fiorino, area: market}]
```

All are optional except `mosaix`.

Two optional blocks, available since 1.2, give the taxonomy of entities and relations more structure. A vault that omits them stays conformant.

**A declared vocabulary is closed.** When the meta note declares `relation_types` or `relation_vocabulary`, every relation in the vault MUST use one of the declared types (E024; a warning under 1.x). A vault that declares neither may use any short verb phrase. Declaring a vocabulary is optional.

- **`entity_registry`** extends `entity_types`: a map from an entity type to its `aliases` and an optional `description`. A checker MUST accept the canonical name and every listed alias as a valid entity `type`. `description` is for people and is never validated.
- **`relation_vocabulary`** declares the relation types of the vault: a map from a relation type to optional `from` and `to` lists of entity types and an optional `description`. When present it takes the place of `relation_types`. A checker MAY also warn when the entity types on either side do not match `from` or `to`; it never reports an error for either.

```yaml
entity_registry:
  department: {aliases: [dipartimento, reparto], description: "Organizational unit"}
  regulation: {aliases: [normativa], description: "Industry standard or regulation"}
relation_vocabulary:
  owns: {from: [company], to: [product, department]}
  supplies: {from: [company], to: [company]}
```

## 6. Composed documents

Atomic notes are for machines. Humans read documents. The format therefore defines a note type that is a **view over other notes** without duplicating them.

A note with `type: document` MUST carry:

| Key | Type | Meaning |
|---|---|---|
| `fragments` | ordered list of note titles | the notes that make up the document, in reading order |
| `pool` | list of note titles (optional) | candidate notes considered but not included |
| `layout` | map (optional) | presentation hints (cover, sections, page format); free-form |

Default aliases: `mcp_frammenti` → `fragments`, `mcp_pool` → `pool`, `mcp_layout` → `layout`.

Example of a composed document's frontmatter, with a `layout` map. The map is free-form; the keys shown are the ones the reference implementations use, and a tool MUST ignore keys it does not understand:

```yaml
type: document
fragments: [Coatings consolidation 2025, Westguard — player card, Strategic scenarios]
pool: [Coatings trade fairs Europe 2026]
layout:
  cover: {title: Market entry brief — Industrial Coatings, Europe, subtitle: Board reading, date: 2026-09-03}
  page: A4
  sections:
    - {title: Market, fragments: [Coatings consolidation 2025, Westguard — player card]}
    - {title: Recommendation, fragments: [Strategic scenarios]}
  show: [summary, status]      # what of each fragment's frontmatter is printed
```

Its body MAY contain narrative connecting the fragments and MAY embed them with `![[Note]]`. The rule is: **the fragments stay atomic and separate; the document is only the view that joins them.** An edit made while reading the composed document belongs to the fragment's note, not to the document.

Because the composed document is itself a note, it inherits versioning, review, search and linking for free. No second storage channel is needed.

### 6.1 Dossiers

A composed document is assembled by hand, in a reading order someone chose. A **dossier** is a composed document whose fragments are chosen by a **criterion**: it gathers the notes of the vault around something — a topic, a customer, a project, an application, a source document — so that a question that spans many notes starts from a group already made. A dossier holds **links only**. It never copies the text of its notes.

A dossier is a note in the reserved folder `_dossier/`, RECOMMENDED at `_dossier/<kind>/<title>.md`, with `type: document` (or `type: moc` when it is also an entry point). It carries a `dossier` map and the membership lists:

| Key | Type | Meaning |
|---|---|---|
| `dossier.kind` | string | what the dossier gathers around: a **free** word chosen by the owner or by the model (`customer`, `application`, `document`, …) |
| `dossier.criterion.description` | string | the rule of membership in natural language, written so that it holds for notes that do not exist yet |
| `dossier.criterion.filters` | map (optional) | machine filters: a query (§4.1); all its keys must hold. 1.3 defined `folders`, `types`, `entities`, `documents`; every §4.1 key may be used |
| `dossier.basis` | enum | how it was made: `document` (automatic, one per source document), `model` (proposed by an automated process, approved by a person), `owner` (made by a person). Called `origin` until 1.3; `origin` is still read as an alias inside the `dossier` map, with a warning (W012), so that it is not confused with the note-level `origin` of §3.1 |
| `members` | list of note titles | the notes that answer the criterion, as last computed |
| `added` | list of note titles (optional) | notes a person added by hand |
| `excluded` | list of note titles (optional) | notes a person took out by hand |
| `external_links` | list of URLs (optional) | resources outside the vault |
| `members_rev` | 12 hex chars (optional) | hash of the sorted resolved members, so a tool sees that the group changed and the summary is stale |

`fragments` and `links` of a dossier are **derived**: `members` ∪ `added` − `excluded`, restricted to notes that exist. The body SHOULD be the summary followed by the wikilinks of the fragments, grouped by folder, and the external links.

The rules of a dossier:

- **An exclusion is a decision.** No automated process may remove an entry from `excluded`, nor put an excluded note back in `fragments` or `links`. Likewise only a person adds to `added`.
- **New notes join, they do not rebuild.** When notes enter the vault, an automated process SHOULD add each to the dossiers whose criterion it answers and SHOULD propose a new dossier only for notes that no dossier gathers. A new dossier, a union of two dossiers or a split of one is a proposal for review (R8), with its reason.
- **The dossier of a source document is automatic** (`basis: document`): one per imported document, its members are the notes made from that document.
- A dossier is a view (R5): when it disagrees with a note, the note wins.

Default aliases, so that vaults written in Italian stay conformant unchanged: inside the `dossier` map, `tipo` → `kind`, `criterio` → `criterion`, `descrizione` → `description`, `filtri` → `filters`, `cartelle` → `folders`, `tipi` → `types`, `entita` → `entities`, `documenti` → `documents`, `base` → `basis`, `origine` and `origin` → `basis` (deprecated, W012); at the top level, `membri` → `members`, `aggiunte` → `added`, `esclusioni` → `excluded`, `link_esterni` → `external_links`; values `documento`/`catalogo` → `document`, `modello` → `model`, `proprietario` → `owner`.

```yaml
title: Customer — Northline Foods
type: document
tags: [dossier, dossier/customer]
dossier:
  kind: customer
  criterion:
    description: Notes about Northline Foods as a customer — orders, offers, complaints, contacts.
    filters: {entities: [Northline Foods]}
  basis: owner
members: [Northline order 2026-03, Northline complaint — valve leak, Offer 2026-118]
added: [Trade fair Bologna 2026]
excluded: [Offer 2026-118]
fragments: [Northline order 2026-03, Northline complaint — valve leak, Trade fair Bologna 2026]
links: [Northline order 2026-03, Northline complaint — valve leak, Trade fair Bologna 2026]
external_links: [https://northline.example/procurement]
members_rev: 3f9c1a0b77e2
```

## 7. Rules of the vault

A conforming vault obeys the following. R1–R5 are verifiable from files; R6–R7 are process rules the meta note commits to.

- **R1 — Atomicity.** One note answers one question.
- **R2 — Self-description.** Every note carries the CORE frontmatter (§3.1).
- **R3 — Connectedness.** No orphans, no broken links (§4).
- **R4 — Declared taxonomy.** Every tag and every domain key is declared in the meta note (§5.4).
- **R5 — Composition over duplication.** Content that must be read together is joined with a composed document (§6) or a synthesis (§5.2), never copied.
- **R6 — Record, don't resolve.** A contradiction between notes is entered in the open-questions ledger with both versions. Nobody picks a winner silently. Numbers, prices, dates and commitments to third parties are never chosen on behalf of the owner.
- **R7 — Supersede, don't delete.** A note that is no longer valid is marked superseded (`status: superseded`, `#status/archived`, or a banner) and left in place, because other notes link to it. Deletion is reserved for notes that were created in error.

### 7.1 Agent workflow recommendation

**Propose, don't apply (R8).** Any automated process that writes to the vault SHOULD write to a branch, a pull request, or a staging area that a human reviews. Automated processes SHOULD NOT write to the vault's main line directly. `rev` is the mechanism that lets a reviewer see whether a proposal was made against the current body.

This is a workflow recommendation, not a normative rule: a file cannot prove it was proposed rather than applied directly. The checker does not verify it. Skills and agent instructions carry it as a SHOULD.

## 8. Out of scope

The following are **not** defined by this specification. They are implementations, and different implementations may compete on them while producing and consuming conformant vaults:

- how `summary`, `keywords`, `entities`, `relations`, `links` are generated (enrichment);
- how documents are turned into notes (ingest, splitting, deduplication);
- how notes are retrieved for a task (search, ranking, embeddings, context budgets) and how queries are evaluated (indexes, databases); which notes a query selects is defined in §4.1;
- how composed documents are edited, paginated or printed (editors);
- how the vault is exposed to agents (MCP tools, APIs) or synchronised (git, mirrors);
- how the graph is visualised.

A vault produced by hand, with no tooling, can be fully conformant.

## 9. Host application profile: Obsidian

Obsidian is the reference host: its wikilink and embed resolution, tag syntax and frontmatter handling match §2 exactly. A vault MAY additionally use Obsidian features; they are **outside the format** and MUST NOT be required by any rule:

- Dataview queries, Bases (`.base`), Canvas, map plugins: views, not content. They SHOULD live inside notes so they are versioned with the vault.
- Callouts (`> [!tip]`): a vault MAY assign meaning to callout kinds; if so, the meaning is documented in the meta note.
- The `.obsidian/` folder is host state, not vault content; `workspace.json` SHOULD be excluded from version control.

Other hosts known to read the substrate (§2): Logseq, Foam, Dendron, Zettlr, and Markdown editors with wikilink extensions.

## 10. Conformance

A vault is **Mosaix 2.0 conformant** when a check over its files reports zero errors for:

| Check | Rule |
|---|---|
| Frontmatter present on every note outside `_inbox/`, `_private/` and declared payload folders | R2 |
| `title`, `updated`, `tags`, `summary`, `keywords`, `rev` present (canonical or aliased) | R2 |
| `id` present and a valid ULID on every note outside `_inbox/`, `_private/`, and payload folders | R2 |
| no two notes that are not superseded share an `id` | R2 |
| `question` ends with `?`; `origin` is `human`, `distilled` or `observed`; `as_of` is a date — each only when present | R2 |
| every relation type is in the declared vocabulary, when one is declared | §5.4 |
| `summary` length 120–240 characters | R2 |
| `keywords` count 6–8 | R2 |
| `entities` present on ≥ 80 % of notes; each `type` in the allowed set | R2 |
| every wikilink and every `links` entry resolves | R3 |
| no orphan notes | R3 |
| at least one `type: moc` note | §3.4 |
| open-questions ledger and meta note exist | §5.3, §5.4 |
| every `type: document` note lists ≥ 2 `fragments`, all resolving | §6 |
| every dossier carries `dossier.kind` and `dossier.criterion.description` | §6.1 |
| no note listed in a dossier's `excluded` appears in its `fragments` or `links` | §6.1 |

and zero or more **warnings** for: domain keys not declared, `rev` older than the body (stale metadata, only with `--check-rev`), `updated` that is not a date `YYYY-MM-DD`, an entity type neither in the base set nor declared in the meta note, a dossier whose `fragments` differ from `members` ∪ `added` − `excluded` (stale dossier), a dossier `basis` outside the allowed values, a dossier that still writes `origin`.

A checker also reports **notices**, which never affect conformance or the exit code: more than 12 `entities` on a note that is not a MOC, notes without any reliability marker, tags not declared in the taxonomy. Until 1.2.1 these three were warnings.

A reference checker, `audit_reference.py`, accompanies this specification. It uses only the Python standard library and produces the table above. Its output is the conformance report.

## 11. Versioning of this specification

Versions follow `MAJOR.MINOR.PATCH`. A MINOR version may add optional keys, note types or warnings; it never turns a conformant vault into a non-conformant one. A MAJOR version may. Vaults MUST state the version they target in their meta note (`mosaix: "2.0"`).

**Checking a vault that declares 1.x.** A checker validates against the MAJOR version the vault declares. A vault declaring any 1.x version is checked with the 1.x rules (missing or invalid `id` and undeclared relation types are warnings; the other 2.0 checks are not applied) and keeps its 1.x verdict; the findings that 2.0 would report are listed as notices. A vault moves to 2.0 by changing its declaration, once a check against 2.0 reports zero errors. The reference migrator (`mosaix_migrate.py --to 2.0`) does most of the work.

Shipped in 1.1.0: `id` — the stable ULID identifier. Shipped in 1.2.0: `question`, `origin`, `as_of` (optional) and the meta-note blocks `entity_registry` and `relation_vocabulary`. Shipped in 1.3.0: **dossiers** (§6.1) and the reserved folder `_dossier/`. Changed in 2.0.0 (RFC 0001): `id` required and unique; `question`, `origin` and `as_of` validated when present; a declared relation vocabulary is closed; `dossier.origin` renamed `dossier.basis`; checkers honour the declared version. Added in 2.1.0 (RFC 0002): the query model (§4.1), `criterion.filters` as a query, and the note-to-note relation form `{target, type}`. Nothing that was conformant stops being so.

## 12. Acknowledgements and provenance

The format was extracted from three vaults in production use (code documentation, industrial market intelligence, education marketing), by measuring which conventions each had invented and keeping the intersection that a machine could rely on. Those vaults used Italian key names; they are kept as default aliases so that they remain conformant unchanged. The two-axis reliability model, the open-questions ledger and the supersede-don't-delete rule come from the practice of working with several sources of different dates. The composed-document type comes from the observation that a vault of good atomic notes is unreadable by the people who need it most.

---

**Citing this specification.** Fiorino, A. (2026). *Mosaix Format — Specification v2.0.0*. https://mosaixformat.org — source tag `mosaix-format/spec@v2.0.0`.

*Mosaix Format v2.0 — a format by SLIM — © 2026 Andrea Fiorino — CC BY-SA 4.0.*
