# Retrieval inside a Mosaix vault

How often does search put a note that answers the question among the first three results, on a
real Mosaix vault of 3,291 notes, and how much of that comes from the vault's metadata and
links? Protocol: [PROTOCOL.md](PROTOCOL.md). Results: [RESULTS.md](RESULTS.md).

| hit@3, relevance labels | product (40) | overview (16) |
|---|---|---|
| BM25 alone | ≥ 72% | ≥ 38% |
| embeddings alone | 85% | 56% |
| full ranking of the private product server (embeddings + structure + code rule) | **95%** | **62%** |

One domain, labels graded by an LLM with no second annotator, retrieval inside the vault
(not a vault against RAG): see the limits in the protocol. The full ranking is the private product's
server, not the open reference server of this repository, whose search is lexical and was not run here.

The vault, the labels and the rankings are private (real company data). This folder holds what
can be published: the protocol, the scripts, the aggregates (`data/results.json`) and the 56
questions after anonymisation (`data/questions.json`).

```bash
# private side: needs the bench folder of the private repository and the vault MCP server at 3bdd5de
VAULT_MCP_REPO=<vault-mcp checkout> VAULT_MCP_COMMIT=3bdd5de \
  python run_private.py --bench <bench/test_set> --vault <vault_fisso/2026-10-03_r140_r143> --out <private run>
python score_retrieval.py <private run>                         # -> <private run>/results.json

# anonymised questions and leak check (same salt and private config as bench/rag-vs-mosaix)
export MOSAIX_BENCH_PRIVATE=<private config.json>
MOSAIX_BENCH_SALT=... python anonymize_questions.py anonymize --run <private run> --vault <vault>
python anonymize_questions.py check --run <private run> .       # must print "leaks: 0"
```

No step calls a paid API: vectors come from the private embedding cache, and `run_private.py`
stops if one is missing.

Files: `run_private.py` (the four rankings), `score_retrieval.py` (hit@3, nDCG@5, unjudged notes;
pure functions), `anonymize_questions.py` (pseudonyms with `../rag-vs-mosaix/anonymize.py`, leak
check), `tests/test_retrieval.py` (no private data).
