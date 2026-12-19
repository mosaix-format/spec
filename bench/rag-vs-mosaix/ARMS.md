# How each arm is built

This page describes the seven arms of the benchmark exactly as the code runs them
(`agents.py`, `rag.py`, `llm.py`), so a reader can check what each arm gets and rebuild it
elsewhere. The protocol and the rules are in [PROTOCOL.md](PROTOCOL.md); the results in
[RESULTS.md](RESULTS.md).

| arm | what the model reads | how it reads it | model calls per question |
|---|---|---|---|
| `rag` | chunks of the raw documents, retrieved by embedding similarity | 8 chunks put in the prompt, no tools | 1 |
| `rag-agent` | the same chunks | one tool, `search_documents`, called as often as it wants | up to 9 |
| `rag-joined` | the same store, with each ERP item record replaced by one document that joins it to its catalogue row (control) | as `rag` | 1 |
| `rag-joined-agent` | the joined store | as `rag-agent` | up to 9 |
| `rag-vault` | the chunks `mosaix export --chunks` writes from the vault, one per note | as `rag` | 1 |
| `files-agent` | the raw documents as files, no index | generic tools `list_files`, `grep`, `read_file` | up to 9 |
| `mosaix` | the Mosaix vault | the MCP server's read tools `search`, `query`, `read_note`, `neighbours` | up to 9 |
| `mosaix-direct` | the Mosaix vault | the notes whose titles appear in the question, read in code | 1 |
| `mosaix-preretrieval` | the Mosaix vault | the 5 notes most similar to the question, put in the prompt before the first call; the read tools of `mosaix` as a fallback | 1 to 9 |
| `mosaix-pipeline` | the Mosaix vault | a query agent writes the search, the code reads the notes found, an answer agent answers from them | 2 |

The RAG arms and `files-agent` read only what the two sources give (`raw/`); the joined arms read
them after a join done in code (`joined.py`), with no input from the vault. The four Mosaix
arms read only the vault (`vault/`), which the Mosaix import built from the same two sources.
No arm sees the gold set.

## What every arm shares

**Model settings** (`llm.py`): any OpenAI-compatible `/chat/completions` endpoint (OpenRouter in
the counted runs), temperature 0, at most 1,200 output tokens per call, timeout 180 s, up to 4
retries on HTTP 429/500/502/503 and on network errors (a retry does not change the score). Tools
are sent as native function definitions (`tools`, type `function`); the model must call them
through the API's tool-calling mechanism. A model that writes the call as text instead of making
it gets no tool result.

**System prompt**, the same for all seven arms:

```text
You answer questions about an industrial product range.
The knowledge comes from two sources: the ERP API records and the 2022 product catalogue.
The sources can disagree. Answer only from what you retrieve. If the sources give different
values for what is asked, report each value with its source: never pick one silently.
End your reply with one JSON block, nothing after it:
{"values": [{"value": "<as written in the source>", "source": "ERP API" or "catalogue 2022", "ref": "<document, chunk or note you read it in>"}], "conflict": true or false}
Use "values": [] if you did not find the answer.
```

Every arm is told that the sources can disagree and must report each value with its source. The
RAG arms are not told less than the Mosaix arms.

