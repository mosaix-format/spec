# Vault methods benchmark: protocol (draft)

Status: **draft, not frozen.** No run of this protocol has been made; a 10-question smoke test
of the code (2026-12-12, 0.0024 $) is not a run of the protocol. The protocol is committed and frozen
before the first paid run; any later change is a new protocol version with its own runs.

## 1. Question

`bench/rag-vs-mosaix` compares a Mosaix vault with RAG and with agents over raw files. It answers
"does a cheap model need a structured knowledge base to see that two sources disagree?". It does
not answer **"why this knowledge base and not another one?"**: the Mosaix arms differ from the
others both in how the knowledge is stored and in how it is reached (Mosaix-specific tools), so
the two effects cannot be told apart.

This benchmark keeps the model, the sources and the way notes are reached fixed, and changes only
the **vault methodology**: how the same knowledge is written into notes.

### What the first round measures: the raw format

The first round is a comparison of **formats**, taken raw: the same reconciled knowledge written
the way each methodology writes it, reached by the same neutral means (the same search, then
either the whole notes or the fields the format defines, read with a plain parser). It yields a
scorecard: per methodology, quality of the answers, provenance, traceability and cost.

It does not measure, and the results never claim:
- the Mosaix import (the reconciliation of the sources): every vault receives its result;
- any server or MCP, Mosaix's included: they come later (level B, section 4);
- updates and writes by agents: later rounds.

### Hypotheses

Revised on 2026-12-12, before any paid run of this protocol: the zero-cost check (section 5)
showed that M2, BM, OKF and MX all put both values in front of the model for every question, so
a superiority hypothesis on `C_surfaced` alone could end in a tie that says nothing. The
10-question smoke test run that day (MX only, Luna) checked the plumbing and is not evidence.

- **H1 (primary): same quality with less context.** With field access (A1), a Mosaix vault is not
  worse than the honest Markdown vault (M2) on `C_surfaced` by more than 5 points, **and** puts
  at most half as many input tokens in front of the answering model.
- **H1b (secondary).** Mosaix is better than M2 on `C_surfaced` (the superiority form of the
  old H1). With 60 conflict questions only a large difference can be detected; see section 6.
- **H2.** Same comparisons against Basic Memory and OKF vaults built by their documented rules.
- **H5 (provenance).** On the provenance set, Mosaix has `P_correct` at least as high as M2, BM
  and OKF.
- **H6 (traceability).** The refs of Mosaix answers name what the model was given
  (`refs_grounded`, section 5) at least as often as those of the other vaults.
- **H3.** On agreement questions (`A_correct`) no methodology is worse than Mosaix by more than
  5 points: a vault that flags conflicts must not invent them.
- **H7 (long chains).** Along 20-turn conversations, Mosaix with field access keeps `turn_ok`
  in the last five turns within 5 points of the first five, and keeps the context of the last
  turn at most half of M2's. Measured on the chain set (section 5); a second round, after the
  first.
- **H8 (correctness and noise).** Mosaix answers have no more `invented` values and no more
  `noise` than those of M2, BM and OKF. Reported for every set.
- **H4 (update).** After a source update, Mosaix gives the current value with its state more often
  than the other methodologies. Phase 2; see section 7.

A result where Mosaix ties with the honest Markdown vault (M2) is a valid outcome and is published
as such. It would mean that Mosaix's value is not in answering, and would have to be looked for
elsewhere (maintenance, validation, updates).

## 2. Data

