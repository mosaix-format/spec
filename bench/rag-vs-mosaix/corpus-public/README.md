# Public synthetic corpus (issue #39)

The corpus of the counted runs in [RESULTS.md](../RESULTS.md) comes from a real company and stays
private. This folder builds a **fully synthetic corpus with the same shape**, so anyone with this
repository and an API key can rerun every arm of the benchmark. Every name, code and value in it is
invented by a seeded generator; only public standards (ISO, EN, SAE, API) appear under their real
names. It is not derived from the private data.

## What is in it

The same layout `build_corpus.py` produces from the private vault:

| | synthetic (this folder) | private (counted runs) |
|---|---|---|
| ERP API records (items, families, chapters, norms, applications, catalog) | 2,597 | 3,046 |
| catalogue sections after dropping the company pages | 215 | 226 |
| Mosaix vault notes | 2,821 | 3,281 |
| contradictions in the gold set | **197 on 104 items** | 193 on 101 items |
| control values both sources print the same way | 7,021 | 1,193 |
| question set | 60 C + 40 A, same seed | 60 C + 40 A |

Shape kept from the real case:
- Two sources: ERP API records (one JSON per record, dot decimals) and a 2022 catalogue converted
  to Markdown (comma decimals). Hose sections print a table by family and dash size, **never the
  item name**; fitting sections print a table by code. Matching an item to its catalogue row is the
  step Mosaix does at import time and the RAG arms have to do by similarity.
- Disagreements are where they were in the real case: the catalogue prints another weight
  (kg/m, and lb/ft when the difference survives rounding) or another bend radius. Some rows print
  the same weight at a lower precision: recorded in `values_by_source` by the import, but not a
  contradiction under the precision rule, so not in the gold set.
- About 1 item in 60 shares its name with another record (another channel): the questions skip
  those, as in the private set.
- The vault passes the reference checker (`audit_reference.py`: CONFORMANT, 0 warnings).

The gold set is checked against an independent reference: the generator writes what it injected
(`source/_truth/injected.jsonl`) before and apart from the reconciliation, and the build fails if
the gold set and the injected list differ by a single (family, size, attribute).

## Build it

From `bench/rag-vs-mosaix/` (Python 3.10+, numpy; no salt, no private file, no network):

```bash
python corpus-public/build_public.py --out _synth
```

This runs `generate.py` (the source vault), `build_corpus.py` with `config.json` (identity
config: nothing to pseudonymise), `make_questions.py`, then checks the gold set against the
injected list and every hash against [EXPECTED.json](EXPECTED.json). `OK: ... identical to the
published one` means you have, byte for byte, the corpus the published numbers refer to.

## Rerun the benchmark on it

```bash
C=_synth/corpus

# dry runs: no model, no cost
python run_qa.py --corpus $C --arm rag --name syn-dry-rag --dry-run
python run_qa.py --corpus $C --arm rag-agent --name syn-dry-rag-agent --dry-run
python run_qa.py --corpus $C --arm mosaix --name syn-dry-mosaix --dry-run
python run_qa.py --corpus $C --arm mosaix-direct --name syn-dry-mosaix-direct --dry-run
python write_task.py --corpus $C --out runs/syn-write-dry.json

# counted runs (paid): any OpenAI-compatible endpoint
export LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_API_KEY=...
for arm in rag rag-agent mosaix mosaix-direct files-agent; do
  for n in 1 2 3; do
    python run_qa.py --corpus $C --arm $arm --driver llm --model <model> \
      --embedding openai:text-embedding-3-large --price-in <$/Mtok> --price-out <$/Mtok> --price-emb 0.13 \
      --name syn-r$n-$arm --i-have-approval
  done
done
python score.py --corpus $C runs/syn-r*
```

`--i-have-approval` is the protocol's guard against unplanned spending: pass it once you have
agreed your own budget. On the private corpus the whole benchmark (24 runs) cost 3.67 USD.

## Dry-run results on this corpus (tf-idf, no model, 2026-12-12)

| arm | both conflicting values in the context | control value in the context | input tokens / question |
|---|---|---|---|
| rag | 13.3% | 100% | ~1,790 |
| rag-agent (item name + family queries) | 13.3% | 100% | ~2,250 |
| mosaix | 100% | 100% | ~680 |
| mosaix-direct | 100% | 100% | ~610 |

Concurrent writes, 120 updates per seed, 5 seeds (min-max): docstore loses 42-46 updates and
hides 40 contradictions; `mosaix-naive` loses 7-16; `mosaix` loses 0, with 6-17 retries.

The RAG exposure is higher here than on the private corpus (13.3% against 1.7%): the synthetic
catalogue is smaller and more regular, which helps a lexical retriever. Read results on this
corpus as a reproduction of the method, not as a replacement for the private figures; report them
as a separate row, with the corpus hash.

## Files

- `generate.py`: the seeded generator (seed 20261208). `--scale` makes a smaller corpus for tests;
  only scale 1.0 is the published one.
- `config.json`: the identity config `build_corpus.py` reads instead of the private one.
- `build_public.py`: the whole build plus the checks.
- `EXPECTED.json`: counts and hashes of the published corpus. Rewrite it (`--write-expected`)
  only when the generator changes on purpose, and declare the change in PROTOCOL.md.