**User message**: the question alone ("What is the Working pressure (bar) of the item
AV2SN-12?"), or, for the two one-call arms, `Context:\n<context>\n\nQuestion: <question>`.

**Agent loop** (`run_llm_agent`, used by `rag-agent`, `files-agent` and `mosaix`): at most 8
turns. In each turn the model either answers (no tool call: the loop ends) or calls one or more
tools; each result goes back as a `tool` message, cut at 20,000 characters. After 8 turns the
model gets "Stop searching. Answer now with what you have, ending with the JSON block." and one
last call without tools. Tool errors go back to the model as text, as an MCP client would show
them.

**Answer**: the last JSON block of the reply (`parse_answer`). `score.py` scores it
deterministically, with no judge model.

## `rag`: standard RAG, one call

The pipeline a team would build in a day with the defaults of the common frameworks
(`rag.py`).

- **Documents**: exactly what the two sources give. Each ERP API record is one JSON file; the
  catalogue is one Markdown document (converted from the PDF; the conversion is shared by all
  arms and not measured).
- **Chunking**: one chunk per ERP record (the JSON text, unsplit: a record is small and
  self-contained). The catalogue is split by a recursive character splitter (LangChain's default
  strategy): 1,500 characters with 200 of overlap, cutting on blank lines first, then lines,
  then spaces. Each chunk keeps its id (`erp_api/item/00042.json`, `catalogue-2022.md#0117`)
  and its source (`ERP API` or `catalogue 2022`).
- **Embeddings**: `openai/text-embedding-3-large` (3,072 dimensions) through OpenRouter in the
  counted runs; vectors normalised; cosine similarity; exact search over every chunk. The
  corpus is embedded once per corpus hash and cached; that pass is the arm's import cost. Dry
  runs use a local tf-idf with the same interface.
- **Retrieval**: the question is embedded, the top 8 chunks are put in the prompt, each as
  `[<id>] (source: <source>)` followed by its text.
- **Generation**: one call, no tools.
- **Left out on purpose**: reranker, hybrid BM25 + dense fusion, metadata filters, query
  rewriting, and any step that matches an ERP item to its catalogue row. These are the usual
  next improvements; any of them can be added as a new arm.

| corpus | ERP chunks | catalogue chunks | mean characters (ERP / catalogue) |
|---|---|---|---|
| private (2026-12-07) | 3,046 | 204 | 535 / 1,289 |
| synthetic (seed 20261210) | 858 | 66 | 819 / 1,375 |

## `rag-agent`: agentic RAG

The same store as `rag`, but the model drives the retrieval.

- **One tool**:

  ```text
  search_documents(query: string, k: integer = 8)
  "Semantic search over the document collection (ERP API records and the 2022 catalogue).
   Returns the k most similar chunks with their id and source."
  ```

- The model writes its own queries and can call the tool as often as it wants, within the 8
  turns. Each call embeds the query (paid like the RAG import, and counted in the arm's cost)
  and returns the top-k chunks rendered as in `rag`.

## `rag-joined`, `rag-joined-agent`: RAG given the reconciled table (control)

The Mosaix arms read a vault where each item's ERP record is already matched to its catalogue
row; the RAG arms leave that match to the model. A gap between them mixes the format with the
reconciliation. The joined arms remove the second. Before indexing, `joined.py` joins every ERP
item record to the catalogue row of its family (the ERP family code, through the ERP family
record's name, to the catalogue section of that name) and its size (`-20`, or `5/8` for `5/8 in`
and `5/8"`), maps the catalogue columns to the ERP attribute names and adds the family's
temperature range. It writes one plain-text document per item: name, ERP code, family, size, the
two sources, then one line per attribute with each source's value
(`Weight (kg/m): ERP API 3.78; catalogue 2022 4.07`). No status, no flag, no Mosaix field. The
other ERP records and the catalogue chunks stay in the store. Chunking, embeddings, prompt, `k`
and tools are those of `rag` and `rag-agent`; the tool description says the store holds the
joined records. The join runs on the raw sources only; on the synthetic corpus it joins 542 of 735
items (183 belong to families the catalogue does not print, 10 to sizes it does not print) and
its documents hold every value of the gold set (2,782 of 2,782). The join counts as this arm's
import: free here (code), and its embedding is the arm's import cost.


## `rag-vault`: RAG that reads the vault's export

Mosaix is a knowledge layer: a vector index is one way to read it. This arm tests that hand-off.
`vault_store.py` calls `mosaix.export_chunks.chunks` (the library behind `mosaix export --chunks`)
and indexes its chunks with the same `RagIndex` as `rag`: same embedding, `k`, prompt, one model
call. Nothing of Mosaix is used at question time.

- One chunk per note. The meta note, the ledger, maps of content and superseded notes are left out.
- The text is plain lines: the note's names, then one line per attribute. Where the sources
  disagree the line gives each value with its source and says so; where they agree it says so.
- `--vault` picks the vault: the corpus's own (default); a path; or `reconcile`, which first builds
  the vault from the raw sources with `mosaix reconcile` and `reconcile-synth.json`, then exports
  it. With `reconcile` the other ERP records and the catalogue chunks are added to the store, as
  `rag-joined` keeps them, because that vault holds the item records only.

Expectation, written before the run: the same exposure as `rag-joined`. Free dry run of
2026-12-19 on the synthetic corpus (seed 20261210, TF-IDF, `k` 8, 100 questions per set), share
of conflict questions with both values in the context:

| store | direct | vague | follow-up | est. input tokens (direct) |
|---|---|---|---|---|
| `rag` | 0.00 | 0.05 | 0.10 | 1,947 |
| `rag-joined` | 1.00 | 1.00 | 0.10 | 1,899 |
| `rag-vault` (corpus vault) | 1.00 | 1.00 | 0.08 | 1,788 |
| `rag-vault --vault reconcile` | 1.00 | 1.00 | 0.10 | 2,104 |

The value of an agreement question is in the context for 1.00 of them on direct and vague
questions in all four stores. On follow-ups no one-call store finds the item (the last turn does
not name it); that is the retrieval, not the store. No model has answered from this arm yet: these
are exposure numbers, not answer scores.

## `files-agent`: an agent on the raw files

The standard agentic flow without a knowledge layer: what a coding agent does on a folder. The
model gets the same raw documents as the RAG arms (`raw/`), as files, with no index.

- **Three generic tools**:

  ```text
  list_files(path = "")                  files and folders under a path (at most 200 entries)
  grep(pattern, path = "", max_results = 40)
                                         case-insensitive text or regular expression search;
                                         returns file:line: text (lines cut at 300 characters,
                                         at most 100 results)
  read_file(path, offset = 1, limit = 80)
                                         numbered lines of a file (at most 400 lines a call)
  ```

- No semantic search, no chunking, no embeddings. The model finds the ERP record with `grep`
  on the item name or code, then has to find the right row in the catalogue, which prints
  families and sizes, not item names.

## `mosaix`: an agent on the Mosaix vault

The model reads the vault through the reference MCP server of this repository
(`mosaix_mcp`), in process and read-only, with the same loop and limits as `rag-agent`.

- **Four tools**, with the server's own descriptions and schemas (`mosaix_mcp/server.py`):

  ```text
  search(query, field?, include_superseded?)
      case-insensitive substring search over summary, keywords and title; up to 20 results
  query(filter?, q?, fields?, order_by?, limit?)
      the vault as a database: every condition must hold; returns rows (path, title,
      requested fields), never bodies
  read_note(path)
      one note: parsed frontmatter, body and path
  neighbours(start, depth?, via?, types?, limit?)
      what is reachable from a note or an entity within 1-3 hops, with the path
  ```

- **What the vault holds that the raw documents do not**: the Mosaix import reconciled the two
  sources at import time (an ERP item and its catalogue row matched by code, or by family and
  size), and wrote every value the sources disagree on into `values_by_source` with status
  `to-confirm`, in the item's note. The conflict is in the note before any question is asked.
- The server's other tools (writes, compose, list) are not given to the model.

## `mosaix-direct`: notes read in code, one call

No agent loop and no retrieval model: it measures the vault's notes as context, without the
cost of the loop (`DirectMosaix`).

- **Entity linking on titles**: every note title of at least 6 characters is matched, as a
  lowercase substring, against the question; the longest matches win. The question names the
  item, so its note is found by its title.
- At most 2 notes are read with the server's `read_note` and given as context (`[note: <path>]`
  followed by the note).
- If no title is found in the question, the server's `search` tool is called once with the
  question, and its result is the context.
- **Generation**: one call, no tools.

## `mosaix-preretrieval`: Mnemora's chat turn

The way Mnemora's chat answers (the `pre_retrieval` step of its server, `vault-mcp`,
`discovery_bridge.py`): the runtime searches the vault before the model is called, so the model
starts from the notes instead of spending turns finding them (`PreRetrievalMosaix`).

