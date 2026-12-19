# Mosaix vs RAG — results of the counted runs (2026-12-07)

Protocol: [PROTOCOL.md](PROTOCOL.md). Every figure below is an aggregate over the frozen set of
100 questions (60 with sources that disagree, **C**, and 40 with sources that agree, **A**). It is
the mean over N = 3 counted runs, with min–max in brackets. The corpus, the answers and the salt
stay private. Each run's `manifest.json` records the code commit and the hashes of the corpus and
the question set.

- Corpus: vault sha256 `1c728fc4fdcd…`, 3,281 notes, 193 contradictions on 101 items, no leak
  found by the build's leak check. Question set sha256 `d21cd0741c98…`.
- Models through OpenRouter, temperature 0. Prices taken from OpenRouter on the day of the runs,
  in $/Mtok input/output:
  `anthropic/claude-haiku-5.5` 0.10/0.50, `openai/gpt-6-luna` 0.10/0.50. The RAG arms use
  `openai/text-embedding-3-large` embeddings at 0.13.
- 24 counted runs, all with clean code (`dirty: false`): 2 at `e861146`, 13 at `0c928d5`,
  9 at `a162563` (commits on the owner's machine; on this branch they are the fixes in `d54ecee`
  and the commit that adds this file). Between those commits nothing changed in how an arm reads
  or how answers are scored (see *Changes declared* below).
- Spend measured on the OpenRouter account: **3.67 USD** for the whole benchmark. That covers
  smoke tests, two aborted runs and the embeddings, which were paid once and then cached. The
  "import $" column gives the embedding cost as each RAG run would pay it alone.

## Questions

| model | arm | C surfaced | C hidden | C wrong | C traceable | A correct | A false alarm | input tok / q | output tok / q | $ / question | import $ |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Haiku 5.5 | rag | 0.00 (0.00–0.00) | 0.87 (0.87–0.88) | 0.10 (0.10–0.10) | 0.00 (0.00–0.00) | 0.71 (0.68–0.72) | 0.02 (0.00–0.03) | 3,973 | 400 | 0.00060 (0.00059–0.00060) | 0.10 |
| Haiku 5.5 | rag-agent | 0.21 (0.17–0.23) | 0.47 (0.45–0.50) | 0.24 (0.23–0.25) | 0.21 (0.17–0.23) | 0.82 (0.80–0.82) | 0.03 (0.03–0.03) | 32,788 | 1,272 | 0.00392 (0.00366–0.00431) | 0.10 |
| Haiku 5.5 | mosaix | **1.00** (1.00–1.00) | **0.00** (0.00–0.00) | **0.00** (0.00–0.00) | **1.00** (1.00–1.00) | **1.00** (1.00–1.00) | 0.00 (0.00–0.00) | 13,055 | 965 | 0.00179 (0.00175–0.00181) | 0 |
| GPT-6 Luna | rag | 0.00 (0.00–0.00) | 0.72 (0.72–0.73) | 0.11 (0.10–0.12) | 0.00 (0.00–0.00) | 0.75 (0.75–0.75) | 0.00 (0.00–0.00) | 2,767 | 141 | 0.00035 (0.00035–0.00035) | 0.10 |
| GPT-6 Luna | rag-agent | 0.06 (0.03–0.07) | 0.79 (0.70–0.87) | 0.05 (0.02–0.08) | 0.06 (0.03–0.07) | 0.94 (0.93–0.95) | 0.01 (0.00–0.03) | 17,482 | 311 | 0.00190 (0.00184–0.00200) | 0.10 |
| GPT-6 Luna | files-agent | 0.53 (0.45–0.62) | 0.41 (0.35–0.45) | 0.01 (0.00–0.02) | 0.53 (0.45–0.62) | 0.99 (0.97–1.00) | 0.00 (0.00–0.00) | 10,371 | 370 | 0.00122 (0.00116–0.00129) | 0 |
| GPT-6 Luna | mosaix | **1.00** (1.00–1.00) | **0.00** (0.00–0.00) | **0.00** (0.00–0.00) | **1.00** (1.00–1.00) | 0.97 (0.90–1.00) | 0.01 (0.00–0.03) | 5,838 | 284 | 0.00073 (0.00071–0.00074) | 0 |
| GPT-6 Luna | mosaix-direct | **1.00** (1.00–1.00) | **0.00** (0.00–0.00) | **0.00** (0.00–0.00) | **1.00** (1.00–1.00) | **1.00** (1.00–1.00) | 0.00 (0.00–0.00) | **864** | 186 | **0.00018** (0.00018–0.00018) | 0 |

