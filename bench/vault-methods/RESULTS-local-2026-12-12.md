# Local runs, 2026-12-12: Sonnet 5.5 subagents, no API spend

Exploratory, not a protocol run: one model, 4 chains per cell, one repetition. Run folders in
`runs/sub-sonnet-*` (not in git); plan tokens per subagent in `local/plan_usage.jsonl`.

## 1. Pilot, reads done by code (stand-in query agent)
Vague set, 100 questions; 4 chains of 20 turns. MX and M2 only.
- Both 100% on every quality measure (C_surfaced, A_correct, refs_grounded, invented 0, noise 0,
  chains: every position, consistent repeats).
- Context: single questions 523 vs 1,203 tokens; last chain turn ~5,500 vs ~22,400.
- Plan tokens: ~78k vs ~130k per batch of 25 questions; ~77k vs ~125k per chain.

## 2. Self-search chains: the subagent writes the search itself (vault_search.py)
8 cells x 4 chains x 20 turns. All 32 subagents read only their turn files, in order, and wrote
only their answers; their only command was the search.

| cell | turn ok | C_surfaced | A_correct | item named right | last-turn context (tokens) | plan tokens / chain | searches filtered by the agent |
|---|---|---|---|---|---|---|---|
| BM fields | 1.00 | 1.00 | 1.00 | 1.00 | 2,420 | ~75k | 0% |
| MX fields | 1.00 | 1.00 | 1.00 | 1.00 | 5,450 | ~81k | 0% |
| M2 | 1.00 | 1.00 | 1.00 | 0.97 | 22,952 | ~83k | 90% |
| M0 | 0.81 | 0.00 | 1.00 | 0.94 | 22,280 | ~84k | 89% |
| OKF | 1.00 | 1.00 | 1.00 | 0.99 | 38,948 | ~87k | 93% |
| MXp | 1.00 | 1.00 | 1.00 | 1.00 | 41,924 | ~92k | 92% |
| BM whole | 1.00 | 1.00 | 1.00 | 1.00 | 23,382 | ~83k | 91% |
| MX whole | 1.00 | 1.00 | 1.00 | 1.00 | 55,038 | ~89k | 94% |

Every cell: invented 0, noise 0, consistent repeats 1.00; refs_grounded 1.00 except MX whole 0.75.
"Last-turn context" is what the search printed, summed over the chain (estimated tokens).

Findings:
- With a strong model, quality is the same for every format but M0, which keeps one value per
  attribute and so never reports a conflict (C_surfaced 0, by construction of the format).
- Where the search printed whole notes, the agent piped it through `head` or `grep` in about 90%
  of the searches, writing its own field filter; with MX and BM field access, never. The plan
  tokens are close (75k-92k) because of that filtering, and because Claude Code's own prompt is
  a large fixed part of each subagent. The filtering was not allowed by the instructions; it is
  reported, not discarded, because it happened in every verbose cell.
- Basic Memory's observations are the most compact read (2.4k at turn 20), ahead of Mosaix (5.5k).
- Limits: frontier model with a shell; 4 chains per cell; one repetition; synthetic corpus.

## Hard chains (60 turns, Sonnet subagents, self-search, fields access)

4 chains × 60 turns per cell; set `questions-hard-chains.jsonl` (sha256 `759aba7810ac3630`). Per cell: 177 A, 30 C, 21 X (comparison), 12 P (provenance) turns. Tool calls checked: every subagent read its turn, searched and wrote its answer in order; no pipes, no calls outside the rules.

| cell | turn_ok | A | C_surfaced | X_correct | P_correct | item_ok | consistent | invented | noise | context, last turn | plan tokens in per chain (real, from logs) | seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BM fields | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0 | 0 | 7,207 | 16.59M | 366 |
| MX fields | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0 | 0 | 17,308 | 18.38M | 454 |

Accuracy holds to turn 60 in every 5-turn bucket for both cells. The set does not separate them: every provenance turn asks about a value in conflict, where Basic Memory also writes the source, and the comparison turns use agreed numbers that a model reads as well from "42.4 mm" text. What Mosaix carries beyond Basic Memory (a source for agreed values, the review status, typed fields across many items) is not asked. Mosaix pays ~2.4× context on the last turn and ~11% more plan tokens.