The synthetic public corpus of `bench/rag-vs-mosaix` (generator version 1, seed 20261210): ERP API
records and a 2022 catalogue printed by family and size, 60 frozen conflict questions and 40
agreement questions, gold known by construction. The question sets are `direct` (with the item
name), `vague` (family, size, packaging) and `followup` (a short conversation, then "and what is
its ...?").

**Known bias, stated up front.** The corpus is ours, and its conflicts are exactly the kind the
Mosaix import detects. That is why the comparison is between vaults that all receive the same
reconciled data (section 3). It is not a test of whether Mosaix finds conflicts others miss.

## 3. Vaults

### Common rule: the join is given to every vault

Linking a catalogue row (printed by family and size) to an ERP item is entity resolution done by
the Mosaix import. Plain Markdown, Basic Memory and OKF have no import of their own: anything we
wrote for them would be our design, not theirs. So every builder reads the **same reconciled
records** (item, attribute, value per source, catalogue page) taken from the Mosaix vault, and
differs only in how it writes them. The join is credited to the Mosaix importer and is **not**
measured here.

Every vault contains the same material:
- one note per item, family, norm, chapter and application;
- one note per catalogue page, with its printed tables.

Only the item notes differ in how they record values that disagree. (A "last import wins" Markdown vault is not a separate arm: since the catalogue pages are kept, it would be the same as M0.) Every builder is
deterministic, takes no paid calls and writes a manifest with hashes.

### Atomicity of the Mosaix vault (R1)

Mosaix 2.1 R1: a note answers one question; the scope is constrained, not the length. The
synthetic vault was checked note by note (December 2026):

| folder | notes | body, median / max characters | prose paragraphs, max | verdict |
|---|---|---|---|---|
| `notes/item` | 735 | 738 / 828 | 1 | atomic: one item, its fields and values |
| `notes/family` | 80 | 846 / 1,024 | 1 | atomic: one family, its construction, links to its items |
| `notes/norm`, `chapter`, `application` | 43 | ≤ 956 | 1 | atomic |
| `_dossier` | 1 | 2,999 | 1 | composed document (§ composed documents): allowed |
| `catalogue_pdf` | 72 | 1,224 / 1,569 | 5 | **not atomic**: one page answers construction, standards, applications, ordering and every value of up to 10 sizes |

The catalogue pages are the 2022 PDF converted to Markdown, kept as `type: excerpt` with full
frontmatter. Atomicity is a rule of Mosaix, not of the other methodologies, so:

- **MX** (Mosaix as the specification asks): each catalogue page is split into atomic notes, one per
  printed fact: construction, standards, temperature range, applications, features, one note per
  size row, and for chapter pages the list of families. The ordering sentence, identical on every
  page, becomes one shared note. The page itself becomes a composed document (`type: document`,
  `fragments`), links only. Each item note links to its own catalogue row note instead of the
  page. Every knowledge note gets `question`.
- **MXp** (control): the frozen Mosaix vault, catalogue pages whole, declared a payload folder in
  the meta note. It is the vault the earlier runs used, plus that one line. MX vs MXp measures what
  the atomic split changes on its own.
- **M0, M2, BM, OKF**: catalogue pages whole, as their methodologies have no atomicity rule.

The MX builder fails if a knowledge note (everything except `_meta/`, `_dossier/` and composed
documents) has more than one H1, more than one prose paragraph, or a body over 1,500 characters,
and the vault must pass `mosaix check --check-rev` with no errors. For the other vaults the same
check is only reported.

### The vaults

| id | methodology | item note: a value two sources disagree on | state of the item |
|---|---|---|---|
| **M0** | Plain Markdown, one source per note (Obsidian style) | the item note has the ERP value only; the catalogue value stays on the catalogue page note, linked with `[[...]]` | none |
| **M2** | Plain Markdown, honest | both values, each with its source, in the attribute table (`210 (ERP API); 189 (catalogue 2022)`) | none |
| **BM** | Basic Memory | two observations of the same category: `- [max_temperature_c] 210 (ERP API)` and `- [max_temperature_c] 189 (catalogue 2022)`; relations `- belongs_to [[Family]]` | none (the format has no status or source field; the source goes in the observation context, as its docs allow) |
| **OKF** | Open Knowledge Format v0.3 | both values in the body, each with a footnote whose label is a `sources[].id`; `sources:` lists both sources | `status` is `stable` (the format's values are draft, stable or deprecated, and none means "disputed"); no `verified` event |
| **MX** | Mosaix 2.1, atomic | `values_by_source` in the frontmatter, the ERP value in the table; the catalogue value also on the row note the item links to | `status: to-confirm` |
| **MXp** | Mosaix 2.1, catalogue pages whole (control) | as MX; the catalogue value on the whole page | `status: to-confirm` |

Sources for the rules:
- OKF: `SPEC.md` v0.3, sections 2, 3, 5, 6.
- Basic Memory: `NOTE-FORMAT.md` and the knowledge format page of its docs, December 2026.

Before building, each rule is checked again against these documents. The check is recorded in the
builder's docstring, with the date.

What is deliberately **not** done:
- No extension keys (`x-...`) are added to OKF and no custom frontmatter to Basic Memory to fake a
  conflict field. Each format is used as its documentation describes it.
- A "Mosaix-like" extension of the other formats would test Mosaix's idea in other clothes. It can
  be added later as its own arm, never in place of the documented ones.

An LLM-written wiki (a model writes summary pages from the sources) is left out of this protocol:
its import is paid and not deterministic. It may get its own protocol.

## 4. Orchestration

A methodology that classifies information into typed fields lets a tool return only the slice a
question needs instead of whole notes. That is what is measured first. Loading whole notes treats
every vault as text, and is kept as the control.

### Level A1: field access (primary)

The same pipeline for every vault. Only step 3 changes: it is the most selective read the format
defines in a standard way.

1. **query agent** (one model call, its only tool `search_notes`): from the question, and the
   conversation if there is one, it writes the search query, the question rewritten to stand
   alone, and the attribute asked, chosen from the 10 attributes of the corpus or `other`. With
   `other` (or no tool call) step 3 reads without an attribute: MX returns the whole
   `values_by_source`, BM every observation of the note.
2. **search** (code): the same index over the whole notes for every vault (same embedding, top 5).
   The index is not the context.
3. **read** (code):

   | vault | standard field access | what reaches the model |
   |---|---|---|
   | MX | Mosaix `query` (RFC 0002) on the notes found, `fields` = `type`, `status`, the attribute as a domain key, `values_by_source` (only the asked attribute), `source_ref`; never bodies. A catalogue row note found brings, through `linked_from`, the items it links | one line per note |
   | BM | the observations of the asked category, as Basic Memory indexes them | one or two lines per note |
   | M0, M2, OKF | none in the format | the whole note (12,000 characters at most) |

4. **answer agent** (one model call, no tools, no history): the rewritten question and the slice.

In the MX vault every value of an item's or a family's tables is also a domain key declared in
the meta note (`domain_keys`), quoted as printed ("0.40" stays "0.40"). Values in disagreement
stay in `values_by_source`, and the domain key holds the value of the table (the ERP's). Without
this, agreement questions could only be answered by reading the body, which `query` never
returns.

### Level A2: whole notes (control)

The same pipeline, with step 3 reading the whole notes for every vault, MX included. It measures
what a vault costs when it is used as text. The difference from A1 is the value of the
classification.

### Level A3: Mosaix with its schema (local runs)

Mosaix only. The model gets the vault's meta note (`_meta/Conventions.md`: the domain keys with
their types, the reliability key, the sources) once, in the instructions, and chooses at every
turn the fields it reads, or filters the notes with a typed query (`--where`, RFC 0002) instead
of the text search. The rows are printed as in A1, so the only change is who chooses what is
read. The other formats run as they work (A1): none is given a list of its categories or any
aid it does not have, because the comparison is between two ways of engineering a vault, not
between two prompts. A1 Mosaix runs on the same set as the reference.

A3 runs twice: with the vault's meta note as built, and with the meta note made conformant to
spec §3.3 and §5.4 (`make_meta_note.py`: the allowed values of `family`, the family codes with
their names, and the `cataloghi` key declared, both read from the vault). The second was added
after the first run showed the gaps (filters on the family name found nothing; no declared key
said the catalogue prints a value), so it is reported as a declared variant next to the first,
never in its place. The vault's notes are the same in both.

The schema chain set (`make_schema_chains.py`, 4 chains of 40 turns) adds two kinds of turn that
only metadata answers: **sources** (which sources give a value the sources agree on; gold from
the corpus) and **filter** (which items of a family, six items at least, have an attribute above
a threshold; gold from the ERP API records, checked against both vaults). A family question may
use 12 searches in every cell.

**What reaches the model (2026-12-16).** Records and JSON stay for queries and extraction; the
model is sent text (`--render`, recorded in the export and the manifest; `json` is how the runs
before this date printed rows). A search without `--fields` reads the notes found directly: the
body, then `status`, the source, the catalogues and, only where the sources disagree, each value
with its source; every other field is reached only by naming it. With `--fields` or `--where`,
one line per note, each value next to its field name, title and path included. The notes
themselves are not changed. Comparison and filter turns of new sets ask for the item's *name*:
in the vault `code` is the ERP code (sets frozen before this date say "code").

### Agent (secondary)

The same model with two generic tools, `search(query)` and `read_note(path)`, at most 8 turns.
Reported, but not part of the primary comparison.

### Level B: format with its own MCP server (secondary)

Each methodology is reached through its own server, as a user would reach it:
- **MX**: the Mosaix MCP server;
- **BM**: the Basic Memory MCP server (`bm_search`, `bm_read`, `bm_context`), installed locally;
- **M0, M2, OKF**: they have no server of their own, so they keep the generic tools of level A.

Level B measures products, not formats. It is reported separately and never merged with level A.

## 5. Measures

Per question, scored as in `rag-vs-mosaix/score.py`:
- conflict questions: `C_surfaced`, `C_partial_declared`, `C_hidden`, `C_wrong`;
- agreement questions: `A_correct`, `A_false_alarm`, `A_wrong`.

New in this protocol:
- **Provenance** (`P_correct`). For 30 of the 60 conflict questions, a second form asks "Which
  source gives {value} as the {attribute} of the item {sku}?".
  - Selection: the conflict questions sorted by sha256("provenance:" + id), the first 30; the
    first 15 ask for the ERP value, the next 15 for the catalogue value, so a model that always
    names one source scores 50% at most.
  - Gold: the source of the asked value. Outcomes: `P_correct` (the asked value is reported, and
    always with the gold source), `P_wrong_source` (reported with the other source), `P_missing`.
  - Frozen in `questions/questions-provenance.jsonl` (`make_provenance.py`, sha256 prefix
    `26acd8639156e2a4`); an existing file is never rewritten. The zero-cost check counts it as
    a conflict question (both values in the context).
- **Grounded refs** (`refs_grounded`): every value reported carries a ref that names something
  the answering model was given (a code, path, source_ref or page of 5 characters or more,
  found in its context). It replaces `traceable` of `rag-vs-mosaix`, which only checked that a
  ref was present: a made-up ref counted as traceable.
- **Attribute extraction** (`attribute_ok`): the query agent named the attribute asked. It
  separates a failure of the query agent from a failure of the format.
- **Invented values** (`invented`): the share of answers with a value the model was not given,
  i.e. a number (sign and unit aside) or a text that occurs nowhere in its context. In a chain
  the context is every context of the chain so far.
- **Noise** (`noise`): the share of answers with a value that answers nothing asked, i.e. that
  matches no gold value of the question. A right answer padded with other values is noisy.
- **Long chains** (`chains` set, `make_chains.py`): 20 chains of 20 turns, each on five items of
  one family, answered with the conversation before them. The query agent gets the questions and
  replies so far; the answer agent gets those and every context read before, as a chat keeps its
  tool results, so the context grows by what each vault's read gives at each turn.
  - Turns name the item explicitly, by a pronoun ("And what is its ...?", the item of the turn
    before), by the order it was first discussed ("Back to the first item ...") or repeat an
    earlier turn ("Remind me, ..."). Every turn has a gold value (A) or two (C): 63 of the 400
    turns ask a conflict.
  - Selection: families with more items in conflict first, then by sha256("chain:" + family);
    within a family, items with a conflict first; the conflicting attributes of an item are
    always asked. Frozen in `questions/questions-chains.jsonl` (sha256 prefix `4aca37f416bb27c4`).
  - Measures per turn: the outcome as above; `item_ok` (the query agent named the item meant);
    `consistent` (a repeated turn gives the same values as the first time); input tokens.
    Reported by position (turns 1-5, 6-10, 11-15, 16-20) and by how the item is named.
  - The heuristic driver answers each turn with its gold and resolves the reference (an oracle):
    it measures how the context grows, never quality.
- **Cost**: input and output tokens of the model and dollars per 1000 questions, from the API
  usage fields; number of calls per question. The search is counted apart (`search_usage`): with
  TF-IDF it is free.
- **Values with a unit.** A value is compared as a number when it is a number with an optional
  unit ("180 mm" is 180). Before 2026-12-12 `score.py` compared "180 mm" as text and counted it
  wrong (6% of the values of the earlier runs); the fix applies to both benchmarks.

**Run log.** Every run writes `log.jsonl`: one line per model call (the whole request and the
raw response, tokens, seconds, turn of the loop), per tool call (arguments and whole result) and
per code step (the query, the notes found with their scores, the context passed on, the parsed
answer). Every answer can be rebuilt step by step from it. `answers.jsonl` keeps the context of
each answer, so a wrong answer can be traced to the search or to the model.

**Zero-cost check** (`C_both_values_exposed`): before any paid run, every vault and orchestration
is dry-run. It records whether the context that would reach the model contains both values. A vault
where the context never contains both values cannot surface the conflict, whatever the model does.
This is reported next to the paid results.

## 6. Design and analysis

- **Models**: GPT-6 Luna (primary) and Ministral 8B (second, cheaper and weaker). No frontier
  models.
- **Cells of the first round**: 6 vaults × question sets (`direct`, `vague`, `followup`,
  `provenance`) × the pipeline with A1 × model. A2 is run for MX and BM only: for M0, M2, OKF and
  MXp the format defines no fields, so A2 is the same read as A1 and would repeat the same run.
  The chain set runs on the same cells in a second round, after the first, with its own
  budget. The agent orchestration and level B are later rounds.
- **Repetitions**: 3 independent runs per cell, all reported, never best-of.
- **Primary comparison** (fixed now, to avoid choosing it after the results): MX vs M2, Luna,
  level A1 (field access), `vague` set.
  - H1: the paired difference in `C_surfaced` (MX minus M2) over the 60 conflict questions,
    pooled over the 3 runs, with its one-sided 95% interval; H1 holds if the lower bound is above
    -5 points and MX's mean input tokens are at most half of M2's.
  - H1b: McNemar test on the per-question outcome of the first run; the other two runs are
    reported as a stability check. With 60 pairs it detects only differences of about 15 points
    or more; a smaller one is reported as "not detected", not as "no difference".
  - Every other comparison is reported as descriptive, without a significance claim.
- **Run rules**: those of `rag-vs-mosaix`:
  - committed code only;
  - a run name is used once;
  - interrupted runs are kept and renamed `-aborted`;
  - paid runs need the owner's approval of an exact amount;
  - reasoning is set, not left to the provider: `LLM_REASONING` (`off`, or an effort `low`,
    `medium`, `high`) goes into the request and the manifest, and every call records the
    reasoning tokens the provider reports (part of the output tokens). Added 2026-12-15, after a
    local reasoning model spent its whole output limit thinking: earlier API runs (Luna) sent
    nothing and did not record them, so whether they reasoned is not known.
- **Cost**: estimated from the dry runs and presented before any paid run.
- **Local runs** (`local_runs.py`, added 2026-12-12): the same cells answered by Claude Code
  subagents (Sonnet 5.5, Opus 5.5, Fable 5.2) on the owner's plan, with no API spend. `export`
  writes what each question puts in front of the answering model; the subagents read it and
  write their answers; `collect` builds a run folder and scores it with the same code. They
  differ from API runs, and the manifest says so:
  - the query agent is the heuristic stand-in, the same read for every model;
  - the subagent has Claude Code's system prompt on top of the instructions (the same for every
    vault);
  - single questions are answered in batches of 25 in one conversation, each from its own
    context; a chain is one conversation, turn by turn, each turn read only after the answer
    of the one before is written;
  - tokens of the answer are estimated; what each subagent really used is read from its
    transcript (`local_logs.py`): the transcript is copied next to its task, and a `log.jsonl`
    in the shape of the API runs' log (every model call with its tokens, fresh, cache write,
    cache read and output; every tool call with its arguments and whole result) and a
    `usage.json` with the totals are written next to it and gathered into the run folder;
  - every subagent's tool calls are checked in its transcript: only the reads of its task files
    and the writes of its answers. A batch with any other call is discarded.
  These are frontier models: they say whether the format matters with a strong model. Whether
  Mosaix works with cheap models stays a question for the API runs.
