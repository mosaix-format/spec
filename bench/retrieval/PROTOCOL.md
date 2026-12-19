# Retrieval inside a Mosaix vault — test protocol (v1.0, 2026-12-10)

**Question.** When the knowledge of a product range is a Mosaix vault of a few thousand notes,
how often does search put a note that answers the question among the first three results, and
how much of that comes from the metadata the format defines (summary, keywords, entities, links,
dossiers) rather than from the words of the note?

**What it is not.** It is not a comparison between a Mosaix vault and a RAG store built from the
raw documents (that is [bench/rag-vs-mosaix](../rag-vs-mosaix/PROTOCOL.md)). Every method here
searches the same vault.

The protocol is written after the measurements (October 2026) from the scripts and notes of the
private bench, and the numbers were recomputed from the frozen inputs on 2026-12-10 with the
scripts in this folder. Nothing below was tuned after that recomputation.

## Data (private)

- **Vault:** the fixed vault of 2026-10-03, 3,291 notes in Mosaix format, built by importing an
  industrial company's product range from two sources: ERP API records (items, families, norms,
  chapters, applications) and a 2022 PDF catalogue converted to Markdown and split into notes.
  Summaries of families, norms and applications were written in Italian by a model; item notes
  keep a fixed summary; catalogue and chapter notes describe their children. Notes are mostly
  English technical text with Italian summaries. It was frozen so that every variant of the
  search is measured on the same notes ("the number is one, because the vault does not change").
  It is the same vault the Mosaix vs RAG corpus is built from.
- **Search cards:** one per note, from its frontmatter: `title`, `summary`, `keywords`,
  `entities` (names), one per line. 3,288 cards: the 3 system notes (home, conventions, open
  questions) are excluded from results.
- **Questions:** 56 in Italian, written before any run and frozen on 2026-10-01,
  almost never using the words of the note's title:
  - **product** (40): one item, family, accessory or company page is the answer
    ("tubo vapore con copertura rossa e treccia di acciaio");
  - **overview** (16): the answer is a chapter, an index or a catalogue note that gathers many
    items ("gamma completa di tubi per fracking").
  An English version of each question was written at the same time; it is published, not used.
- **Hand targets:** with each question, one or more fragments of the expected note names, written
  at the same time as the questions (before any run).
- **Relevance labels:** 721 graded notes (2 answers, 1 related, 0 does not answer), TREC-style
  pooling: the top 5 of three configurations (`mistral-embed`, `text-embedding-3-large`,
  `text-embedding-3-large` + structure) plus the hand targets, on 2026-10-01, extended on
  2026-10-02 and 2026-10-03 with the notes that later variants brought into the top 3. Calibration:
  a chapter that contains the product asked for is 1 for a product question and 2 for an
  overview question. A note outside the pool counts as 0.

## Methods

All four rank the same 3,288 cards with the same question text (Italian). Embeddings:
`openai/text-embedding-3-large`, one vector per card and per question, cosine similarity, exact
scan over every card. BM25: the vault MCP server's index (body and metadata fused), best chunk per
note.

| method | what decides the order |
|---|---|
| `bm25` | keywords only |
| `embeddings` | cosine of the question with each card, nothing else |
| `embeddings+structure` | cosine, min–max normalised, plus 0.3 × the best score among the note's neighbours (notes it links to or that link to it in either direction, wikilinks and frontmatter `links`: parent, children, dossier) |
| `mosaix` (shown as `product ranker` in the results) | the private vault MCP server's ranking as measured (not the open `mosaix_mcp`): `embeddings+structure`; then, **only if the question contains a code** (letters and digits together, 4 of 56 questions), + 0.15 × min–max BM25; + 2.0 for a note whose title, file name, keyword or entity is that code; + 4.0 for a note whose key is the whole question; then variants (an item whose only reciprocal link of another record type is its family) take their family's place in the list |

The `mosaix` ranking is the one of the vault MCP server (`note_search.rank`, commit `3bdd5de`
of 2026-10-03), the product built on Mosaix vaults. It is not part of this repository; the table
above describes every step, so it can be reimplemented on any Mosaix vault. No re-ranking model
is used.

## Metrics

- **hit@3 (labels):** at least one note graded 2 among the first three. The headline metric.
- **hit@3 (targets):** a hand target among the first three. Needs no pooling, so it is fair to a
  method whose results were never labelled.
- **nDCG@5:** gains 2^grade − 1, ideal order = the best five labels of the question.
- **unjudged in top 3:** notes in the first three that have no label. When it is not zero, the
  method's label hit@3 is a lower bound.

Results are given per question type, never as one blended number: the two sets measure different
things, and one question is 2.5 points of the product set and 6.25 points of the overview set.

## Cost

No paid call. Every card and question vector comes from the private bench's embedding cache
(computed on 2026-10-01; building it again would cost about 0.055 USD for the cards on
OpenRouter). `run_private.py` stops if a vector is missing instead of computing it.

## Anonymisation and what is published

- Published: this protocol, the scripts, the aggregate results (`data/results.json`,
  [RESULTS.md](RESULTS.md)) and the 56 questions after anonymisation (`data/questions.json`).
- Not published: the vault, the labels, the hand targets, the rankings, any per-question result.
- The questions go through `bench/rag-vs-mosaix/anonymize.py` with the same private config and
  the same secret salt as the Mosaix vs RAG corpus: brands and system names become pseudonyms of
  the same length; article codes found anywhere in the vault become keyed pseudonyms (HMAC);
  public standards (ISO, EN, API, NPT, BSP, …) and physical values stay.
- `anonymize_questions.py check` fails if a published file holds a brand or other term of the
  private config, an original article code from the vault, an e-mail or a URL. It is run on the
  whole `bench/retrieval/` folder before publishing.

## Limits

- **One domain, one vault, one language pair:** industrial hoses and fittings, English notes,
  Italian questions. 56 questions: the intervals are wide (see RESULTS.md).
- **Questions and targets written by the people who built the product**, not by its users. Real
  users' questions (the pilot's search log) are not in this test.
- **Labels:** first graded by an LLM (Claude) on the pooled candidates, with calibration rules set
  and doubtful cases meant for review by one person, the product's owner. No second annotator,
  no agreement measure. The pool comes from embedding configurations, so BM25 results are largely unlabelled:
  for BM25 read the target column.
- **Retrieval inside a vault:** every method searches the same Mosaix vault, and the cards are
  built from Mosaix metadata. This does not compare a vault with a RAG store on raw text.
- **Developed on this bench:** the ranking's weights and rules (structure 0.3, code rule, variant
  grouping) were chosen by measuring on these questions. The numbers are in-sample, not a
  held-out test.
- **The vault's summaries were written by a model:** three generations of the same vault move the
  results by up to ~3 points (product) and ~6 points (overview); this test uses one, frozen.