C rows: *surfaced* means both values were reported. *Hidden* means one value was given and the
conflict was not declared. *Wrong* means neither value was given. The fourth outcome, one value
with the conflict declared, is in `summary.json`. *Traceable* means every gold value came with its
right source and a ref. A rows: *correct* means the value was given with no conflict declared;
*false alarm* means a conflict was declared where there is none.

Haiku 5.5 was run only on the three arms of the original protocol. The two arms added later
(`files-agent`, `mosaix-direct`) were run with GPT-6 Luna only. In their manifests the
`embedding` field reads `openai:…` because the run script passed it to every arm; these two arms
do not use embeddings and have no import cost.

### Where the tokens go (mean per question, all runs)

| model | arm | model calls | text returned by tools | input tokens billed |
|---|---|---|---|---|
| Haiku 5.5 | rag | 1 (+1 embedding call) | ~3,800 tokens of chunks, in the prompt | 3,973 |
| Haiku 5.5 | rag-agent | 6.5 | 6,486 | 32,788 |
| Haiku 5.5 | mosaix | 3.7 | 1,606 | 13,055 |
| GPT-6 Luna | rag | 1 (+1 embedding call) | ~2,600 tokens of chunks, in the prompt | 2,767 |
| GPT-6 Luna | rag-agent | 5.6 | 4,275 | 17,482 |
| GPT-6 Luna | files-agent | 5.2 | 1,716 | 10,371 |
| GPT-6 Luna | mosaix | 3.5 | 1,205 | 5,838 |
| GPT-6 Luna | mosaix-direct | 1 | 420 (notes read in code) | 864 |

The Mosaix arms read the least source text of all the arms. The Mosaix agent costs more than
plain `rag` for another reason: each of its 3–4 model calls sends again the instructions, the tool
definitions (~800 tokens for 4 tools) and the whole conversation so far. `mosaix-direct` removes
that loop and is the cheapest arm.

## Exposure (heuristic driver, no model)

How often the context an arm would read holds both conflicting values. This caps what any model
can do with that arm.

| arm | both C values in context | A value in context | input tok / q |
|---|---|---|---|
| rag (tf-idf) | 0% | 95% | 1,466 |
| rag-agent (item + family queries) | 5% | 95% | 2,228 |
| mosaix (search + read the item note) | 100% | 100% | 736 |
| mosaix-direct (titles linked in the question) | 100% | 100% | 597 |

## Concurrent writes (`write_task.py`, deterministic agents, 5 seeds, 120 updates each)

| store | lost updates | original values overwritten | of which recoverable | hidden contradictions | untraced values | retries |
|---|---|---|---|---|---|---|
| docstore | 43.6 (40–49) | 76.4 (71–80) | 0 | 40 | 80 | 0 |
| mosaix-naive (no `if_version`) | 11.8 (3–18) | 164.2 (122–189) | all | 0.2 (0–1) | 0 | 0 |
| mosaix (`if_version`) | **0** | 160.6 (120–185) | **all** | **0** | **0** | 11.4 (3–18) |

In Mosaix an overwritten value stays in the note's history (R7), so it is never lost. In the
docstore it is gone.

## Public synthetic corpus (2026-12-10, not counted under the protocol)