- **Local model ladder** (`local_models.py`, added 2026-12-12): a chain cell exported with
  `--self-search` answered by a model served on the owner's machine (LM Studio or any
  OpenAI-compatible server), at no cost, to vary capability below the subagents. The model gets
  the subagents' instructions; the search command is a tool whose calls run `vault_search.py`
  itself, so search, search log and score are the same code. Rules: up to 16 model calls a turn;
  8,192 output tokens; an empty reply (a reasoning model that spent its tokens thinking) is asked
  once more without tools, the same in every cell, and counted; the length of the reasoning is
  logged; `--no-think` turns a Qwen3 model's reasoning off. Each model's row says whether it
  reasons: reasoning and size are otherwise confounded.
- **Code**:
  - `build_vaults.py` builds the six vaults into an empty folder and writes their hashes;
  - `make_provenance.py` writes the provenance set; `make_chains.py` the chain set;
  - `dryrun.py` is the zero-cost check over every vault and set;
  - `run_vault.py` is one run: one vault, one set, one orchestration (`pipeline` with `--access
    fields` or `whole`, or `agent`), one model. It applies the run rules above and records the
    vault, corpus and question hashes in the run's manifest;
  - `vaultread.py` is the search and the reads of step 3, shared by the two;
  - `local_runs.py` exports the prompts of a cell for subagents and collects their answers;
    `local_logs.py` turns the subagents' transcripts into the runs' logs;
  - `make_hard_chains.py` writes the hard chain set (60 turns, comparisons, provenance);
  - `make_schema_chains.py` writes the schema chain set (40 turns, sources and filter turns);
  - `make_meta_note.py` writes the conformant meta note of the Mosaix vault (level A3, variant);
  - `local_models.py` answers an exported chain cell with a local model (the model ladder);
  - `tests/` runs everything on a small synthetic corpus with a scripted model: no network.

