"""The two arms, with the same model, the same questions and the same instructions.

Arms:
  rag         standard RAG: retrieve top-k chunks with the question, one model call
  rag-agent   agentic RAG: the model calls `search_documents` as often as it wants (max turns)
  mosaix      agent on the Mosaix vault through the MCP server's tools (search, query, read_note,
              neighbours), read-only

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
def answer(arm: str, driver: str, q: dict, *, rag=None, mosaix: MosaixTools | None = None,
           client=None, k: int = 8, max_turns: int = 8) -> dict:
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
        else:
            raise SystemExit(f"unknown arm {arm}")
        return {"id": q["id"], "arm": arm, "driver": driver, "reply": text, "answer": parse_answer(text),
                "usage": usage.as_dict(), "trace": trace}

    # heuristic: what the model would get to read, and its cost in input tokens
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