Earlier tables in this file quoted `subagent_tokens` as plan use: that number is only the final context size. Real use is in each run's `usage.json`.

## Schema chains (40 turns, Sonnet subagents, self-search): Basic Memory as it is, Mosaix fixed fields, Mosaix with its schema

4 chains × 40 turns per cell; set `questions-schema-chains.jsonl` (sha256 `5c97163ccabfc31d`): 97 A, 16 C, 7 X, 8 P, 16 S (sources of an agreed value), 16 F (filter on a family of 6–12 items). Basic Memory runs as it works, with no aid. Tool calls checked: every subagent followed the rules (the `>` of a `--where` query is part of the query, not a redirection).

| cell | turn_ok | A | C | X | P | S correct / partial | F correct | F recall / precision | invented | noise | context last turn | plan tokens in per chain | searches per chain |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BM fields | 0.91 | 1.0 | 1.0 | 1.0 | 1.0 | 0.94 / 0.06 | 0.13 | 0.45 / 0.63 | 0 | 0 | 5,526 | 11.15M | 50 |
| MX fields (fixed) | 0.80 | 1.0 | 1.0 | 1.0 | 1.0 | 0 / 1.0 | 0 | 0.07 / 0.13 | 0 | 0 | 11,709 | 10.77M | 43 |
| MX schema | 0.85 | 1.0 | 1.0 | 1.0 | 1.0 | 0 / 1.0 | 0.50 | 0.50 / 0.50 | 0 | 0 | 13,316 | 11.95M | 46 |

What the numbers mean:

- **Filter.** With its schema Mosaix answered 8 of 16 filters exactly, every time it queried the family by its code (`family:MX2SC`). The other 8 queried it by its name (`family:"Pellion R4"`), found nothing and answered nothing: the meta note declares `family: string` without saying the value is the family code, while the spec (§3.3) asks for the allowed values. Basic Memory, searching item by item, got 2 of 16 exactly and about half the items.
- **Sources.** Every Mosaix answer named the ERP API only: `source_ref` names the ERP record and nothing in the declared fields says the catalogue prints the same value (the vault has it in `cataloghi` and `links`, but `cataloghi` is not declared in the meta note). Basic Memory named both sources in 15 of 16, inferring it from the absence of a conflict: its read shows no source for an agreed value. In this set every item asked is in the catalogue, so that inference is always right here; it would be wrong for an item the catalogue does not print.
- Values, conflicts, comparisons, conflict provenance, references back and repeats: 100% in all three cells; nothing invented.

### Variant: Mosaix with the conformant meta note (declared after the run above)

Same set, rules, model and vault notes; the meta note given is `meta/MX-Conventions-conformant.md` (`make_meta_note.py`, sha256 `c5b6fc4b53020cad`): `family` declares its allowed values (the 80 family codes with their names) and `cataloghi` is declared. Both are read from the vault and both are asked by spec §3.3 and §5.4. Basic Memory unchanged. Tool calls checked: all four chains followed the rules.

| cell | turn_ok | S correct | F correct | F recall / precision | refs_grounded | invented | context last turn | plan tokens in per chain | searches per chain |
|---|---|---|---|---|---|---|---|---|---|
| BM fields (as it is) | 0.91 | 0.94 | 0.13 | 0.45 / 0.63 | 0.96 | 0 | 5,526 | 11.15M | 50 |
| MX schema, meta note as built | 0.85 | 0 | 0.50 | 0.50 / 0.50 | 0.95 | 0 | 13,316 | 11.95M | 46 |
| MX schema, conformant meta note | **0.99** | **0.94** | **1.0** | **1.0 / 1.0** | 1.0 | 0 | 11,733 | 11.31M | 42 |

A, C, X and P stay at 1.0 in every cell. The one miss (sc03-t32) named the ERP API only. Mosaix's sources answers rest on a declared field (`cataloghi`), Basic Memory's on the inference that a value with no source is agreed, which this set cannot falsify (every item asked is printed in the catalogue).

## Repetition on fresh questions, with the fixed vault generator (Sonnet subagents, self-search)

