"""Answer an exported chain cell (local_runs.py export --self-search) with a model served on this
machine (LM Studio, Ollama: any OpenAI-compatible server), at no cost, to vary the capability of
the model below the Claude subagents.

The model gets what a subagent gets: the instructions of t01.md (the format's rules, and for a
Mosaix schema cell the meta note), then the turns one by one in one conversation. The search
command of the instructions is a tool, vault_search, whose arguments are the command's options;
each call runs vault_search.py itself, so the search, its log (searches.jsonl) and the score are
the same code as for the subagents. Answers go to aNN.json, as the subagents write them, and
`local_runs.py collect` scores the cell.

Every model call and tool call is logged to <chain>/log.jsonl, and the totals to usage.json,
as local_logs.py writes them for the subagents.

  python local_models.py --export local/fresh-BM-fields-qwen3-14b --model qwen/qwen3-14b \\
      --base-url http://localhost:1234/v1
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))

from llm import OpenAIChat  # noqa: E402

MAX_CALLS = 16          # model calls in one turn: searches, then the answer
NOTE = ("Here the search command is the tool vault_search: call it with the command's options as "
        "arguments (turn is the turn id). Answer each turn in plain text ending with the JSON block "
        "the instructions ask for.")


class BudgetReached(Exception):
    pass


class Meter:
    """What a paid run has spent (prices per million tokens); past the cap the run stops."""
    def __init__(self, price_in: float, price_out: float, cap: float, spent: float = 0.0):
        self.price_in, self.price_out, self.cap, self.spent = price_in, price_out, cap, spent

    def add(self, u) -> None:
        self.spent += u.input_tokens / 1e6 * self.price_in + u.output_tokens / 1e6 * self.price_out

    def check(self) -> None:
        """Called before each turn: a turn is never cut in half."""
        if self.cap and self.spent >= self.cap:
            raise BudgetReached(f"budget reached: {self.spent:.4f} of {self.cap}")


def tool_for(schema: bool) -> dict:
    props = {"turn": {"type": "string", "description": "the turn id, e.g. sd01-t03"},
             "query": {"type": "string", "description": "item name or code (words to search)"}}
    if schema:
        props["fields"] = {"type": "string", "description": "the fields to read, comma separated"}
        props["where"] = {"type": "string", "description": "a one-line Mosaix query, instead of query"}
    else:
        props["attribute"] = {"type": "string", "description": "the attribute asked, or empty"}
    return {"name": "vault_search", "description": "Search the vault, as the instructions' command does.",
            "parameters": {"type": "object", "properties": props, "required": ["turn"]}}


def run_search(cell: Path, args: dict, schema: bool) -> str:
    cmd = [sys.executable, str(HERE / "vault_search.py"), "--cell", str(cell), "--turn", str(args.get("turn", ""))]
    for k in (("query", "fields", "where") if schema else ("query", "attribute")):
        if args.get(k) not in (None, ""):
            cmd += [f"--{k}", str(args[k])]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return (r.stdout or "") + (f"\n(error: {r.stderr.strip().splitlines()[-1]})" if r.returncode and r.stderr.strip() else "")


def answer_json(text: str, tid: str) -> dict:
    """The reply as the subagents write it: {"id", "reply"}; reply is the text if no JSON block parses."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    blocks = re.findall(r"\{.*\}", text, flags=re.S)
    for b in reversed(blocks):
        try:
            return {"id": tid, "reply": json.loads(b)}
        except json.JSONDecodeError:
            m = re.search(r'\{\s*"values".*', b, flags=re.S)
            if m:
                try:
                    return {"id": tid, "reply": json.loads(m.group(0))}
                except json.JSONDecodeError:
                    pass
    return {"id": tid, "reply": text}


def tool_commands(head: str) -> str:
    """The instructions with each search command written as the tool call it is in these runs
    (`vault_search turn=<turn id> query="..."`), not as the shell line a subagent runs: the long
    script and cell paths are left out. The same for every format (--tool-commands)."""
    head = re.sub(r'python "[^"]*vault_search\.py" --cell "[^"]*" --turn <turn id>', "vault_search turn=<turn id>", head)
    head = re.sub(r'--(query|where|fields|attribute) "', r'\1="', head)
    head = re.sub(r'--(query|where|fields|attribute)\b', r'\1', head)
    return head.replace(" with the command below, run with\nthe Bash tool", " with the tool below")


