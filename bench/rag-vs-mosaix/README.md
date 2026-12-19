# Mosaix vs RAG benchmark

Does a Mosaix vault, as the layer before retrieval, give agents fewer hidden contradictions,
less write damage, more traceable answers and a lower cost per question than a standard RAG
store built from the same documents? Protocol: [PROTOCOL.md](PROTOCOL.md). How each arm is built: [ARMS.md](ARMS.md). Results of the counted runs: [RESULTS.md](RESULTS.md).

## Rerun it: the public synthetic corpus

The corpus of the counted runs is private. The public one is synthetic (`synthetic_corpus.py`):
the same shape (ERP API records and a 2022 catalogue in Markdown for the same items, the
catalogue printed by family and size, a Mosaix vault with `values_by_source` and `to-confirm`),
invented brand, family and item names, real public standards and physical values, and a known set
of disagreements, so the gold answers are known by construction. It goes through the same
`build_corpus.build` as the private corpus, and the generator fails if the gold the build extracts
differs from what it planted. Nothing is downloaded: the same seed gives the same files and hashes.

```bash
cd bench/rag-vs-mosaix

# 1. corpus and question set (no secrets, about 1 minute)
python synthetic_corpus.py --out corpus-synth     # seed 20261210: vault sha256 582e3780bbb2...
python make_questions.py --corpus corpus-synth    # once: 60 C + 40 A, sha256 760b2f2241db...
python ../../audit_reference.py corpus-synth/vault --json   # the vault passes the checker (exit 0)

# 2. dry runs: no model, no cost (exposure and context tokens; files-agent has no dry-run driver)
python run_qa.py --corpus corpus-synth --arm rag --name synth-dry-rag --dry-run
python run_qa.py --corpus corpus-synth --arm rag-agent --name synth-dry-rag-agent --dry-run
python run_qa.py --corpus corpus-synth --arm mosaix --name synth-dry-mosaix --dry-run
python run_qa.py --corpus corpus-synth --arm mosaix-direct --name synth-dry-mosaix-direct --dry-run
python run_qa.py --corpus corpus-synth --arm mosaix-preretrieval --name synth-dry-mosaix-preretrieval --dry-run
python run_qa.py --corpus corpus-synth --arm mosaix-pipeline --name synth-dry-mosaix-pipeline --dry-run
# the same questions, asked without the item's name (vague) or as a chat's last turn (followup)
python make_variants.py --corpus corpus-synth
python run_qa.py --corpus corpus-synth --arm mosaix-pipeline --questions followup --name synth-dry-followup-mosaix-pipeline --dry-run
python write_task.py --corpus corpus-synth --out runs/synth-write-dry.json

# 3. counted runs (paid: your API key, your budget). Temperature 0, N >= 5 per arm
#    (names ...-1 ... -5), GPT-6 Luna on all seven arms: a low-cost model, which is what Mosaix
#    is meant to work well on (#41)
export LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_API_KEY=...
for arm in rag rag-agent mosaix mosaix-direct mosaix-preretrieval mosaix-pipeline files-agent; do
  python run_qa.py --corpus corpus-synth --arm $arm --driver llm --model openai/gpt-6-luna \
    --embedding openai:text-embedding-3-large --price-in <$/Mtok> --price-out <$/Mtok> \
    --price-emb <$/Mtok> --name synth-luna-$arm-1 --i-have-approval
done
python score.py --corpus corpus-synth runs/synth-luna-*
```

A run name is used once (`run_qa.py` refuses an existing one), and counted runs need committed
code. The dry-run figures of this corpus are in [PROTOCOL.md](PROTOCOL.md#dry-runs-on-the-synthetic-corpus).
Other sizes: `--families`, `--conflict-rows`, `--rerated-pressure`, `--rerated-temp`,
`--precision-rows`, `--erp-only-share`, `--seed` (`python synthetic_corpus.py -h`).

## Building the vault from the raw sources (free)

`measure_reconcile.py` runs `mosaix reconcile` on the synthetic corpus's raw sources and compares
the result with the planted gold, then plants join errors and counts what is reported and what is
joined wrong. No model. Results and limits: [RECONCILE.md](RECONCILE.md).

```bash
python measure_reconcile.py --corpus corpus-synth --seeds 5 --out runs/reconcile-measure
```

## RAG that reads the vault (free)

The vault is the knowledge layer; a vector index reads from it. `mosaix export --chunks` writes
one text chunk per note, and the arm `rag-vault` is plain RAG over those chunks:

```bash
python run_qa.py --corpus corpus-synth --arm rag-vault --name vault-dry --dry-run
python run_qa.py --corpus corpus-synth --arm rag-vault --vault reconcile --name vault-reconciled-dry --dry-run
```

The second line builds the vault from the raw sources with `mosaix reconcile` first. Dry run of
2026-12-19: both conflicting values in the context for 100% of conflict questions (direct and
vague), as `rag-joined`. Details in [ARMS.md](ARMS.md).

## The private corpus (owner only)

```bash
# 1. corpus (private input, anonymised output; the salt stays private)
MOSAIX_BENCH_SALT=... python build_corpus.py --vault <vault_fisso run> --out corpus
python make_questions.py --corpus corpus          # once: freezes the question set

# 2. dry runs: no model, no cost (exposure and context tokens)
python run_qa.py --corpus corpus --arm rag --name dry-rag --dry-run
python run_qa.py --corpus corpus --arm rag-agent --name dry-rag-agent --dry-run
python run_qa.py --corpus corpus --arm mosaix --name dry-mosaix --dry-run
python write_task.py --corpus corpus --out runs/write-dry.json

# 3. counted runs (paid: agree the budget first)
export LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_API_KEY=...
python run_qa.py --corpus corpus --arm mosaix --driver llm --model <model> \
  --embedding openai:text-embedding-3-large --price-in <$/Mtok> --price-out <$/Mtok> \
  --name r1-mosaix --i-have-approval
python score.py --corpus corpus runs/r1-*

# the synthetic corpus checked against the private names list (exit 2 if one appears)
python synthetic_corpus.py --out runs/synth-leak-check --leak-terms-from <private config.json>
```

Requirements: Python 3.10+, numpy. The Mosaix arm uses `mosaix_mcp` from this repository
(safe writes from PR #23: `if_version`, CONFLICT, validation before writing).

Files: `synthetic_corpus.py` (the public corpus), `anonymize.py` (pseudonyms, leak check),
`build_corpus.py`, `make_questions.py`, `rag.py` (chunking, tf-idf or API embeddings),
`agents.py` (the arms, LLM and heuristic drivers), `llm.py` (OpenAI-compatible client, usage),
`score.py` (deterministic scoring), `run_qa.py` (one counted run), `write_task.py` (concurrent
writes). Tests (no private data, no model): `python -m pytest bench/rag-vs-mosaix/tests`.