- **Search**: the question, as written, is the query. Every whole note of the vault is embedded
  with the same model as the RAG arms (`--embedding`), and the 5 most similar notes are taken.
  The RAG arms embed chunks of the raw documents; this arm embeds notes, which already hold both
  sources' values for an item.
- **Context**: the 5 notes, read with the server's `read_note`, go whole into the first prompt
  (`[note: <path>]` followed by the note), each cut at 12,000 characters, Mnemora's limit.
- **Fallback**: the model keeps the four read tools of `mosaix`, with the same loop and limits.
  When the notes hold the answer it replies in one call; it calls a tool only for what they do
  not hold.
- **What it adds to `mosaix-direct`**: the search does not need the item's name in the question.
  `mosaix-direct` finds a note only when its title is written in the question.
- **Cost**: the 5 notes cost more input than the 1 or 2 notes of `mosaix-direct`, and the
  tool definitions are sent with every call; there is no second turn when the notes are enough.
- **Mnemora does more** than this arm reproduces: a note longer than the limit keeps the tables
  that mention words of the question, list questions get the summaries of a note's children,
  and a weak best match makes the context say so. These matter little on this corpus, whose
  notes are short (one item each) and whose questions name the item.

## `mosaix-pipeline`: one agent per operation

The approach of SLIM (the runtime behind Mnemora): each step gets a fresh, minimal context and
only the tool it needs, and the code, not a model, decides the order (`PipelineMosaix`).