## 6b. The first paid round, revised (2026-12-15, before any paid run)

The round of section 6 was planned before the local runs. These showed three things that
change what a paid round should measure, so it is revised here, before it is run:

- with fixed fields (A1) Mosaix is read without its schema; the owner decided that each
  methodology is run as it works, Mosaix with its own native features (level A3);
- on single questions the zero-cost check and the subagents agree: every methodology puts the
  values in front of the model, and values, conflicts, comparisons and provenance reach 100%
  in every cell with Sonnet. The differences appeared on sources and filters, which only the
  schema chains ask;
- whether the model reasons changes the result and the time (section 6, run rules), and the
  model ladder confounds reasoning with size.

**Questions** (fixed now, before the results):

- **H9 (primary): a cheap model and the schema.** With GPT-6 Luna, Mosaix with its schema (A3)
  has `turn_ok` at least as high as Basic Memory as it is, on the fresh schema chains. Reported
  with the per-kind outcomes; F (filter) and S (sources) are where a difference is expected.
- **H10: reasoning.** The same comparison with Luna's reasoning off and on (`LLM_REASONING`):
  whether reasoning helps Mosaix more than Basic Memory (the difference of the differences).
  Descriptive.
- **H1 on chains (descriptive).** Mosaix with its schema against the honest Markdown vault
  (M2): the same quality, and the context of the last turn and the input tokens of each.

