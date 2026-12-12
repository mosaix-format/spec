# Mosaix vs RAG benchmark

Does a Mosaix vault, as the layer before retrieval, give agents fewer hidden contradictions,
less write damage, more traceable answers and a lower cost per question than a standard RAG
store built from the same documents? Protocol: [PROTOCOL.md](PROTOCOL.md). Results of the counted runs: [RESULTS.md](RESULTS.md).

**Rerun it yourself:** the counted runs use a private corpus, but [corpus-public/](corpus-public/README.md)
builds a fully synthetic corpus with the same shape (197 contradictions on 104 items, same question
rules) with one command and no private file: `python corpus-public/build_public.py --out _synth`.
CI rebuilds it on every change and checks it is byte-identical to the published one.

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
```

Requirements: Python 3.10+, numpy. The Mosaix arm uses `mosaix_mcp` from this repository
(safe writes from PR #23: `if_version`, CONFLICT, validation before writing).

Files: `anonymize.py` (pseudonyms, leak check), `build_corpus.py`, `make_questions.py`,
`rag.py` (chunking, tf-idf or API embeddings), `agents.py` (the three arms, LLM and heuristic
drivers), `llm.py` (OpenAI-compatible client, usage), `score.py` (deterministic scoring),
`run_qa.py` (one counted run), `write_task.py` (concurrent writes).