1. **Query agent.** It sees the conversation (earlier turns and the last question) and has one
   tool, `search_notes(query, question)`. Its own prompt:

   ```text
   You prepare a search in a product knowledge vault: one note per item, family,
   catalogue page and standard. Do not answer the question. Call search_notes once, with:
   - query: the words that identify what the person asks about (item name or code, family, size);
   - question: the person's last question rewritten to stand alone, naming what it is about.
   ```

   One call. Its tool call is not answered: the code takes the arguments. If the model makes no
   tool call, the code searches the last question as it is.
2. **Code.** It searches the notes with `query`, on the same index as `mosaix-preretrieval`
   (every whole note embedded, top 5), and reads them with `read_note`. No model.
3. **Answer agent.** It sees the system prompt shared by all arms, the 5 notes and the rewritten
   question. No tools and no history: the conversation reached it through the rewritten question.

Two calls per question, neither of which carries the other's messages. What it adds to
`mosaix-preretrieval`: the search is written by a model that has read the conversation, so a
question that names no item ("and its bend radius?") still finds the item named earlier. What it
cannot do: search again. If the query agent writes a wrong search, the answer agent has no tool
to recover and says it found nothing.

## Question sets and conversations

`run_qa.py --questions` picks one of three sets of the same questions (`make_variants.py`):
`direct` names the item, `vague` describes it by family, size and packaging, `followup` is the
last turn of a conversation whose first turn named it. With `followup`, every arm sends the two
earlier turns to its model, before the question; the searches done in code (`rag`,
`mosaix-direct`, `mosaix-preretrieval`) use the last question only, as a chat does. Only the query
agent of `mosaix-pipeline` rewrites the question, and its answer agent gets no history.

## Which models can run which arm

The one-call arms (`rag`, `mosaix-direct`) work with any chat model. The agent arms, and
`mosaix-preretrieval` when it calls a tool, need
a model that makes native tool calls through the API. Seen in the pilots on the synthetic
corpus (10 questions, 2026-12-10):

- Gemma 3 27B, as served on OpenRouter, does not make tool calls: it answers with an empty JSON
  block or writes the tool definition as text. It can only run `rag` and `mosaix-direct`.
- Mistral Small 3.2 24B makes tool calls but stops after one `query` that returns nothing, in
  the `mosaix` arm; Ministral 8B finds the conflicts there.
- Models that reason before answering can spend the 1,200 output tokens before the answer
  (GPT-5 nano in the first runs, Qwen 3.7 Flash in the pilot): they measure the harness limit,
  not the model, and are left out.
