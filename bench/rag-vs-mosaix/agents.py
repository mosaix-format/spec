"""The two arms, with the same model, the same questions and the same instructions.

Arms:
  rag         standard RAG: retrieve top-k chunks with the question, one model call
  rag-agent   agentic RAG: the model calls `search_documents` as often as it wants (max turns)
  mosaix      agent on the Mosaix vault through the MCP server's tools (search, query, read_note,
              neighbours), read-only
  mosaix-direct  no retrieval model and no agent loop: the note titles found verbatim in the
              question (entity linking on the vault's titles, longest first) are read in code and
              given to ONE model call. Measures the vault's notes as context, without the loop.
  mosaix-preretrieval  Mnemora's chat turn: the runtime searches the vault with the question
              before the first model call and puts the first 5 notes in the prompt whole; the model
              keeps the read tools of `mosaix` for what they do not hold.
  files-agent the "standard" agentic flow: the model gets generic file tools (list_files, grep,
              read_file) over the same raw documents the RAG arms index (corpus/raw), as a coding
              agent would work on a folder. The baseline for "agent with Mosaix vs agent without".

Each arm has two drivers:
  llm         a real model (llm.OpenAIChat)
  heuristic   no model: the retrieval a careful agent would do, to measure EXPOSURE (did the
              context the model would read contain both conflicting values?) and the input tokens
              that context costs. It never answers; it is the LLM-free part of the measure.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from llm import Usage, estimate_tokens

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

SYSTEM = """You answer questions about an industrial product range.
The knowledge comes from two sources: the ERP API records and the 2022 product catalogue.
The sources can disagree. Answer only from what you retrieve. If the sources give different
values for what is asked, report each value with its source: never pick one silently.
End your reply with one JSON block, nothing after it:
{"values": [{"value": "<as written in the source>", "source": "ERP API" or "catalogue 2022", "ref": "<document, chunk or note you read it in>"}], "conflict": true or false}
Use "values": [] if you did not find the answer."""

MOSAIX_TOOLS = ("search", "query", "read_note", "neighbours")
RAG_TOOL = {
    "name": "search_documents",
    "description": "Semantic search over the document collection (ERP API records and the 2022 catalogue). "
                   "Returns the k most similar chunks with their id and source.",
    "inputSchema": {"type": "object", "properties": {
        "query": {"type": "string"}, "k": {"type": "integer", "default": 8}}, "required": ["query"]},
}


def render_chunks(chunks: list[dict]) -> str:
    return "\n\n".join(f"[{c['id']}] (source: {c['source']})\n{c['text']}" for c in chunks)


def parse_answer(text: str) -> dict:
    """The last JSON block of the reply; {} if there is none."""
    for m in reversed(list(re.finditer(r"\{.*\}", text or "", re.S))):
        s = m.group(0)
        start = 0
        while True:
            i = s.find("{", start)
            if i < 0:
                break
            try:
                return json.loads(s[i:])
            except json.JSONDecodeError:
                start = i + 1
    return {}


# ---------------------------------------------------------------------------------------------
class MosaixTools:
    def __init__(self, vault: Path, writable: bool = False):
        from mosaix_mcp import server
        self.server = server
        self.state = server._ServerState(vault, writable=writable)
        self.tools = [t for t in server.TOOLS if t["name"] in MOSAIX_TOOLS]

    def call(self, name: str, args: dict) -> str:
        if name not in MOSAIX_TOOLS:
            return f"ERROR: unknown tool {name}"
        try:
            res = self.server._call_tool(name, args, self.state)
            return res["content"][0]["text"]
        except Exception as e:                      # tool errors go back to the model, as MCP does
            return f"ERROR: {e}"


def run_llm_agent(client, question: str, tools: list[dict], call, max_turns: int = 8,
                  first_context: str | None = None) -> tuple[str, Usage, list[dict]]:
    msgs = [{"role": "system", "content": SYSTEM}]
    user = question if first_context is None else f"Context:\n{first_context}\n\nQuestion: {question}"
    msgs.append({"role": "user", "content": user})
    usage = Usage()
    trace = []
    for _ in range(max_turns):
        msg, u = client.chat(msgs, tools or None)
        usage.add(u)
        msgs.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = msg.get("tool_calls") or []
        if not calls:
            return msg.get("content") or "", usage, trace
        for tc in calls:
            fn = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            out = call(fn, args)
            trace.append({"tool": fn, "args": args, "chars": len(out)})
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out[:20000]})
    msgs.append({"role": "user", "content": "Stop searching. Answer now with what you have, ending with the JSON block."})
    msg, u = client.chat(msgs, None)
    usage.add(u)
    return msg.get("content") or "", usage, trace


# ---------------------------------------------------------------------------------------------
class DirectMosaix:
    """Entity linking on note titles + read in code: no model call before the answer."""

    def __init__(self, tools: MosaixTools, max_notes: int = 2):
        self.tools = tools
        self.max_notes = max_notes
        self.titles: dict[str, str] = {}
        for rel, n in tools.state.index._notes.items():
            t = str((n["fm"] or {}).get("title", n["stem"])).lower().strip()
            if len(t) >= 6:
                self.titles.setdefault(t, rel)

    def context(self, question: str) -> tuple[str, list[dict]]:
        ql = question.lower()
        found = sorted((t for t in self.titles if t in ql), key=len, reverse=True)
        paths: list[str] = []
        for t in found:
            if self.titles[t] not in paths:
                paths.append(self.titles[t])
            if len(paths) >= self.max_notes:
                break
        trace, parts = [], []
        if not paths:                               # nothing linked: fall back to the search tool
            res = self.tools.call("search", {"query": question})
            trace.append({"tool": "search", "args": {"query": question}, "chars": len(res)})
            parts.append(res)
        for p in paths:
            note = self.tools.call("read_note", {"path": p})
            trace.append({"tool": "read_note", "args": {"path": p}, "chars": len(note)})
            parts.append(f"[note: {p}]\n{note}")
        return "\n\n".join(parts), trace


class PreRetrievalMosaix:
    """Mnemora's chat turn: the runtime searches the vault before the first model call.

    Mirrors `pre_retrieval` in Mnemora's server (vault-mcp, `discovery_bridge.py`): the question
    is the search query, the first 5 notes found go into the prompt whole (12,000 characters at
    most each), and the model keeps the read tools for what the injected notes do not hold. The
    note search is the same embedding as the RAG arms (`--embedding`), over whole notes instead
    of chunks of the raw documents.
    """

    def __init__(self, tools: MosaixTools, corpus: Path, embedding: str = "tfidf", top: int = 5,
                 max_chars: int = 12_000):
        from rag import RagIndex
        self.tools = tools
        self.top = top
        self.max_chars = max_chars
        vault = tools.state.vault_path
        notes = [{"id": rel, "doc": rel, "source": "vault",
                  "text": (vault / rel).read_text(encoding="utf-8", errors="replace")}
                 for rel in sorted(tools.state.index._notes)]
        self.index = RagIndex(corpus, embedding, chunks=notes)
        self.import_usage = self.index.import_usage

    def context(self, question: str) -> tuple[str, list[dict], Usage]:
        hits, usage = self.index.search(question, self.top)
        parts, trace = [], [{"tool": "pre_retrieval", "ids": [h["id"] for h in hits]}]
        for h in hits:
            note = self.tools.call("read_note", {"path": h["id"]})
            if len(note) > self.max_chars:
                note = note[:self.max_chars] + "\n[cut]"
            parts.append(f"[note: {h['id']}]\n{note}")
        return "\n\n".join(parts), trace, usage


FILE_TOOLS = [
    {"name": "list_files", "description": "List the files and folders under a path of the document folder "
                                          "(ERP API records as JSON, the 2022 catalogue as Markdown).",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "default": ""}}}},
    {"name": "grep", "description": "Case-insensitive search for a text or regular expression in the files "
                                    "under a path. Returns up to max_results lines as file:line: text.",
     "inputSchema": {"type": "object", "properties": {
         "pattern": {"type": "string"}, "path": {"type": "string", "default": ""},
         "max_results": {"type": "integer", "default": 40}}, "required": ["pattern"]}},
    {"name": "read_file", "description": "Read lines of a file, from offset (1-based) for limit lines.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}, "offset": {"type": "integer", "default": 1},
         "limit": {"type": "integer", "default": 80}}, "required": ["path"]}},
]


class FileTools:
    """Generic file tools on the raw documents: what an agent gets when there is no knowledge layer."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.files = {p.relative_to(self.root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                      .splitlines() for p in sorted(self.root.rglob("*")) if p.is_file()}

    def _under(self, path: str) -> list[str]:
        path = (path or "").strip().strip("/")
        return [f for f in self.files if not path or f == path or f.startswith(path + "/")]

    def call(self, name: str, args: dict) -> str:
        try:
            if name == "list_files":
                path = str(args.get("path", "")).strip().strip("/")
                entries = sorted({(f[len(path) + 1:] if path else f).split("/")[0] + ("/" if "/" in (f[len(path) + 1:] if path else f) else "")
                                  for f in self._under(path)})
                more = f"\n... {len(entries) - 200} more" if len(entries) > 200 else ""
                return "\n".join(entries[:200]) + more if entries else "ERROR: no such path"
            if name == "grep":
                pat = str(args.get("pattern", ""))
                try:
                    rx = re.compile(pat, re.I)
                except re.error:
                    rx = re.compile(re.escape(pat), re.I)
                limit = max(1, min(int(args.get("max_results", 40) or 40), 100))
                out = []
                for f in self._under(str(args.get("path", ""))):
                    for i, line in enumerate(self.files[f], 1):
                        if rx.search(line):
                            out.append(f"{f}:{i}: {line[:300]}")
                            if len(out) >= limit:
                                return "\n".join(out) + "\n... (more matches)"
                return "\n".join(out) or "no matches"
            if name == "read_file":
                f = str(args.get("path", "")).strip().strip("/")
                if f not in self.files:
                    return "ERROR: no such file"
                off = max(1, int(args.get("offset", 1) or 1))
                lim = max(1, min(int(args.get("limit", 80) or 80), 400))
                lines = self.files[f][off - 1:off - 1 + lim]
                return "\n".join(f"{off + i}: {x}" for i, x in enumerate(lines)) + \
                    (f"\n... ({len(self.files[f])} lines in all)" if off - 1 + lim < len(self.files[f]) else "")
            return f"ERROR: unknown tool {name}"
        except Exception as e:
            return f"ERROR: {e}"