Vaults rebuilt by the corrected `build_vaults.py` into `vaults-synth-2`: only `MX/_meta/Conventions.md` differs from `vaults-synth` (it now declares the family codes and `cataloghi` itself); the other five vaults are byte-identical. Set `questions-schema-chains-fresh.jsonl` (`make_schema_chains.py --fresh fresh-1`, sha256 `4a7ede712164625d`): same design, a new draw (21 of 160 item-attribute pairs also in the first set); of its 16 sources turns, 8 ask an item the catalogue prints (gold: both sources) and 8 an item it does not print (no row for its size in the family's table of the raw catalogue; gold: ERP API only). Every sources and filter gold checked against the raw sources and the rebuilt vaults. Basic Memory as it is; Mosaix with the schema access (A3).

Tool calls checked: all eight chains followed the rules, except that one Basic Memory subagent (sd02), at turn 9, rewrote its answer to turn 3 (a sources turn, from "ERP API" to "ERP API and catalogue 2022"). An answer given is not revised later in a conversation, so the first answer is scored; the transcript keeps both.

| cell | turn_ok | A, C, X, P | S both sources (8) correct / partial | S ERP only (8) correct / wrong | F correct | F recall / precision | invented | context last turn | plan tokens in per chain | searches per chain |
|---|---|---|---|---|---|---|---|---|---|---|
| BM fields (as it is) | 0.86 | 1.0 | 5 / 3 | 2 / 6 | 0.19 | 0.59 / 0.81 | 0 | 6,008 | 12.20M | 57.5 |
| MX schema (fixed generator) | **1.0** | 1.0 | **8 / 0** | **8 / 0** | **1.0** | **1.0 / 1.0** | 0 | 12,773 | 11.52M | 41.5 |

On questions not seen before, Mosaix with a conformant meta note answered all 160 turns right. Basic Memory's inference "no source shown, so the sources agree" fails where the catalogue does not print the item: 6 of 8 such answers named the catalogue too.

## Model ladder on the fresh questions: local models below Sonnet (LM Studio, at no cost)

The same two cells (Basic Memory as it is, Mosaix with its schema), the same set and vaults (`vaults-synth-2`), chains sd01 and sd02 only (80 turns per cell), answered by models served on this machine (RTX 4080 Laptop, 12 GB) through `local_models.py`: the instructions of the subagents, the search command as a tool (`vault_search`) that runs `vault_search.py` itself, the same scoring. Sonnet's row is from the repetition above (4 chains).

| model | reasons | cell | turn_ok | A | C | X | P | S correct / partial / wrong | F correct | F recall / precision | invented per answer | searches with `--fields` / `--where` | minutes (2 chains) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen3 0.6B | yes (default) | BM | 0.05 | 0 | 0 | 0.25 | 0 | 0.38 / 0 / 0.5 | 0 | 0 / 0 | 0.76 | — | 8 |
| | | MX schema | 0.075 | 0 | 0 | 0.75 | 0 | 0.38 / 0.25 / 0.25 | 0 | 0 / 0 | 1.0 | no tool call | — |
| Gemma 4 E2B (2B) | yes, little (see below) | BM | **0.74** | 0.90 | **0.50** | **1.0** | **1.0** | 0.5 / 0.5 / 0 | 0 | 0.10 / 0.50 | 0 | — | 14 |
| | | MX schema | 0.69 | **0.96** | 0 | 0.75 | 0.5 | 0.5 / 0.5 / 0 | 0 | **0.35 / 0.63** | 0 | 95 / 0 of 95 | 17 |
| Qwen3.5 9B | yes | BM | 0.84 | 0.98 | 1.0 | 1.0 | 1.0 | 0.5 / 0.5 / 0 | 0 | 0.30 / 0.50 | 0.025 | — | 35 |
| | | MX schema | **0.89** | 0.98 | 1.0 | 1.0 | 1.0 | 0.5 / 0.25 / 0.25 | **0.5** | **0.73 / 1.0** | 0 | 54 / 6 of 102 | 90 |
| Sonnet 5.5 (subagents) | yes | BM | 0.86 | 1.0 | 1.0 | 1.0 | 1.0 | see above | 0.19 | 0.59 / 0.81 | 0 | — | — |
| | | MX schema | **1.0** | 1.0 | 1.0 | 1.0 | 1.0 | see above | **1.0** | **1.0 / 1.0** | 0 | — | — |

What the ladder shows:

- **Below some capability the plain format wins.** The 2B model read Mosaix with fields of its choice (`--fields` in every search) but never filtered with `--where`: Basic Memory's plain lines served it better overall (0.74 against 0.69), while Mosaix still found more of a family's items (recall 0.35 against 0.10). The 0.6B model cannot use the search tool at all (one call in 80 turns with Basic Memory, none with Mosaix): it is the floor, not a comparison.
- **From 9B up Mosaix wins, and by more as the model grows** (+0.05 at 9B, +0.14 with Sonnet): the gain comes from the schema (`--fields`, `--where`) and is largest on filters.
- **Sources.** At 9B, 2 of 8 Mosaix sources answers were wrong (none with Basic Memory); with Sonnet Mosaix answered all 16 right. With 2 chains each kind has few questions (8 S, 4 F, 4 X, 4 P per cell): the per-kind differences are indicative.
- **Cost in time.** Mosaix gives a longer context, and a reasoning model reasons more on it: the 9B took about 90 minutes on Mosaix against 35 on Basic Memory.

Limits of this ladder:

- **Reasoning and size are not separated.** Every model reasons (Sonnet's subagents too: their transcripts have thinking blocks; their budget is set by Claude Code). The 2B was first reported here as not reasoning, inferred from its having no empty reply; a later run that logged reasoning tokens (2026-12-15) shows about 10,000 per chain: it reasons, little. Qwen3 14B, with reasoning on and then off (`--no-think`), was meant to separate the two; it was stopped after one chain of one cell: too slow on this machine. Its partial answers were deleted and are not counted.
- **Harness fix during the ladder.** A first 9B run had 34 of 80 empty replies: a reasoning model spent the 2,048-token limit thinking (`reasoning_content`) and replied nothing. That run was discarded. `local_models.py` now allows 8,192 tokens, logs the length of the reasoning, and asks once more, without tools, when a reply is empty (the same for every cell; the asks are counted: 9B 17 on Basic Memory, 28 on Mosaix; no reply left empty). The 0.6B and 2B cells ran before the fix: the 2B had no empty reply, the 0.6B one in 160.
- **Server errors.** The 9B Mosaix cell had 2 (a client timeout of 180 s and an LM Studio stream timeout); both turns were answered after the second ask. Basic Memory had none.

## GPT-6 Luna on the fresh schema chains (PROTOCOL 6b, 2026-12-15, paid)

Approved cap 4.00 USD; stopped by the owner at **1.90 USD** spent (recomputed from the tokens in
the logs; the round script counted each cell's running total again and believed 2.63, so it
would have skipped M2 wrongly: fixed, each cell now records its own spend). Reasoning off sent as
`{"enabled": false}` (0 reasoning tokens, checked); on = effort `medium`. M2 not run.

| cell | reasoning | turn_ok (4 chains) | turn_ok sd01–sd02 | S correct / partial / missing | F correct | F recall / precision | cost |
|---|---|---|---|---|---|---|---|
| BM fields | off | 0.79 | 0.83 | 0.25 / 0.31 / 0.44 | 0.06 | 0.39 / 0.75 | 0.25 |
| MX schema (JSON) | off | **0.88** | 0.88 | 0.50 / 0.50 / 0 | **0.50** | 0.50 / 0.50 | 0.69 |
| BM fields | medium | 0.84 | 0.81 | 0.38 / 0.44 / 0.06 | 0.06 | 0.25 / 0.62 | 0.24 |
| MX schema (JSON) | medium | stopped (sd01, sd02 complete) | **0.91** | — | — | — | 0.72 |

- H9: with Luna, Mosaix with its schema answers better than Basic Memory as it is (0.88 against
  0.79 with reasoning off; 0.91 against 0.81 on the two chains both finished with reasoning on).
  Mosaix is weaker on comparisons (X 0.43 with reasoning off) and better on provenance, sources
  and filters.
- Reasoning on costs Luna little (about 1,400 reasoning tokens a chain) and adds a few points to
  both.
- **Mosaix costs 2.8 times Basic Memory** with reasoning off. Its searches print 1,700
  characters on average against 250: Luna asks `summary` in 171 of 172 searches (44% of what it
  receives) and the rows are JSON (key names 24%). Every search stays in the conversation.

## What reaches the model: text, not JSON (2026-12-15/16, Sonnet subagents, no API spend)

Decided by the owner: records and JSON stay for queries and extraction; what is sent to a model
is text. Mosaix notes keep `summary`, `question`, `keywords` and the body's tables (they serve
search and people); duplication is handled when reading, by case:

- a note read directly (a search without `--fields`) gives its body as a person reads it, then
  `status`, the source, the catalogues and, only when the sources disagree, each value with its
  source (`vaultread.mx_lite`); the other metadata are reached only by naming them;
- `--fields` and `--where` print one line per note, each value next to its field name, title and
  path included (`vaultread.mx_rows`, `--render lines`; `table` and `json` kept for comparison).

Same set, vault, model and prompt as the Sonnet JSON run above; the instructions differ only in
the two modes and the output format. Tool calls checked: all chains followed the rules.

| Mosaix, Sonnet | JSON | text lines + lite read |
|---|---|---|
| values, conflicts, provenance, sources | 1.0 | 1.0 |
| comparisons and filters that ask for "the code" (23 turns) | 1.0 | 0 as scored; 23 of 23 name exactly the right items |
| characters per search | 951 | 832 (−13%) |
| context of the last turn | 12,773 | 11,707 (−8%) |
| plan tokens in | 46.1M | 47.3M |

- **The 23 turns.** At turn 1 every chain read a note directly and saw its body, where the vault
  writes `| code | E5X9D8D |` (the ERP code) and `| name | ZT1SN-16 |`. From then on, asked for
  "the code", Sonnet gave the ERP code, as the vault names it; the gold expects the name. The JSON
  run never read a body and took the title. The question set's wording disagrees with the vault's
  vocabulary: `make_schema_chains.py` and `make_hard_chains.py` now ask for the name. The frozen
  sets keep the old wording and the raw score stands.
- **Three attempts.** A first text run printed the note as `title (file)`, read as a code; a second
  labelled the path but the instructions had lost "title and path always come", so Sonnet asked
  for fields named `name` and `code`, which do not exist. Lesson: the format and the instructions
  that describe it are one thing.
- **Size.** In subagent runs the vault's text is a small part of each call (Claude Code's own
  prompt and tools weigh about 86,000 tokens a call), so the total barely moves. The saving counts
  where the vault's text is the bulk of the input: API runs such as Luna's.
