# Retrieval inside a Mosaix vault — results

Fixed vault of 2026-10-03 (3,291 notes, 3,288 search cards), 56 frozen questions (40 product,
16 overview), embeddings `openai/text-embedding-3-large` from the bench cache, ranking code of the
vault MCP server at commit `3bdd5de`. Recomputed on 2026-12-10 with `run_private.py` and
`score_retrieval.py` at no cost; the `product ranker` row matches the reference report of 2026-10-03 exactly
(hit@3 and nDCG@5 per set; two questions swap two notes inside their top 3, which changes no
metric). Protocol and limits: [PROTOCOL.md](PROTOCOL.md). Machine-readable:
[data/results.json](data/results.json).

The `product ranker` is the ranking of the private vault MCP server of the product built on Mosaix (`mosaix` in the scripts and in `data/results.json`), not of the open reference server in this repository (`mosaix_mcp`): that one has no embeddings, its search is lexical, and it was not run on these questions.

## hit@3 (relevance labels)

A note graded "answers" among the first three. In brackets: 95% Wilson interval.

| method | product (40) | overview (16) | unjudged notes in top 3 |
|---|---|---|---|
| `bm25` | ≥ 29 (72%) | ≥ 6 (38%) | 33 / 25 |
| `embeddings` | 34 (85%) [71–93] | 9 (56%) [33–77] | 4 / 1 |
| `embeddings+structure` | 37 (92%) [80–97] | 10 (62%) [39–82] | 0 / 0 |
| **`product ranker`** | **38 (95%) [83–99]** | **10 (62%) [39–82]** | 0 / 0 |

`bm25` brings many notes that were never in the labelling pool into its top 3 (unlabelled = not
relevant), so its label hit@3 is a lower bound. Use the target column below to compare it.

## hit@3 (hand targets) and nDCG@5

Hand targets were written with the questions, before any run: no pooling, the same yardstick for
every method. They undercount (a right note with a name the targets did not foresee is a miss).

| method | product hit@3, targets | overview hit@3, targets | product nDCG@5 | overview nDCG@5 |
|---|---|---|---|---|
| `bm25` | 27 (68%) [52–80] | 4 (25%) [10–49] | ≥ 0.56 | ≥ 0.29 |
| `embeddings` | 29 (72%) [57–84] | 8 (50%) [28–72] | 0.75 | 0.68 |
| `embeddings+structure` | 33 (82%) [68–91] | 10 (62%) [39–82] | 0.80 | 0.69 |
| **`product ranker`** | **33 (82%) [68–91]** | **10 (62%) [39–82]** | **0.81** | **0.70** |

## Reading

- On product questions the full ranking puts an answering note in the top 3 for 38 of 40
  questions; on overview questions for 10 of 16.
- Most of the gain over plain embeddings comes from the vault's structure (links between a note,
  its parent, its children and its dossier): +3 product and +1 overview questions on labels,
  +4 and +2 on targets. The code rule and variant grouping add one product question.
- Keywords alone (BM25) trail on both sets, most on overview questions (25% on targets), where
  the answer is a chapter whose own words rarely match the question.
- Overview questions are the weak spot: the product ranker misses 6 of 16, and 5 of those are missed by
  every embedding method. The misses: the list of camlock fittings, options for external hose
  protection, flat-face couplings, hose floats, drilling hoses, break-away couplings. Item rows or
  a neighbouring family fill the first places instead of the chapter.
- With 40 and 16 questions the intervals overlap: `embeddings+structure` and the product ranker cannot be
  told apart, and the overview numbers move by 6 points per question.

## The figures quoted in issue #42

The issue quotes "95% product and 62% overview, against 48% for BM25 alone and 60% for
embeddings alone". The first two are the `product ranker` row above. The other two come from an earlier
run (2026-10-01) that is **not comparable**:

| | 95% / 62% | 48% (BM25), 60% (embeddings) |
|---|---|---|
| vault | fixed vault of 2026-10-03 | an earlier generation of the same merged vault (3,291 notes, before the summaries were regenerated and catalogue titles translated) |
| questions | 40 product + 16 overview | 40 product only |
| scoring | relevance labels | hand targets |
| embeddings | `text-embedding-3-large`, one vector per card | `mistral-embed` on 4,627 text chunks |

On the same vault and the same yardstick (product questions, hand targets) the comparison is
the one above: BM25 68%, embeddings 72%, full ranking 82%. On that earlier vault, scored on
targets, one `mistral-embed` vector per card already gave 70%, against 60% for text chunks with the same model (2026-10-01).

## Run

| | |
|---|---|
| date of the measurement | 2026-10-03 (reference report), recomputed 2026-12-10 |
| questions frozen | 2026-10-01 |
| labels | 721 graded notes (136 answer, 348 related, 237 not), 2026-10-01 → 2026-10-03 |
| questions with a code (code rule active) | 4 of 56 |
| structure weight / code keyword weight | 0.3 / 0.15 |
| cost of the recomputation | 0 USD (all vectors from the cache) |

## Reproduce

Needs the private inputs (vault, labels, targets, embedding cache) and the vault MCP server at
`3bdd5de`; see [README.md](README.md).
