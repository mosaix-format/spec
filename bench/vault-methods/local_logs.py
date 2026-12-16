"""The log of local runs (local_runs.py): every loop of every subagent, from its transcript.

Claude Code keeps each subagent's transcript in the session folder
(~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl), which can be cleaned up. This
script finds, for each transcript, the task it worked on (the chain folder or batch file of an
export, from the paths its tools touched), and writes next to the task:

  transcript.jsonl   (batchNN.transcript.jsonl for a batch) the raw transcript, copied as is
  log.jsonl          (batchNN.log.jsonl) one line per event, the shape of run_vault.py's log:
                     model_call (seq, turn, time, model, usage: input, cache creation, cache read,
                     output; the text and tool calls it returned) and tool_call (name, arguments,
                     whole result, seconds)
  usage.json         (batchNN.usage.json) totals: model calls, tokens, tool calls by name,
                     searches run, searches filtered by the agent (a pipe after the command),
                     calls outside the task's rules

`turn` is the turn of the chain being answered (from the last tN.md read); 0 before the first.

  python local_logs.py --subagents <session>/subagents --local local [--runs runs]

With --link CELL=RUN, the logs of the export folder CELL are also gathered into the run folder RUN
that `collect` built from it: log.jsonl and usage.json, never replacing a file there.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

def piped(command: str) -> bool:
    """True if the shell command does more than run the search: a pipe, a redirection or a second
    command outside quotes (a `>` inside a quoted --where query is the query's, not the shell's)."""
    bare = re.sub(r'"[^"]*"|\'[^\']*\'', "", command)
    return bool(re.search(r"[|;>&<]", bare))


TASK = re.compile(r"local[\\/]+([^\\/]+)[\\/]+((?:sd|sc|hc|ch)\d+|batch\d+)")


def _ts(s: str | None) -> float | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None
    except ValueError:
        return None


def parse(transcript: Path) -> tuple[list[dict], set[tuple[str, str]]]:
    events, tasks, pending, turn, seq = [], set(), {}, 0, 0
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        m = o.get("message")
        if not isinstance(m, dict) or not isinstance(m.get("content"), list):
            continue
        t = _ts(o.get("timestamp"))
        if o.get("type") == "assistant":
            calls = [x for x in m["content"] if x.get("type") == "tool_use"]
            for x in calls:
                p = json.dumps(x.get("input") or {})
                tasks.update((a, b) for a, b in TASK.findall(p.replace("\\\\", "\\")))
                if x["name"] == "Read":
                    r = re.search(r"t(\d+)\.md", str((x.get("input") or {}).get("file_path", "")))
                    if r:
                        turn = int(r.group(1))
            u = m.get("usage") or {}
            events.append({"seq": seq, "event": "model_call", "turn": turn, "t": t, "model": m.get("model"),
                           "usage": {"input": u.get("input_tokens", 0),
                                     "cache_creation": u.get("cache_creation_input_tokens", 0),
                                     "cache_read": u.get("cache_read_input_tokens", 0),
                                     "output": u.get("output_tokens", 0)},
                           "text": "".join(x.get("text", "") for x in m["content"] if x.get("type") == "text"),
                           "tool_calls": [{"id": x["id"], "name": x["name"], "input": x.get("input")} for x in calls]})
            seq += 1
            for x in calls:
                pending[x["id"]] = (x, turn, t)
        elif o.get("type") == "user":
            for x in m["content"]:
                if x.get("type") == "tool_result" and x.get("tool_use_id") in pending:
                    call, tturn, t0 = pending.pop(x["tool_use_id"])
                    res = x.get("content")
                    if isinstance(res, list):
                        res = "".join(r.get("text", "") for r in res if isinstance(r, dict))
                    events.append({"seq": seq, "event": "tool_call", "turn": tturn, "t": t, "name": call["name"],
                                   "input": call.get("input"), "result": res,
                                   "seconds": round(t - t0, 2) if t and t0 else None})
                    seq += 1
    return events, tasks


def usage(events: list[dict]) -> dict:
    mc = [e for e in events if e["event"] == "model_call"]
    tc = [e for e in events if e["event"] == "tool_call"]
    by: dict[str, int] = {}
    for e in tc:
        by[e["name"]] = by.get(e["name"], 0) + 1
    searches = [e for e in tc if e["name"] == "Bash" and "vault_search.py" in str((e["input"] or {}).get("command"))]
    filtered = [e for e in searches if piped(e["input"]["command"])]
    outside = [e for e in tc if e["name"] not in ("Read", "Write", "Bash", "SubagentHandback")
               or (e["name"] == "Bash" and e not in searches)]
    tot = {k: sum(e["usage"][k] for e in mc) for k in ("input", "cache_creation", "cache_read", "output")}
    return {"model_calls": len(mc), "tokens": tot, "tokens_in_total": tot["input"] + tot["cache_creation"] +
            tot["cache_read"], "tool_calls": by, "searches": len(searches), "searches_filtered": len(filtered),
            "calls_outside_rules": len(outside), "turns": max((e["turn"] for e in events), default=0),
            "models": sorted({e["model"] for e in mc if e["model"]}),
            "seconds": round(events[-1]["t"] - events[0]["t"], 1) if events and events[0]["t"] else None}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--subagents", type=Path, required=True)
    ap.add_argument("--local", type=Path, required=True)
    ap.add_argument("--runs", type=Path, default=Path(__file__).resolve().parent / "runs")
    ap.add_argument("--link", action="append", default=[], metavar="CELL=RUN",
                    help="gather the logs of export folder CELL into run folder RUN (repeatable)")
    a = ap.parse_args()
    done: dict[Path, list[Path]] = {}
    for tr in sorted(a.subagents.glob("agent-*.jsonl")):
        events, tasks = parse(tr)
        if len(tasks) != 1:
            continue                                        # not a benchmark subagent, or more than one task
        cell, task = next(iter(tasks))
        cell_dir = a.local / cell
        if not cell_dir.exists():
            continue
        prefix = "" if not task.startswith("batch") else f"{task}."
        where = cell_dir / task if not prefix else cell_dir
        shutil.copyfile(tr, where / f"{prefix}transcript.jsonl")
        meta = tr.with_suffix(".meta.json")
        if meta.exists():
            shutil.copyfile(meta, where / f"{prefix}transcript.meta.json")
        (where / f"{prefix}log.jsonl").write_text(
            "".join(json.dumps({"task": task, **e}, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
        u = {"cell": cell, "task": task, "agent": tr.stem[6:], **usage(events)}
        (where / f"{prefix}usage.json").write_text(json.dumps(u, indent=1), encoding="utf-8")
        done.setdefault(cell_dir, []).append(where / f"{prefix}log.jsonl")
        print(cell, task, u["model_calls"], "calls", u["tokens_in_total"], "tokens in", u["searches"], "searches",
              u["searches_filtered"], "filtered", u["calls_outside_rules"], "outside")
    links = dict(x.split("=", 1) for x in a.link)
    for cell_dir, logs in done.items():
        run = a.runs / links[cell_dir.name] if cell_dir.name in links else None
        if run is None or not run.exists():
            continue
        if (run / "log.jsonl").exists():
            print(f"{run.name}: log.jsonl exists, left as is")
            continue
        lines, totals = [], []
        for lf in sorted(logs):
            lines += lf.read_text(encoding="utf-8").splitlines()
            totals.append(json.loads(lf.with_name(lf.name.replace("log.jsonl", "usage.json")).read_text(encoding="utf-8")))
        (run / "log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (run / "usage.json").write_text(json.dumps({"tasks": totals}, indent=1), encoding="utf-8")
        print(f"{run.name}: log.jsonl ({len(lines)} events), usage.json")

if __name__ == "__main__":
    main()
