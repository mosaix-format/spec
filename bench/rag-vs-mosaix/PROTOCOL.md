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

**The public corpus is synthetic** (decision of 2026-12-10, issue #39). The real corpus, even
anonymised, is not published. `synthetic_corpus.py` writes a corpus anyone can rebuild, with the
same layout and the same shape:
- An invented hose range: 80 families (fictional brand roots, real public standards such as
  EN 853 2SN, EN 856 4SP, SAE J517 100R7, EN ISO 6134, EN 12115), 735 items with invented
  names and ERP codes, plus families, norms, chapters and applications as ERP records (858 in
  all). Sizes, pressures, bend radii, weights and temperatures follow the standards, with a
  spread per brand.
- Two sources per item: the ERP API records, and a 2022 catalogue (74 pages: chapters, one page
  per family, technical pages, 2 company pages the build drops) printed by family and size, never
  by item name. 20 of the 80 families are only in the ERP, and some sizes are only on one side.
- The vault is built the way `build_corpus.py` builds the private one, through the same function
  (`build_corpus.build`): `values_by_source` and `status: to-confirm` where the sources disagree,
  the item joined to its catalogue page by family and size. It passes the reference checker.
- The disagreements are planted, so the gold is known by construction: 2 families re-rated (the
  catalogue has the old working, psi and burst pressure on every row), 1 family with an older
  maximum temperature, 75 rows with one to three values that differ. **180 contradictions on 114
  item notes (109 item names)**, 2,602 controls. 53 values differ only by precision (the ERP has
  one more decimal): by the precision rule they are in neither gold file. The generator re-reads
  the gold the build extracts and fails if it differs from what it planted.
- A value in disagreement is drawn again when it occurs among the numbers a retriever would put
  next to it (same hose type, same size, technical pages): the exposure check is a substring
  match, and a coincidence would count as exposure.
- Seeded (default 20261210): the same seed gives the same files and hashes on every platform.
  About a quarter of the private corpus; the per-question cost does not depend on its size.
  Commands: [README.md](README.md).

## Arms (same model, same instructions, same questions)

Every arm, its prompt, tools, limits and model settings are described in [ARMS.md](ARMS.md).

| arm | store | how the model reads |
|---|---|---|
| `rag` | chunks of the raw documents (ERP record = 1 chunk; catalogue split at 1,500 chars, 200 overlap) + embeddings | top-8 chunks with the question, one call |
| `rag-agent` | same store | the model calls `search_documents` as often as it wants (max 8 turns) |
| `mosaix` | the Mosaix vault | the model calls the MCP server tools `search`, `query`, `read_note`, `neighbours` (read-only, max 8 turns) |
| `mosaix-direct` (added after the first runs, see RESULTS.md) | the Mosaix vault | note titles found in the question are read in code; one call, no agent loop |
| `mosaix-preretrieval` (added 2026-12-11) | the Mosaix vault | the 5 notes most similar to the question are put in the prompt before the first call, as Mnemora's chat does; the read tools of `mosaix` as a fallback (max 8 turns) |
| `mosaix-pipeline` (added 2026-12-11) | the Mosaix vault | one agent per operation: a query agent with only `search_notes` writes the search and the standalone question, the code reads the notes found, an answer agent with no tools and no history answers |
| `files-agent` (added after the first runs, see RESULTS.md) | the raw documents, no index | the model calls generic `list_files`, `grep`, `read_file` (max 8 turns): the standard agentic flow without a knowledge layer |

The system prompt tells every arm that the two sources can disagree and that disagreements must
be reported with their source. The RAG arms are told the same thing as the Mosaix arm.

## How the RAG arms are built

The RAG arms are meant to be the standard pipeline a team would build from the same documents in
a day, with the defaults of the common frameworks: no tuning against the gold set, nothing that
needs knowing the answer in advance. Code: `rag.py` (store), `agents.py` (prompts and loop).

**Documents.** Exactly what the two sources give, after the shared PDF -> Markdown conversion:
- ERP API: one JSON file per record (3,046: items, families, norms, chapters, applications), with
  the record's fields, its attributes table, its ERP codes and the names it links to. No Mosaix
  metadata (no summary, keywords, `values_by_source`, status): only what the API returns.
- Catalogue: one Markdown document (226 sections in page order, tables as Markdown tables), with
  the wikilinks the Mosaix import added removed.

**Chunking.**
- ERP records: one chunk per record (the JSON text, as a JSON loader gives it): 3,046 chunks,
  535 characters on average (max 5,837). A record is small and self-contained; splitting it
  would separate an attribute from the item it belongs to.
- Catalogue: recursive character splitter (the LangChain default strategy): 1,500 characters
  with 200 of overlap, cutting on blank lines first, then on lines, then on spaces: 204 chunks,
  1,289 characters on average (~320 tokens). Tables stay whole when they fit in a chunk; a long
  table is cut between rows.
- Every chunk keeps its id (`erp_api/item/00042.json`, `catalogue-2022.md#0117`) and its source
  (`ERP API` or `catalogue 2022`), shown to the model with the text so it can cite them.

**Embeddings and retrieval.**
- Counted runs: `openai/text-embedding-3-large` through OpenRouter (3,072 dimensions), vectors
  normalised, cosine similarity, exact search over all 3,250 chunks (no approximate index: at
  this size it changes nothing). The corpus is embedded once per corpus hash and cached; the
  cost of that pass is the RAG import cost.
- Dry runs: sparse tf-idf with the same interface (free, lexical baseline).
- Top-k = 8. No reranker, no hybrid BM25 + dense fusion, no metadata filters, no query
  expansion beyond what the agent itself writes. These are the usual next improvements; they
  are left out so the baseline is the common one, and any of them can be added as a new arm.

**Generation.**
- Same model, temperature 0, max 1,200 output tokens, same system prompt as the Mosaix arm
  (two sources, they can disagree, report every value with its source, end with the JSON block).
- `rag`: the question is embedded, the top-8 chunks go in one user message ("Context: ...
  Question: ..."), one call.
- `rag-agent`: the model gets one tool, `search_documents(query, k=8)`, and calls it as often as
  it wants, up to 8 turns; each result (chunks with id and source) goes back as a tool message,
  cut at 20,000 characters. After 8 turns it is asked to answer with what it has.
- Mosaix arm for comparison: the same loop and limits, with the MCP server's read-only tools
  instead of `search_documents`; the vault it reads was built from the same two sources by the
  Mosaix import (reconciliation by ERP code or family + size, `values_by_source`, `to-confirm`).

**What the RAG arms do not have, on purpose.** No step that matches an ERP item to its catalogue
row: the catalogue prints families and sizes, not item names, so a chunk-level retriever has
to find the right row by similarity. That step is what Mosaix does at import time; measuring
what happens without it is the point of the comparison.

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

**Three ways of asking** (`make_variants.py`, 2026-12-11), the same ids, items, attributes and
gold, so the same scoring:

- `direct` (`gold/questions.jsonl`): the question names the item. Every question is a
  conversation of its own: the system prompt and the question.
- `vague` (`gold/questions-vague.jsonl`): the item is described by family, size and packaging,
  not named; kept only when those identify one item.
- `followup` (`gold/questions-followup.jsonl`): the last turn of a conversation. The person
  asked what the item is, the assistant described it (no attribute value), and the scored
  question is "And what is its <attribute>?". Every arm sends the two earlier turns to its
  model; every search done in code searches the last question, as a chat does.

`run_qa.py --questions` picks the set; the manifest records it. Not measured yet: long chats,
where every turn sends the earlier turns again, notes and tool results included.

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

## Dry runs on the synthetic corpus

No model, tf-idf embeddings, 2026-12-10. Default corpus (seed 20261210, vault sha256
`582e3780bbb2…`), question set sha256 `760b2f2241db…` (60 C, 40 A). Not counted runs.

| arm | both conflicting values in the context | control value in the context | input tokens / question |
|---|---|---|---|
| rag | 0% | 100% | ~1,950 |
| rag-agent (item name + family queries) | 0% | 100% | ~3,930 |
| mosaix | 100% | 100% | ~690 |
| mosaix-direct | 100% | 100% | ~760 |

The three question sets, 2026-12-11 (same corpus; vague set sha256 `58aef1dd8300…`, 100
questions; follow-up set `219ef426a60f…`, 100 questions). Both conflicting values in the context,
then input tokens per question:

| arm | direct | vague | follow-up |
|---|---|---|---|
| rag | 0%, ~1,950 | 5%, ~1,990 | 10%, ~3,030 |
| rag-agent (searches the item name: an upper bound) | 0%, ~3,930 | 5%, ~5,170 | 15%, ~4,810 |
| mosaix (searches the item name: an upper bound) | 100%, ~690 | 100%, ~700 | 100%, ~730 |
| mosaix-direct | 100%, ~760 | 0%, ~690 | 0%, ~210 |
| mosaix-preretrieval | 100%, ~2,460 | 100%, ~2,430 | 3%, ~2,190 |
| mosaix-pipeline (stand-in query: the person's turns, joined) | 100%, ~2,460 | 100%, ~2,430 | 100%, ~2,520 |

Without a model, `rag-agent`, `mosaix` and `mosaix-pipeline` stand for their agents with a
fixed rule, so their figures are what a good agent can reach, not what a model does. The
others are exact: title matching finds nothing when the question does not name the item, and a
search on the last turn finds nothing when the item was named in an earlier one.

Concurrent writes, 120 updates per seed, seeds 1-5 (min-max):

| store | lost updates | original values lost | hidden contradictions | retries |
|---|---|---|---|---|
| docstore | 44-46 | 74-76 | 40 | 0 |
| mosaix-naive | 9-14 | 0 | 0 | 0 |
| mosaix | 0 | 0 | 0 | 9-16 |

The same picture as the private corpus. The RAG arms read the item's ERP record every time but
almost never the catalogue row: the rag-agent heuristic finds the family's catalogue page in 2 of
the 60 C questions, and in both the retrieved chunk is not the one with the row (private corpus:
1.7% and 6.7%). The ERP records are longer than the private ones (820 characters on average, 535
in the private corpus), hence more input tokens for the RAG arms. `files-agent` has no dry-run
driver.

## Changes during the counted runs (declared, rule 5)

- 2026-12-07: the embedding cache failed to save when the model id contains "/" (OpenRouter ids):
  file name sanitised. Two embedding passes were paid and lost before the fix; no effect on scores.
- 2026-12-07: the model client retried HTTP errors but not network errors (a DNS failure stopped
  a run at question 18): network errors are now retried. The two interrupted runs are kept as
  `*-aborted` and are not counted; their runs were redone from the start.
- GPT-5 nano dropped after the smoke test: a reasoning model that spends the 1,200 output tokens
  before answering, so it measured the harness limit, not the model. Replaced by GPT-6 Luna.

## Phase 2

- Done 2026-12-07: `rag`, `rag-agent`, `mosaix` with Haiku 5.5 and GPT-6 Luna, and
  `mosaix-direct`, `files-agent` with GPT-6 Luna, with `text-embedding-3-large` embeddings, N = 3.
  Results: [RESULTS.md](RESULTS.md).

Still open:
- Counted runs on the synthetic corpus, to check that a person with the repository and an API
  key reproduces the tables of RESULTS.md within their ranges (issue #39).
- The write task with LLM agents on the same events.
- The 221-contradiction reference from `attributi.json`, once copied from the owner's PC.