- **A small model and the table.** Gemma 2B with the text table (2 chains) fell on filters
  (recall 0.35 → 0.03); the same `title (file)` label was used, so that run does not separate the
  table from the label.

### The same text format with GPT-6 Luna (2026-12-16, paid, 0.19 USD approved at a 0.40 cap)

Chains sd01 and sd02 of the fresh set (80 turns), reasoning off. The other two cells are the
earlier Luna runs, scored again on the same two chains. Costs are from tokens at list price.

| Luna, sd01–sd02 | Basic Memory | Mosaix JSON | Mosaix text |
|---|---|---|---|
| turn_ok | 0.825 | 0.875 | **0.963** |
| sources (S) correct | 0.50 | 0.50 | 0.62 |
| comparisons (X) correct | 1.0 | 0.50 | 1.0 |
| filters (F) correct | 0 | 0.50 | 1.0 |
| input tokens | 0.97M | 3.42M | 1.84M |
| cost | 0.10 USD | 0.35 USD | 0.19 USD |

- **Text halves the cost of Mosaix** (−46% input tokens) and raises its score. Mosaix still costs
  1.9 times as much as Basic Memory, for 0.96 against 0.83.
- **Luna was not misled by the "code" wording** that misled Sonnet: its comparisons and filters
  name the items as the gold expects.
