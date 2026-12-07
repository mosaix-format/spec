# Mosaix vs RAG — benchmark protocol (v0.1, draft, 2026-12-07)

**Claim under test.** Agents that read and write through a Mosaix vault cause less damage, hide
fewer contradictions, leave more traceable answers and cost less per question than the same
agents on a standard RAG store built from the same documents. Mosaix is not a RAG: it is the
layer *before* retrieval, where sources are reconciled and contradictions are recorded instead
of being averaged away by the retriever or overwritten by a writer.

**What would falsify it.** RAG arms surfacing the contradictions as often as the Mosaix arm, or
the Mosaix arm costing more per answered question once its import is counted.

## Data

- Real case, anonymised: an industrial product range known from two sources,
  an ERP API (3,046 records) and a 2022 PDF catalogue (converted to Markdown, 226 sections after
  removing 10 company pages). Source: the frozen merged vault of 2026-10-03 in the private repo.
- `build_corpus.py` writes, from that vault, the raw documents for the RAG arms (the ERP records as
  JSON, the catalogue as one Markdown file), the Mosaix vault, and the gold set. Brand names,
  system names, article and ERP codes are replaced by keyed pseudonyms (HMAC, secret salt);
  physical values and public standards are kept. The build fails if a brand, an original code,
  an e-mail or a URL survives. The salt and the mapping never leave the private folder.
- Gold set: every value the two sources disagree on, after the reconciliation precision rule
  (a catalogue that prints 6 does not contradict 6.5): **193 contradictions on 101 items**. The
  product reference of 2026-09-30 counts 221 on 116 items: it comes from the full attribute
  export (`attributi.json`, on the owner's PC, not in the repo), which also reconciles items by
  family + size. Using that export is a later step; the frozen vault is what the repo holds.
- Controls: 1,193 values both sources print the same way.

The PDF -> Markdown conversion is shared by all arms and is not measured.

## Arms (same model, same instructions, same questions)

| arm | store | how the model reads |
|---|---|---|
| `rag` | chunks of the raw documents (ERP record = 1 chunk; catalogue split at 1,500 chars, 200 overlap) + embeddings | top-8 chunks with the question, one call |
| `rag-agent` | same store | the model calls `search_documents` as often as it wants (max 8 turns) |
| `mosaix` | the Mosaix vault | the model calls the MCP server tools `search`, `query`, `read_note`, `neighbours` (read-only, max 8 turns) |

The system prompt tells every arm that the two sources can disagree and that disagreements must
be reported with their source. The RAG arms are told the same thing as the Mosaix arm.

## Tasks and metrics

1. **Questions** (`make_questions.py`, frozen once, seed 20261207): 60 items whose sources
   disagree (C) and 40 items whose sources agree (A), only items with a unique name.
   "What is the <attribute> of the item <name>?" The reply ends with a JSON block (values,
   source, ref, conflict) scored deterministically by `score.py`, no judge model:
   C surfaced / hidden contradiction / wrong; A correct / false alarm / wrong; traceable
   (every value with its right source and a ref).
2. **Exposure** (`--driver heuristic`, no model): did the context the model would read hold both
   conflicting values at all? It bounds what any model can do with that arm. The RAG check is
   generous (the catalogue value counts if it appears anywhere in a retrieved chunk).
3. **Concurrent writes** (`write_task.py`): 40 items, 120 updates (two sources disagreeing on one
   attribute of each item, plus a third update on another attribute), 4 agents, seeded
   interleaving. Stores: `docstore` (RAG upsert by id), `mosaix-naive` (Mosaix vault, writer
   without `if_version`), `mosaix` (`if_version`, CONFLICT -> reread, merge, retry;
   `values_by_source`, `to-confirm`, R7 history). Metrics: lost updates, original values lost,
   hidden contradictions, untraced values, reads/writes/retries.
4. **Cost**: tokens and dollars per question and per update, and the import. RAG import =
   embedding the corpus. Mosaix import = the product's measured import of the same catalogue
   ($0.40 for 238 notes, 2026-09-30, model split + metadata); the ERP import and the
   reconciliation are deterministic ($0). Prices are written in each run's manifest.

## Rules

1. Code, corpus and question set are frozen before the first counted run; the commit and the
   hashes go in each run's manifest (`run_qa.py` refuses uncommitted code outside `--dry-run`).
2. A run name is used once. No reruns "to see if it improves".
3. N >= 3 counted runs per arm with the model at temperature 0; report mean and min-max.
4. Runs that call paid APIs need the owner's go-ahead on the budget (`--i-have-approval`).
5. Anything changed after looking at counted results is declared as such, with its reason.

## Dry-run results (no model, tf-idf embeddings, 2026-12-07)

Exposure, 100 questions:

| arm | both conflicting values in the context | control value in the context | input tokens / question |
|---|---|---|---|
| rag | 1.7% | 92.5% | ~1,480 |
| rag-agent (item name + family queries) | 6.7% | 92.5% | ~2,200 |
| mosaix | 100% | 100% | ~730 |

Concurrent writes, 120 updates per seed (min-max over seeds):

| store | lost updates | original values lost | hidden contradictions | retries |
|---|---|---|---|---|
| docstore | 40-49 | 71-80 | 40 | 0 |
| mosaix-naive | 3-18 | 0 | 0-1 | 0 |
| mosaix | 0 | 0 | 0 | 3-18 |

Read these as the floor set by the stores, not as model results: tf-idf is weaker than a real
embedding model, and the write agents are deterministic. In the docstore, 40 of the lost updates
are by construction (one value per attribute, the second source overwrites the first); the rest,
and all of `mosaix-naive`'s, are concurrent overwrites. The two effects are separate on purpose:
the multi-source schema (`values_by_source`) and the concurrency check (`if_version`) each count.

## Phase 2 (needs budget approval)

- `rag`, `rag-agent`, `mosaix` with a real model and real embeddings, N = 3.
- The write task with LLM agents on the same events.
- The 221-contradiction reference from `attributi.json`, once copied from the owner's PC.