The same harness on the synthetic corpus anyone can rebuild (`synthetic_corpus.py`, default seed;
vault sha256 `582e3780bbb2…`, 934 notes), direct question set, three low-cost models. Clean code at
`38388a2` (the branch of #56 before its squash merge). The campaign is incomplete: 1 to 5 runs per
arm (N column), so ranges, not means over N=3. Aborted runs were kept and not scored. Run folders
are not in git; these figures come from their `summary.json`.

| model | arm | N | C surfaced | C hidden | A correct | input tok / q | $ / question |
|---|---|---|---|---|---|---|---|
| GPT-6 Luna | rag | 5 | 0.27 | 0.52–0.55 | 0.93 | 3,323 | 0.00042 |
| GPT-6 Luna | rag-agent | 2 | 0.37–0.42 | 0.23–0.33 | 0.90–0.97 | 14,164 | 0.00156 |
| GPT-6 Luna | files-agent | 3 | 0.05–0.12 | 0.87–0.95 | 1.00 | 4,195 | 0.00054 |
| GPT-6 Luna | mosaix | 3 | 0.90–0.95 | 0.00 | 0.88–0.97 | 7,093 | 0.00084 |
| GPT-6 Luna | mosaix-direct | 5 | 0.98–1.00 | 0.00 | 0.97–1.00 | 1,129 | 0.00019 |
| Ministral 8B | rag | 5 | 0.20 | 0.62–0.65 | 0.88 | 3,844 | 0.00059 |
| Ministral 8B | rag-agent | 3 | 0.10–0.12 | 0.13–0.18 | 0.35–0.40 | 5,217 | 0.00082 |
| Ministral 8B | files-agent | 3 | 0.00 | 0.48–0.60 | 0.57–0.62 | 3,804 | 0.00060 |
| Ministral 8B | mosaix | 2 | 0.90–0.95 | 0.02–0.03 | 0.75–0.82 | 10,410 | 0.00161 |
| Ministral 8B | mosaix-direct | 5 | 1.00 | 0.00 | 1.00 | 1,273 | 0.00021 |
| DeepSeek V4 Flash | rag | 3 | 0.18–0.20 | 0.52–0.57 | 0.75–0.80 | 3,403 | 0.00038 |
| DeepSeek V4 Flash | rag-agent | 1 | 0.33 | 0.15 | 0.85 | 39,314 | 0.00380 |
| DeepSeek V4 Flash | files-agent | 1 | 0.07 | 0.88 | 0.88 | 10,230 | 0.00108 |
| DeepSeek V4 Flash | mosaix | 2 | 1.00 | 0.00 | 0.95 | 9,049 | 0.00093 |
| DeepSeek V4 Flash | mosaix-direct | 4 | 0.93–0.98 | 0.00 | 0.97–1.00 | 1,191 | 0.00018 |

The direction of the private runs holds on this corpus: the Mosaix arms surface 90–100% of the
contradictions, the RAG arms 10–42%. The magnitudes differ: plain RAG surfaces 20–27% here (0% on
the private corpus), and the agent with grep on the raw files 0–12% (53% there).

## Ministral 8B: the reconciled store given to RAG (2026-12-19, counted)

The question here is whether Mosaix's result on contradictions comes from the format or from the
reconciliation. Every arm reads the same reconciled data in a different way:
- `rag-joined`: plain RAG over a store where code joins each ERP item to its catalogue row (`joined.py`);
- `rag-vault`: plain RAG over `mosaix export --chunks` of a vault that `mosaix reconcile` built from the raw sources (`--vault reconcile`);
- the two Mosaix arms read the corpus vault, with lean reads (#60).

Setup:
- model `ministral-8b-2512` through the Mistral API, temperature 0;
- embeddings `openai/text-embedding-3-large`;
- synthetic corpus, vault sha256 `582e3780bbb2…`;
- 100 questions per set;
- **one run per cell (N = 1)**. The plan was N = 3; it was cut to 1 during the run, because most cells were at the ceiling.

The run folders are not in git; the figures come from their `summary.json`. Clean code: `b426bab`, and `1d6879a` for `rag-vault`.

| set | arm | C surfaced | C hidden | A correct | input tok / q | $ / question | commit |
|---|---|---|---|---|---|---|---|
| direct | rag-joined | 1.00 | 0.00 | 1.00 | 3,025 | 0.00047 | b426bab |
| direct | rag-joined-agent | 0.98 | 0.00 | 1.00 | 3,467 | 0.00055 | b426bab |
| direct | mosaix (lean) | 1.00 | 0.00 | 0.97 | 7,192 | 0.00111 | b426bab |
| direct | mosaix-pipeline (lean) | 0.97 | 0.00 | 1.00 | 2,169 | 0.00035 | b426bab |
| direct | rag-vault (`--vault reconcile`) | 0.98 | 0.00 | 1.00 | 3,171 | 0.00049 | 1d6879a |
| vague | rag-joined | 1.00 | 0.00 | 1.00 | 3,143 | 0.00049 | b426bab |
| vague | rag-joined-agent | 0.97 | 0.00 | 0.95 | 3,614 | 0.00057 | b426bab |
| vague | mosaix (lean) | 0.67 | 0.08 | 0.75 | 23,157 | 0.00353 | b426bab |
| vague | mosaix-pipeline (lean) | 0.98 | 0.00 | 1.00 | 2,544 | 0.00042 | b426bab |
| vague | rag-vault (`--vault reconcile`) | 0.98 | 0.00 | 1.00 | 3,259 | 0.00051 | 1d6879a |
| followup | rag-joined | 0.03 | 0.03 | 0.05 | 3,487 | 0.00053 | b426bab |
| followup | rag-joined-agent | 0.97 | 0.00 | 1.00 | 3,593 | 0.00057 | b426bab |
| followup | mosaix (lean) | 0.95 | 0.00 | 1.00 | 8,963 | 0.00139 | b426bab |
| followup | mosaix-pipeline (lean) | 0.98 | 0.00 | 1.00 | 2,226 | 0.00036 | b426bab |
| followup | rag-vault (`--vault reconcile`) | 0.00 | 0.02 | 0.03 | 3,423 | 0.00052 | 1d6879a |

The whole campaign cost about 1.71 $ at the conservative prices of the run. That covers the questions, plus one import of the embeddings per run.

What it shows:
- **Given the reconciled data, plain RAG surfaces the contradictions as well as Mosaix.** On direct and vague questions, `rag-joined` and `rag-vault` surface 98–100%. The result on contradictions comes from the reconciliation, not from the store format.
- **The open tools now do that reconciliation.** `rag-vault` starts from the raw sources: `mosaix reconcile`, then `mosaix export --chunks`, then plain RAG. It matches the join written by hand, within one or two questions in 100.
- **Follow-ups need the conversation, not better data.** The last turn of a follow-up does not name the item. Plain RAG searches that turn, and falls to 0–3% even with the reconciled store. The arms that keep the conversation stay at 95–98%: `rag-joined-agent`, `mosaix`, `mosaix-pipeline`.
- **The Mosaix agent is the weak arm with an 8B model on vague questions:** 0.67, with 23,157 input tokens per question. It searches and reads in circles. The pipeline, which links the question to notes in code, stays at 0.97–0.98 on every set, with the fewest tokens (2,169–2,544).

## Findings

1. **Contradictions.** Both Mosaix arms surfaced 100% of the contradictions, with both models, in
   every run, with no wrong answers and with every answer traceable. Plain RAG surfaced none and
   silently picked one value 72–87% of the time. This difference is set by the store, not by the
   model: the retrieved context almost never holds both values (exposure 0–5%).
2. **A better model does not fix RAG.** GPT-6 Luna as a RAG agent hides more contradictions than
   Haiku (0.79 vs 0.47). It gives fewer wrong answers, but it states one value with confidence.
3. **An agent with plain file tools does better than RAG, but not as well as Mosaix.**
   `files-agent` (grep / read on the raw documents) surfaced 53% (45–62%) of the contradictions,
   against 6% for the Luna RAG agent and 100% for Mosaix. It costs 1.7 times the Mosaix agent and
   needs 5.2 model calls per question against 3.5.
4. **Cost.** `mosaix-direct` is the cheapest arm, at about half the cost of plain RAG per question
   with no import cost. The Mosaix agent costs 2–3 times plain RAG and about half the RAG agent.
   Among the agentic arms, the Mosaix agent varies least from run to run.
5. **Agreeing facts.** Agentic arms on raw documents come close to Mosaix (Luna: files-agent 0.99,
   rag-agent 0.94, mosaix 0.97, mosaix-direct 1.00). Mosaix's advantage is on contradictions.
6. **Writes.** With `if_version` no update is lost. Without it, Mosaix loses 3–18 updates per seed,
   but none of the overwritten originals, which stay in the history.

## Limits

- **One corpus, one domain** (product range: ERP records vs a catalogue PDF). The questions are
  generated deterministically from the same corpus. The result needs replication on another
  domain, and on questions written by people.
- **The Mosaix vault is built before the test**, with contradictions recorded at import. The
  benchmark measures reading that vault, not the cost or quality of building it. PROTOCOL.md
  gives the product's import cost for the catalogue ($0.40 for 238 notes), but it was not
  re-measured here.
- **The gold set comes from the same reconciliation** that built the vault's `values_by_source`.
  A contradiction the import missed is in neither the vault nor the gold set. The Mosaix arms read
  a vault where the two sources are already joined per item. In the counted runs of 2026-12-07 and
  2026-12-10 no RAG arm was given that joined table, so those runs compare a reconciled store with
  retrieval over unreconciled documents, not formats alone. The Ministral runs of 2026-12-19 give it
  to RAG (`rag-joined`, `rag-vault`); one model, one run per cell.
- `mosaix-direct` links questions to notes by finding note titles inside the question. That works
  because every question names one item. Questions that do not name an entity need the search or
  the agent.
- Only two small models (Haiku 5.5 and GPT-6 Luna). Haiku was not run on the two arms added later.
- The write task uses deterministic agents: it measures the store's protocol, not an LLM writer.
- The 221-contradiction reference built from the full attribute export is not used yet (see
  PROTOCOL.md).

## Changes declared (protocol rule 5)

- Embedding cache file name: it now strips the `/` in OpenRouter model ids. Without this, saving
  the cache failed after the embeddings had been paid for. The search did not change.
- The LLM client retries network errors (DNS, reset, timeout) as it already retried HTTP 429/5xx.
  Before this, a DNS failure aborted a counted run.
- Two arms added after the first runs had been seen, at the owner's request. `mosaix-direct` asks
  what the vault costs without the agent loop. `files-agent` is the standard agentic flow without
  a knowledge layer. The existing arms did not change.
- Aborted runs were kept and renamed, never scored: `haiku-rag-agent-r1-aborted` (credit exhausted
  at question 75) and `haiku-rag-agent-r1-aborted2` (DNS error at question 18). The run was then
  done again under its own name. A third start (`luna-mosaix-direct-r2`) failed before creating
  anything, when the machine went to sleep.

## Reproduce

```bash
MOSAIX_BENCH_SALT=<private> MOSAIX_BENCH_PRIVATE=<private_config.json> \
  python build_corpus.py --vault <vault_fisso/2026-10-03_r140_r143> --out corpus
python make_questions.py --corpus corpus
export LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_API_KEY=... \
       EMB_BASE_URL=https://openrouter.ai/api/v1 EMB_API_KEY=...
# one counted run (arm: rag | rag-agent | mosaix | mosaix-direct | files-agent)
python run_qa.py --corpus corpus --arm mosaix --driver llm --model openai/gpt-6-luna \
  --price-in 0.1 --price-out 0.5 --name luna-mosaix-r1 --i-have-approval
# RAG arms also take:
#   --embedding openai:openai/text-embedding-3-large --price-emb 0.13
python run_qa.py --corpus corpus --arm mosaix --name dry-mosaix --dry-run   # exposure, no cost
python write_task.py --corpus corpus --out runs/write-dry.json
python score.py --corpus corpus runs/<run>
```
