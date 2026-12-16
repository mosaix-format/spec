"""The run log: every model call, tool call and code step of a run, one JSON line each.

Written to runs/<name>/log.jsonl next to answers.jsonl, so every answer can be rebuilt step by
step: what the model was sent, what it replied, which tools it called with which arguments and
what they returned, what the code searched and read, and the tokens and seconds of each call.

Each line has:
  qid    the question
  seq    the order of the line within the question (0, 1, 2, ...)
  step   the stage: query_agent, search, read, answer_agent, agent, ...
  turn   for model calls, the turn of the loop (1 = first call of that step)
  event  model_call | tool_call | code
and the event's data:
  model_call  request (messages, tool names), response (the message as returned), usage
  tool_call   name, args, result (whole), chars
  code        what the code did (query, hits with scores, the context passed on, ...)

The log holds the model's whole input and output: it is the evidence behind every number.
It contains no API key (the key is in the HTTP header, never in a message).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from llm import Usage


class RunLog:
    def __init__(self, path: Path | None):
        self.f = path.open("a", encoding="utf-8") if path else None
        self.qid, self.step, self.seq, self.turn = None, None, 0, 0

    def question(self, qid: str) -> None:
        self.qid, self.seq, self.step, self.turn = qid, 0, None, 0

    def at(self, step: str) -> None:
        self.step, self.turn = step, 0

    def write(self, event: str, **data) -> None:
        if not self.f:
            return
        line = {"qid": self.qid, "seq": self.seq, "step": self.step, "event": event,
                "t": time.strftime("%Y-%m-%dT%H:%M:%S"), **data}
        self.f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        self.f.flush()
        self.seq += 1

    def code(self, **data) -> None:
        self.write("code", **data)

    def tool(self, name: str, args: dict, result: str) -> None:
        self.write("tool_call", turn=self.turn, name=name, args=args, result=result, chars=len(result))

    def close(self) -> None:
        if self.f:
            self.f.close()


class LoggedClient:
    """Wraps a model client: every chat() call goes to the log with its request and response."""

    def __init__(self, client, log: RunLog):
        self.client, self.log = client, log

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> tuple[dict, Usage]:
        self.log.turn += 1
        msg, usage = self.client.chat(messages, tools)
        self.log.write("model_call", turn=self.log.turn,
                       request={"messages": [dict(m) for m in messages],
                                "tools": [t["name"] for t in tools or []]},
                       response=msg, usage=usage.as_dict())
        return msg, usage