def run_chain(task: dict, cell: Path, client: OpenAIChat, schema: bool, log, suffix: str = "",
              meter: Meter | None = None, tot: dict | None = None, short: bool = False) -> dict:
    """suffix ends every user message: "/no_think" turns a Qwen3 model's reasoning off."""
    d = Path(task["dir"])
    head = (d / "t01.md").read_text(encoding="utf-8").split("# Turn 1")[0].strip()
    if short:
        head = tool_commands(head)
    msgs = [{"role": "system", "content": head + "\n\n" + NOTE}]
    tools = [tool_for(schema)]
    tot = tot if tot is not None else {}
    tot.update({"model_calls": 0, "input": 0, "output": 0, "reasoning_tokens": 0, "tool_calls": 0,
                "seconds": 0.0, "errors": 0, "nudges": 0})

    def count(u) -> None:
        if u:
            tot["input"] += u.input_tokens
            tot["output"] += u.output_tokens
            tot["reasoning_tokens"] += u.reasoning_tokens
            if meter:
                meter.add(u)
    for n in range(1, task["turns"] + 1):
        if meter:
            meter.check()
        text = (d / f"t{n:02d}.md").read_text(encoding="utf-8")
        turn = text.split(f"# Turn {n}", 1)[1].strip()
        tid = re.search(r"Turn id: (\S+)", turn).group(1)
        msgs.append({"role": "user", "content": turn + suffix})
        reply, nudged = "", False
        for k in range(MAX_CALLS):
            last = k == MAX_CALLS - 1
            if last:
                msgs.append({"role": "user", "content": "Stop searching. Answer now with what you have, ending with the JSON block." + suffix})
            t0 = time.time()
            try:
                msg, u = client.chat(msgs, None if last else tools)
            except SystemExit as exc:                       # a server error is logged, the turn goes on empty
                tot["errors"] += 1
                log({"event": "error", "turn": tid, "error": str(exc)[:500]})
                msg, u = {"role": "assistant", "content": ""}, None
            dt = time.time() - t0
            tot["model_calls"] += 1
            tot["seconds"] += dt
            calls = msg.get("tool_calls") or []
            log({"event": "model_call", "turn": tid, "seconds": round(dt, 2),
                 "usage": {"input": u.input_tokens, "output": u.output_tokens, "reasoning": u.reasoning_tokens} if u else None,
                 "text": msg.get("content"), "reasoning_chars": len(msg.get("reasoning_content") or ""),
                 "tool_calls": [c["function"] for c in calls]})
            count(u)
            msgs.append({k2: v for k2, v in msg.items() if k2 in ("role", "content", "tool_calls")})
            if not calls:
                reply = msg.get("content") or ""
                if reply.strip() or nudged or k >= MAX_CALLS - 1:
                    break
                # a reasoning model can spend its tokens thinking and reply nothing: it is asked once
                # more, without tools, the same for every cell
                nudged = True
                tot["nudges"] += 1
                log({"event": "empty_reply", "turn": tid})
                msgs.append({"role": "user", "content": "Your reply was empty. Answer now with what you have, ending with the JSON block." + suffix})
                t0 = time.time()
                try:
                    msg, u = client.chat(msgs, None)
                except SystemExit as exc:
                    tot["errors"] += 1
                    log({"event": "error", "turn": tid, "error": str(exc)[:500]})
                    msg, u = {"role": "assistant", "content": ""}, None
                tot["model_calls"] += 1
                tot["seconds"] += time.time() - t0
                count(u)
                log({"event": "model_call", "turn": tid, "usage": {"input": u.input_tokens, "output": u.output_tokens, "reasoning": u.reasoning_tokens} if u else None,
                     "text": msg.get("content"), "reasoning_chars": len(msg.get("reasoning_content") or ""), "tool_calls": []})
                msgs.append({"role": "assistant", "content": msg.get("content") or ""})
                reply = msg.get("content") or ""
                break
            for c in calls:
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                args.setdefault("turn", tid)
                t1 = time.time()
                out = run_search(cell, args, schema) if c["function"]["name"] == "vault_search" else \
                    f"(no tool named {c['function']['name']})"
                tot["tool_calls"] += 1
                log({"event": "tool_call", "turn": tid, "name": c["function"]["name"], "input": args,
                     "result": out, "seconds": round(time.time() - t1, 2)})
                msgs.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": out[:20000]})
        (d / f"a{n:02d}.json").write_text(json.dumps(answer_json(reply, tid), ensure_ascii=False), encoding="utf-8")
    return tot


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", type=Path, required=True, help="a cell exported with --self-search, not yet answered")
    ap.add_argument("--model", required=True)
    ap.add_argument("--base-url", default="http://localhost:1234/v1")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--chains", default="", help="comma separated chain ids; default all")
    ap.add_argument("--price-in", type=float, default=0.0, help="per million input tokens (paid runs)")
    ap.add_argument("--price-out", type=float, default=0.0, help="per million output tokens (paid runs)")
    ap.add_argument("--budget", type=float, default=0.0, help="cap in USD for this call: no new turn past it")
    ap.add_argument("--spent", type=float, default=0.0, help="already spent of the cap (a round of several calls)")
    ap.add_argument("--i-have-approval", action="store_true",
                    help="a paid run (a server not on this machine) needs the owner's approval of the amount")
    ap.add_argument("--tool-commands", action="store_true",
                    help="write the instructions' search commands as tool calls, without paths (every format)")
    ap.add_argument("--no-think", action="store_true",
                    help="end every user message with /no_think (Qwen3): the same model without reasoning")
    a = ap.parse_args()
    meta = json.loads((a.export / "export.json").read_text(encoding="utf-8"))
    if not meta.get("self_search"):
        raise SystemExit("export the cell with --self-search")
    schema = meta["access"] == "schema"
    local = any(h in a.base_url for h in ("localhost", "127.0.0.1"))
    if not local:
        if not a.i_have_approval:
            raise SystemExit("a paid run needs --i-have-approval: the owner approves the amount first")
        if not (a.price_in and a.price_out and a.budget):
            raise SystemExit("a paid run needs --price-in, --price-out and --budget")
    client = OpenAIChat(a.model, base_url=a.base_url, max_tokens=a.max_tokens,
                        **({"api_key": "local"} if local else {}))      # paid: LLM_API_KEY from the environment
    meter = None if local else Meter(a.price_in, a.price_out, a.budget, a.spent)
    stopped = None
    want = {c for c in a.chains.split(",") if c}
    usage = []
    for task in meta["tasks"]:
        d = Path(task["dir"])
        if want and d.name not in want:
            continue
        if any(d.glob("a*.json")):
            raise SystemExit(f"{d} has answers already: a cell is answered once")
        with (d / "log.jsonl").open("w", encoding="utf-8") as f:
            def log(ev, f=f):
                f.write(json.dumps({"t": round(time.time(), 2), **ev}, ensure_ascii=False) + "\n")
                f.flush()
            t0 = time.time()
            tot = {}
            try:
                run_chain(task, a.export.resolve(), client, schema, log, "\n/no_think" if a.no_think else "", meter, tot,
                          short=a.tool_commands)
            except BudgetReached as exc:
                stopped = str(exc)
                log({"event": "stopped", "reason": stopped})
        tot.update(chain=d.name, model=a.model, wall_seconds=round(time.time() - t0, 1), stopped=stopped)
        (d / "usage.json").write_text(json.dumps(tot, indent=1), encoding="utf-8")
        usage.append(tot)
        print(json.dumps(tot))
        if stopped:
            break
    (a.export / f"usage-{re.sub(r'[^A-Za-z0-9.-]+', '_', a.model)}.json").write_text(
        json.dumps({"model": a.model, "base_url": a.base_url, "no_think": a.no_think, "tool_commands": a.tool_commands, "reasoning": client.reasoning,
                    "prices_per_mtok": {"in": a.price_in, "out": a.price_out}, "budget": a.budget,
                    "spent": round(meter.spent - a.spent, 4) if meter else 0.0,  # this call only
                    "spent_before": a.spent, "stopped": stopped, "chains": usage}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