- **Two chains only**, so each kind has few turns (4 comparisons, 8 filters, 8 source turns). The direction is
  clear; the size of each gap is not.

### All four chains, and Basic Memory twice (2026-12-17/18, paid, 0.44 USD approved at a 0.50 cap)

Mosaix in text on chains sd03 and sd04 completes the cell; Basic Memory was run a second time on
all four chains to see how much it moves between runs. Reasoning off. A first attempt at the
repetition stopped at turn 34 of sd01 when the session closed (0.04 USD); its answers are kept
aside in `interrupted-sd01/` and not scored.

| Luna, 4 chains (160 turns) | Basic Memory, run 1 | Basic Memory, run 2 | Mosaix JSON | Mosaix text |
|---|---|---|---|---|
| turn_ok | 0.79 | 0.78 | 0.88 | **0.97** |
| turn_ok by chain | 0.85 0.80 0.70 0.80 | 0.80 0.82 0.65 0.82 | | 0.95 0.97 0.95 1.0 |
| values (A) | 0.95 | 0.93 | 1.0 | 1.0 |
| sources (S) | 0.25 | 0.31 | 0.50 | 0.69 |
| filters (F) | 0.06 | 0 | 0.50 | 1.0 |
| comparisons (X) | 1.0 | 1.0 | 0.43 | 1.0 |
| provenance (P) | 0.75 | 0.75 | 1.0 | 1.0 |
| input tokens | 2.43M | 2.0M | 6.75M | 3.73M |
| cost | 0.25 USD | 0.21 USD | 0.69 USD | 0.38 USD |

