"""Model clients for the benchmark: one interface, the same model for both arms.

- `openai`: any OpenAI-compatible /chat/completions endpoint with tools (OpenRouter, OpenAI,
  a local server). Env: LLM_BASE_URL, LLM_API_KEY. Token counts come from the response.
- `heuristic`: no model, no cost. A deterministic reader that follows each arm's tools the way a
  careful agent would (see agents.py). It checks the plumbing and gives the LLM-free floor of
  each arm; its numbers are NOT evidence about models and are reported apart.

Prices are per million tokens and come from the command line (they change: read them from the
provider's page on the day of the run and write them in the run's manifest).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    seconds: float = 0.0
    estimated: bool = False
    reasoning_tokens: int = 0     # part of output_tokens: what the model spent thinking

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        self.seconds += other.seconds
        self.estimated = self.estimated or other.estimated
        self.reasoning_tokens += other.reasoning_tokens

    def cost(self, price_in: float, price_out: float) -> float:
        return self.input_tokens / 1e6 * price_in + self.output_tokens / 1e6 * price_out

    def as_dict(self) -> dict:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "calls": self.calls, "seconds": round(self.seconds, 2), "estimated": self.estimated,
                "reasoning_tokens": self.reasoning_tokens}


def estimate_tokens(text: str) -> int:
    """~4 characters per token: used only where the provider gives no count (heuristic, embeddings)."""
    return max(1, len(text) // 4)


@dataclass
class OpenAIChat:
    model: str
    base_url: str = field(default_factory=lambda: os.environ.get("LLM_BASE_URL", "https://openrouter.ai/api/v1"))
    api_key: str = field(default_factory=lambda: os.environ.get("LLM_API_KEY", ""))
    temperature: float = 0.0
    max_tokens: int = 1200
    retries: int = 4
    # LLM_REASONING: empty = the provider's default (not sent); off = reasoning disabled;
    # low, medium, high = that effort (OpenRouter's `reasoning` parameter). Recorded in the manifest.
    reasoning: str = field(default_factory=lambda: os.environ.get("LLM_REASONING", ""))

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> tuple[dict, Usage]:
        if not self.api_key:
            raise SystemExit("LLM_API_KEY is not set")
        body = {"model": self.model, "messages": messages, "temperature": self.temperature,
                "max_tokens": self.max_tokens}
        if self.reasoning:
            body["reasoning"] = {"enabled": False} if self.reasoning == "off" else {"effort": self.reasoning}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t.get("inputSchema") or t.get("parameters") or {"type": "object"}}}
                for t in tools]
        data = json.dumps(body).encode()
        t0 = time.time()
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(f"{self.base_url.rstrip('/')}/chat/completions", data=data,
                                         headers={"Authorization": f"Bearer {self.api_key}",
                                                  "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    resp = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < self.retries:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise SystemExit(f"LLM error {e.code}: {e.read()[:500]!r}")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                # network errors (DNS, reset): retried like 5xx; they do not change the score
                if attempt < self.retries:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise SystemExit(f"LLM network error: {e}")
        u = resp.get("usage") or {}
        usage = Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0), 1, time.time() - t0,
                      reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        return resp["choices"][0]["message"], usage


def embed_openai(texts: list[str], model: str) -> tuple[list[list[float]], Usage]:
    """Embeddings through an OpenAI-compatible /embeddings endpoint (EMB_BASE_URL, EMB_API_KEY)."""
    base = os.environ.get("EMB_BASE_URL", os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"))
    key = os.environ.get("EMB_API_KEY", os.environ.get("LLM_API_KEY", ""))
    if not key:
        raise SystemExit("EMB_API_KEY is not set")
    out: list[list[float]] = []
    usage = Usage()
    for i in range(0, len(texts), 128):
        batch = texts[i:i + 128]
        req = urllib.request.Request(f"{base.rstrip('/')}/embeddings",
                                     data=json.dumps({"model": model, "input": batch}).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=180) as r:
            resp = json.loads(r.read())
        out += [d["embedding"] for d in sorted(resp["data"], key=lambda d: d["index"])]
        usage.add(Usage(resp.get("usage", {}).get("prompt_tokens", sum(map(estimate_tokens, batch))), 0, 1,
                        time.time() - t0))
    return out, usage