**Cells**: the fresh schema chain set (`questions-schema-chains-fresh.jsonl`, 4 chains × 40
turns), vaults `vaults-synth-2`, self-search through `local_models.py` with the OpenRouter
endpoint (the same tool, search code and scoring as the local ladder):

| cell | reasoning off | reasoning on |
|---|---|---|
| BM fields (as it is) | yes | yes |
| MX schema (A3) | yes | yes |
| M2 (whole Markdown notes) | yes | no: the most expensive cell, a control for H1 only |

**Repetitions**: 1 (the 160 turns of each cell are the sample); every number is descriptive.
**Budget**: one cap for the round, approved by the owner before it starts; each cell gets the
cap minus what is spent, and stops between turns when it passes it (`--budget`, `--spent`).
**Postponed**: the A1 round on single questions of section 6 (H1 as first fixed, H1b, H2, H5,
H6, H3, H8 on single questions) is not run now; its hypotheses stand for a later round.

## 7. Phase 2: updates (not in the first round)

A third source arrives: a 2027 ERP export that changes some values and confirms others. Each
methodology applies it with its own documented means:
- **MX**: new `values_by_source` entry and a status change;
- **OKF**: a `verified` event, or `deprecated` with `superseded_by`;
- **BM**: observations edited or added;
- **M0, M2**: the note edited.

Questions ask for the current value and its state. The builders and the gold for this phase are
written and reviewed before phase 2 is run.

## 8. What the earlier results are, under this protocol

- **`rag-vs-mosaix`, 47 complete runs**:
  - they show that without a structured knowledge base a cheap model rarely surfaces a conflict;
  - they do not separate format from access method, and the corpus favours Mosaix by construction;
  - the `mosaix-direct` 100% holds only for questions that contain the exact item name.
- **Pilot of `mosaix-preretrieval` and `mosaix-pipeline`** (N=1, uncommitted code): exploratory
  only. It showed that the orchestration changes results a lot, which is why it is fixed here. It
  is not used as evidence.