- **Basic Memory is stable** (0.79 and 0.78), so the gap to Mosaix in text (0.97) is not noise
  of one run. Mosaix in text is above Basic Memory on every chain.
- **Text against JSON:** −45% input tokens and 0.88 → 0.97. Mosaix costs 1.5–1.8 times Basic
  Memory, against 2.7 times in JSON.
- **Where Mosaix's extra input goes** (estimated from the logs): about 45% is the fixed prompt
  (meta note and search rules, ~2,400 tokens a call against ~600), sent again on each of 324
  calls; about 55% is search results (724 characters a search against 248), because Luna asks
  for `status`, `source_ref` and `values_by_source` on every search and gets them for all five
  notes found. The conversation itself weighs the same in both formats.

## Lean reads: the library's text for models (2026-12-18, Sonnet subagents, no API spend)

`mosaix-py/src/mosaix/read.py` (issue #60) turns query records into the text a model is sent,
and leaves out what the model can assume or did not ask for:
- `status` when it is the vault's default (the first value of the reliability key);
- in `values_by_source`, the attributes the read did not ask for;
- when a search names a note exactly, the other notes found, which come as their titles only;
- the meta note's own bookkeeping (id, rev, tags, summary...).

The export option is `--render lean`. `local_models.py --tool-commands` writes the instructions'
search commands as the tool calls they are in API runs, without paths, for every format.

**Replay first.** The 169 searches Luna made in the text cell, run again through the lean
reader: 122,153 → 42,561 characters (−65%), with no asked value lost. 152 of the 169 searches
named the item exactly. They had returned five full notes of the same family, and now return one.

**Sonnet, fresh schema chains, 4 chains (160 turns).** Tool calls were checked: three chains
followed the rules. In sd01 the answer to turn 6 was written again during turn 7; the file is
consistent with turn 6's searches. Comparisons and filters are scored with the ERP codes mapped
to item names, because the frozen set asks for "the code" (see above).

| Mosaix, Sonnet | text lines | lean, no family list | lean |
|---|---|---|---|
| values, sources, provenance | 1.0 | 1.0 | 1.0 |
| comparisons (codes mapped) | 7/7 | 7/7 | 7/7 |
| filters (codes mapped) | 16/16 | **12/16** | 16/16 |
| searches | 168 | 191 | 168 |
| characters per search | 832 | 430 | **317 (−62%)** |
| context of the last turn (tokens) | 11,707 | | **6,218 (−47%)** |
| fixed prompt (characters) | 7,013 | 4,585 | 5,769 |

- **The family list is not redundant.** The first lean read also dropped the meta note's long
  enumerations (the 80 family codes with their names) as data reachable with a query. Sonnet then
  guessed codes (`UL2SN` for `UM2SN`), found nothing and left 4 filters empty. That list turns the
  name a person uses into the code a query needs. The library now keeps the values a field allows,
  however long.
- **Same answers, a third of the text.** With the list back, every right answer of the text run
  stays right, and what the searches print falls by 62%.

### Lean reads with GPT-6 Luna (2026-12-18, paid, 0.48 USD approved at a 0.55 cap)

4 chains, reasoning off, both cells with `--tool-commands` (search commands written as tool
calls, without paths, for every format). Comparisons and filters with ERP codes mapped to names.

| Luna, 4 chains | Basic Memory (runs 1, 2) | Basic Memory, tool commands | Mosaix text | Mosaix lean |
|---|---|---|---|---|
| turn_ok | 0.79, 0.78 | 0.86 | 0.97 | 0.94 |
| values (A) | 0.95, 0.93 | 1.0 | 1.0 | 0.99 |
| sources (S) | 0.25, 0.31 | 0.38 | 0.69 | 0.50 |
| provenance (P) | 0.75, 0.75 | 1.0 | 1.0 | 1.0 |
| comparisons, codes mapped | 7/7, 7/7 | 7/7 | 7/7 | 7/7 |
| filters, codes mapped | 1/16, 0/16 | 4/16 | 16/16 | 16/16 |
| input tokens | 2.43M, 2.01M | 2.16M | 3.73M | 2.42M |
| cost | 0.25, 0.21 USD | 0.23 USD | 0.38 USD | 0.25 USD |

- **Mosaix now costs about what Basic Memory costs** (0.25 against 0.23 USD, −35% from text), and
  still answers more turns right (0.94 against 0.86): every filter, against 4 of 16.
- **Shorter commands helped Basic Memory too:** 0.79/0.78 → 0.86, with values and provenance
  all right. The commands are the same for both formats, so the comparison stays fair.
- **Three source turns lost.** In the text cell, a search for the item also printed in full its
  catalogue page note, which shows that the catalogue gives the same value. Lean prints that note
  as a title only, and Luna named the ERP API alone (sd02-t03, sd04-t03, sd04-t23). The item's
  `cataloghi` field said the catalogue prints it, but Luna did not take that to mean the catalogue
  agrees.

### Every asked field answered (2026-12-18, paid, 0.26 USD approved at a 0.30 cap)

First remedy tried, offline only: print in full the notes linked to the exact hit (its catalogue
page). Dropped. The page notes do not carry the asked field, so they did not show the catalogue's
value; in one of the three turns the page was not among the results; and the searches grew by 24%.

The cause was elsewhere. The text cell showed `status sourced`, which Luna had asked for, and
sibling items whose `values_by_source` gave the catalogue's value. Lean had left out the default
status even when the model asked for it. The library now answers every field a query names:
`status` as it is, and `values_by_source none` when the sources agree on the attributes asked.
Only a note read directly, where nothing was asked, leaves out the default status. Replayed, the
searches grew by 19% (41,121 → 49,068 characters), still 60% under text (122,153).

| Luna, 4 chains | Basic Memory, tool commands | Mosaix text | Mosaix lean (first) | Mosaix lean |
|---|---|---|---|---|
| turn_ok | 0.86 | 0.97 | 0.94 | 0.95 |
| values (A) | 1.0 | 1.0 | 0.99 | 0.98 |
| sources (S) | 0.38 | 0.69 | 0.50 | 0.62 |
| provenance (P) | 1.0 | 1.0 | 1.0 | 1.0 |
| comparisons / filters, codes mapped | 7/7, 4/16 | 7/7, 16/16 | 7/7, 16/16 | 7/7, 16/16 |
| input tokens | 2.16M | 3.73M | 2.42M | 2.50M |
| cost | 0.23 USD | 0.38 USD | 0.25 USD | 0.26 USD |

- **Sources:** 10 of 16 right, against 11 of 16 in text; the partial ones are the same turns
  (t03, t23 of most chains) but one.
- **Values:** the two turns lost (sd01-t14, sd01-t34) ask about "the second item we discussed";
  Luna searched the first one. Its search read that item rightly: the error is in following the
  conversation, not in the read.
- **Result:** Mosaix answers 0.95 of turns at 0.26 USD; Basic Memory, with the same commands,
  0.86 at 0.23 USD. Mosaix costs 1.16 times Basic Memory, against 2.7 times in JSON.