# ---------------------------------------------------------------------------------------------
def answer(arm: str, driver: str, q: dict, *, rag=None, mosaix: MosaixTools | None = None,
           client=None, k: int = 8, max_turns: int = 8, direct: DirectMosaix | None = None,
           files: FileTools | None = None, pre: PreRetrievalMosaix | None = None) -> dict:
    """One question through one arm. Returns the record that score.py reads."""
    question = q["question"]
    if driver == "llm":
        if arm == "rag":
            chunks, u0 = rag.search(question, k)
            text, usage, trace = run_llm_agent(client, question, [], None, 1, render_chunks(chunks))
            usage.add(u0)
            trace = [{"tool": "retrieve", "ids": [c["id"] for c in chunks]}]
        elif arm == "rag-agent":
            def call(name, args):
                if name != "search_documents":
                    return f"ERROR: unknown tool {name}"
                res, u = rag.search(str(args.get("query", "")), int(args.get("k", k) or k))
                extra.add(u)
                return render_chunks(res)
            extra = Usage()
            text, usage, trace = run_llm_agent(client, question, [RAG_TOOL], call, max_turns)
            usage.add(extra)
        elif arm == "mosaix":
            text, usage, trace = run_llm_agent(client, question, mosaix.tools, mosaix.call, max_turns)
        elif arm == "mosaix-direct":
            context, trace = direct.context(question)
            text, usage, _ = run_llm_agent(client, question, [], None, 1, context)
        elif arm == "mosaix-preretrieval":
            context, trace, u0 = pre.context(question)
            text, usage, more = run_llm_agent(client, question, mosaix.tools, mosaix.call, max_turns, context)
            usage.add(u0)
            trace += more
        elif arm == "files-agent":
            text, usage, trace = run_llm_agent(client, question, FILE_TOOLS, files.call, max_turns)
        else:
            raise SystemExit(f"unknown arm {arm}")
        return {"id": q["id"], "arm": arm, "driver": driver, "reply": text, "answer": parse_answer(text),
                "usage": usage.as_dict(), "trace": trace}

    # heuristic: what the model would get to read, and its cost in input tokens
    if arm == "files-agent":
        raise SystemExit("files-agent has no heuristic driver: run it with --driver llm")
    if arm in ("mosaix-direct", "mosaix-preretrieval"):
        if arm == "mosaix-direct":
            context, trace = direct.context(question)
            u = Usage()
        else:
            context, trace, u = pre.context(question)
        usage = Usage(estimate_tokens(SYSTEM + question + context), 0, 0, 0.0, True)
        usage.add(u)
        return {"id": q["id"], "arm": arm, "driver": driver, "context": context, "usage": usage.as_dict(),
                "trace": trace}
    if arm in ("rag", "rag-agent"):
        chunks, u = rag.search(question, k)
        if arm == "rag-agent":
            # what a careful agent does: search the item name, read its ERP record, then search
            # the related family (the catalogue prints families and sizes, not item names)
            queries = [q["sku"]]
            for c in list(chunks):
                try:
                    rec = json.loads(c["text"])
                except json.JSONDecodeError:
                    continue
                if str(rec.get("name", "")).lower() == q["sku"].lower():
                    queries += [f"{r} {q['attribute']}" for r in rec.get("related", [])[:2]]
            seen = {c["id"] for c in chunks}
            for qq in queries:
                more, u2 = rag.search(qq, k)
                u.add(u2)
                chunks += [c for c in more if c["id"] not in seen]
                seen |= {c["id"] for c in more}
        context = render_chunks(chunks)
        trace = [{"tool": "retrieve", "ids": [c["id"] for c in chunks]}]
    else:
        res = mosaix.call("search", {"query": q["sku"]})
        context = res
        trace = [{"tool": "search", "args": {"query": q["sku"]}, "chars": len(res)}]
        try:
            hits = json.loads(res)
        except json.JSONDecodeError:
            hits = []
        hit = next((h for h in hits if str(h.get("title", "")).lower() == q["sku"].lower()), None)
        if hit:
            note = mosaix.call("read_note", {"path": hit["path"]})
            context += "\n" + note
            trace.append({"tool": "read_note", "args": {"path": hit["path"]}, "chars": len(note)})
        u = Usage()
    usage = Usage(estimate_tokens(SYSTEM + question + context), 0, 0, 0.0, True)
    usage.add(u)
    return {"id": q["id"], "arm": arm, "driver": driver, "context": context, "usage": usage.as_dict(),
            "trace": trace}
