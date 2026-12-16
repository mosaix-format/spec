"""One run of the vault-methods benchmark: one vault, one question set, one orchestration, once.
Writes runs/<name>/{manifest.json, answers.jsonl, scores.jsonl, summary.json}.

Orchestrations (PROTOCOL.md, section 4):
  pipeline  1. query agent: one model call, its only tool `search_notes`; it writes the search
               query, the question rewritten to stand alone and the attribute asked.
            2. search (code): the same index over the vault's knowledge notes for every vault.
            3. read (code): --access fields (A1: the format's most selective standard read,
               vaultread.FieldAccess) or whole (A2: the whole notes).
            4. answer agent: one model call, no tools, no history: the rewritten question and
               what step 3 read.
  agent     the same model with two generic tools, `search(query)` and `read_note(path)`, at
            most --max-turns turns. Secondary.

Drivers: `llm` (a real model, paid) and `heuristic` (no model: the stand-ins of dryrun.py in
place of the query agent; it measures what would reach the model, never answers).

Run rules (those of rag-vs-mosaix/run_qa.py):
- a run name is used once;
- the benchmark code must be committed (the commit goes in the manifest), unless --dry-run;
- the vault, corpus and question set hashes go in the manifest;
- a paid run needs --i-have-approval (the budget is agreed with the owner before spending).

Usage:
  python run_vault.py --vaults vaults-synth --vault MX --corpus ../rag-vs-mosaix/corpus-synth \\
      --questions vague --access fields --name mx-a1-vague-luna-r1 --driver llm --model <id> ...
"""
from __future__ import annotations

import argparse
import re
import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent / "rag-vs-mosaix"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(HERE))

from agents import SYSTEM, parse_answer, run_llm_agent  # noqa: E402
from calllog import LoggedClient, RunLog  # noqa: E402
from llm import OpenAIChat, Usage, estimate_tokens  # noqa: E402
from rag import RagIndex  # noqa: E402
from score import _num, load_questions, same, score_answer, score_exposure, source_kind, summarize  # noqa: E402
from vaultread import ATTRIBUTES, FieldAccess, attribute_of, query_of, vault_notes  # noqa: E402

SETS = ("direct", "vague", "followup", "provenance", "chains", "hard-chains", "schema-chains",
        "schema-chains-fresh")
HARD_CHAINS = HERE / "questions" / "questions-hard-chains.jsonl"
SCHEMA_CHAINS = HERE / "questions" / "questions-schema-chains.jsonl"
SCHEMA_CHAINS_FRESH = HERE / "questions" / "questions-schema-chains-fresh.jsonl"
PROVENANCE = HERE / "questions" / "questions-provenance.jsonl"
CHAINS = HERE / "questions" / "questions-chains.jsonl"
OTHER = "other"

QUERY_SYSTEM = """You prepare a read of a product knowledge vault. Do not answer the question.
Call search_notes once, with:
- query: the words that identify what the person asks about (item name or code, family, size);
- question: the person's last question rewritten to stand alone, naming what it is about;
- attribute: the attribute asked, from the list, or "other"."""

QUERY_TOOL = {
    "name": "search_notes",
    "description": "Search the vault's notes. The notes found are read for the attribute named and "
                   "passed on with the rewritten question.",
    "inputSchema": {"type": "object", "properties": {
        "query": {"type": "string", "description": "words that identify the item: name, code, family, size"},
        "question": {"type": "string", "description": "the last question rewritten to stand alone"},
        "attribute": {"type": "string", "enum": [*ATTRIBUTES, OTHER]}},
        "required": ["query", "question", "attribute"]},
}

AGENT_TOOLS = [
    {"name": "search", "description": "Search the vault's notes. Returns the paths and titles of the "
                                      "5 most similar notes.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "read_note", "description": "Read a note of the vault, whole, by the path search returned.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
]


def load_set(corpus: Path, qset: str, provenance: Path = PROVENANCE, chains: Path = CHAINS
             ) -> tuple[list[dict], bytes]:
    """The questions of a set; for `chains`, the chains (each with its `turns`)."""
    if qset in ("provenance", "chains", "hard-chains", "schema-chains", "schema-chains-fresh"):
        f = {"provenance": provenance, "chains": chains, "hard-chains": HARD_CHAINS,
             "schema-chains": SCHEMA_CHAINS,
             "schema-chains-fresh": SCHEMA_CHAINS_FRESH}[qset]
        if not f.exists():
            raise SystemExit(f"{f} is missing: run make_{qset.replace('-', '_')}.py first")
        raw = f.read_bytes()
        return [json.loads(x) for x in raw.decode("utf-8").splitlines()], raw
    from score import questions_file
    return list(load_questions(corpus, qset).values()), questions_file(corpus, qset).read_bytes()


class VaultReader:
    """Search and read one vault, the same way for every vault except the read of step 3."""

    def __init__(self, vault: Path, corpus: Path, kind: str, access: str, embedding: str = "tfidf",
                 top: int = 5, max_chars: int = 12_000, render: str = "lines"):
        self.vault, self.top, self.max_chars = vault, top, max_chars
        self.notes = vault_notes(vault)
        self.by_id = {n["id"]: n for n in self.notes}
        self.index = RagIndex(corpus, embedding, chunks=self.notes)
        self.reader = FieldAccess(vault, kind if access == "fields" else "whole", render)

    def context(self, query: str, attr: str | None, log: RunLog | None = None) -> tuple[str, dict, Usage]:
        """Steps 2 and 3 of the pipeline. The Usage returned is the search's (embedding), never the
        model's: TF-IDF is free and its count is an estimate."""
        log = log or RunLog(None)
        log.at("search")
        hits, u = self.index.search(query, self.top)
        log.code(query=query, hits=[{"id": h["id"], "score": round(h["score"], 4)} for h in hits],
                 search_usage=u.as_dict())
        log.at("read")
        ctx = self.reader.slice(hits, attr, self.max_chars)
        log.code(access=self.reader.kind, attribute=attr, context=ctx, chars=len(ctx))
        return ctx, {"tool": "read", "ids": [h["id"] for h in hits], "attribute": attr}, u

    def call(self, name: str, args: dict, search_usage: Usage, log: RunLog | None = None) -> str:
        out = self._call(name, args, search_usage)
        if log:
            log.tool(name, args, out)
        return out

    def _call(self, name: str, args: dict, search_usage: Usage) -> str:
        if name == "search":
            hits, u = self.index.search(str(args.get("query", "")), self.top)
            search_usage.add(u)
            return json.dumps([{"path": h["id"], "title": _title(h["text"], h["id"])} for h in hits],
                              ensure_ascii=False)
        if name == "read_note":
            n = self.by_id.get(str(args.get("path", "")).strip())
            if not n:
                return "ERROR: no such note"
            t = n["text"]
            return t if len(t) <= self.max_chars else t[:self.max_chars] + "\n[cut]"
        return f"ERROR: unknown tool {name}"


def _title(text: str, default: str) -> str:
    for ln in text.splitlines()[:30]:
        if ln.startswith("title:"):
            return ln[6:].strip().strip('"')
    return default


def plan(client, question: str, history: list[dict]) -> tuple[str, str, str | None, Usage, dict]:
    msgs = [{"role": "system", "content": QUERY_SYSTEM}, *history, {"role": "user", "content": question}]
    msg, usage = client.chat(msgs, [QUERY_TOOL])
    args = {}
    for tc in msg.get("tool_calls") or []:
        if tc["function"]["name"] == QUERY_TOOL["name"]:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            break
    query = str(args.get("query") or "").strip() or question        # no tool call: search the question
    standalone = str(args.get("question") or "").strip() or question
    attr = args.get("attribute")
    attr = attr if attr in ATTRIBUTES else None
    return query, standalone, attr, usage, {"tool": QUERY_TOOL["name"], "args": args, "fallback": not args}


def answer(q: dict, driver: str, orchestration: str, vr: VaultReader, client=None, max_turns: int = 8,
           log: RunLog | None = None) -> dict:
    """One question. `usage` counts the model's tokens only; `search_usage` the embedding's.
    `context` is everything the answering model was given from the vault (the slice in the
    pipeline, every tool result in the agent loop): the refs of the answer are checked against it."""
    log = log or RunLog(None)
    log.question(q["id"])
    question, hist = q["question"], q.get("history") or []
    search = Usage()
    if driver == "heuristic":
        if orchestration != "pipeline":
            raise SystemExit("the agent orchestration has no heuristic driver: run it with --driver llm")
        query, attr = query_of(q), attribute_of(question)
        log.at("query_agent")
        log.code(standin=True, query=query, attribute=attr)
        ctx, step, search = vr.context(query, attr, log)
        usage = Usage(estimate_tokens(SYSTEM + question + ctx), 0, 0, 0.0, True)
        return {"id": q["id"], "driver": driver, "context": ctx, "usage": usage.as_dict(),
                "search_usage": search.as_dict(),
                "trace": [{"tool": QUERY_TOOL["name"], "args": {"query": query, "attribute": attr},
                           "standin": True}, step]}
    lc = LoggedClient(client, log)
    if orchestration == "pipeline":
        log.at("query_agent")
        query, standalone, attr, usage, step = plan(lc, question, hist)
        log.code(query=query, question=standalone, attribute=attr, fallback=step["fallback"])
        ctx, read, search = vr.context(query, attr, log)
        log.at("answer_agent")
        text, u1, _ = run_llm_agent(lc, standalone, [], None, 1, ctx)
        usage.add(u1)
        trace = [step, read]
    else:
        log.at("agent")
        results: list[str] = []

        def call(n, a):
            out = vr.call(n, a, search, log)
            results.append(out)
            return out
        text, usage, trace = run_llm_agent(lc, question, AGENT_TOOLS, call, max_turns, None, hist)
        ctx = "\n\n".join(results)
    log.at("answer")
    parsed = parse_answer(text)
    log.code(answer=parsed)
    return {"id": q["id"], "driver": driver, "reply": text, "answer": parsed, "context": ctx,
            "usage": usage.as_dict(), "search_usage": search.as_dict(), "trace": trace}


def answer_chain(chain: dict, driver: str, vr: VaultReader, client=None, log: RunLog | None = None):
    """One chain (make_chains.py): its turns in order, each answered with the conversation before
    it. Yields one record per turn. The query agent gets what the person and the model said; the
    answer agent gets that and every context read before, as a chat keeps what its tools
    returned. So the context grows turn by turn, by what the vault's read gives each time.

    The heuristic driver has no model: its query is the item and attribute of the gold (the
    reference resolved, an oracle) and its reply is the gold value; it measures what would reach
    the model at each turn, never answers."""
    log = log or RunLog(None)
    said: list[dict] = []                    # the query agent's history
    convo: list[dict] = []                   # the answer agent's history: said, with the contexts
    for t in chain["turns"]:
        log.question(t["id"])
        question = t["question"]
        if driver == "heuristic":
            query, attr = f"{t['sku']} {t['attribute']}", t["attribute"]
            log.at("query_agent")
            log.code(standin=True, query=query, attribute=attr)
            ctx, read, search = vr.context(query, attr, log)
            user = f"Context:\n{ctx}\n\nQuestion: {question}"
            reply = json.dumps({"values": [{"value": v, "source": k, "ref": t["sku"]} for k, v in t["gold"].items()],
                                "conflict": t["kind"] == "C"})
            usage = Usage(estimate_tokens(SYSTEM + "".join(m["content"] for m in convo) + user),
                          estimate_tokens(reply), 0, 0.0, True)
            step, parsed = {"tool": QUERY_TOOL["name"], "args": {"query": query, "attribute": attr},
                            "standin": True}, None
        else:
            lc = LoggedClient(client, log)
            log.at("query_agent")
            query, standalone, attr, usage, step = plan(lc, question, said)
            log.code(query=query, question=standalone, attribute=attr, fallback=step["fallback"])
            ctx, read, search = vr.context(query, attr, log)
            user = f"Context:\n{ctx}\n\nQuestion: {standalone}"
            log.at("answer_agent")
            reply, u1, _ = run_llm_agent(lc, standalone, [], None, 1, ctx, convo)
            usage.add(u1)
            log.at("answer")
            parsed = parse_answer(reply)
            log.code(answer=parsed)
        rec = {"id": t["id"], "chain": chain["id"], "turn": t["turn"], "driver": driver, "context": ctx,
               "history_messages": len(convo), "usage": usage.as_dict(), "search_usage": search.as_dict(),
               "trace": [step, read]}
        if driver != "heuristic":
            rec.update(reply=reply, answer=parsed)
        said += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        convo += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        yield rec


def score_provenance(q: dict, rec: dict) -> dict:
    """correct: the asked value is reported, always with the gold source; wrong_source: it is
    reported with the other source; missing: not reported."""
    vals = (rec.get("answer") or {}).get("values") or []
    hits = [v for v in vals if same(q["asked_value"], v.get("value"))]
    want = source_kind(q["gold_source"])
    outcome = "missing" if not hits else (
        "correct" if all(source_kind(v.get("source")) == want for v in hits) else "wrong_source")
    return {"id": q["id"], "kind": "P", "outcome": outcome, "input_tokens": rec["usage"]["input_tokens"],
            "output_tokens": rec["usage"]["output_tokens"]}


def score_sources(q: dict, rec: dict) -> dict:
    """A sources turn (schema chains): correct when the asked value is reported and the sources
    named for it are exactly the gold sources; partial when some of them; wrong when another
    source is named; missing when the value is not reported. A source field may name several."""
    vals = (rec.get("answer") or {}).get("values") or []
    hits = [v for v in vals if same(q["asked_value"], v.get("value"))]
    named = {source_kind(part) for v in hits for part in re.split(r",|;| and |\+|/", str(v.get("source") or ""))}
    named.discard("?")
    want = {source_kind(s) for s in q["gold_sources"]}
    outcome = "missing" if not hits else ("correct" if named == want else
                                          "partial" if named and named < want else "wrong")
    return {"id": q["id"], "kind": "S", "outcome": outcome, "input_tokens": rec["usage"]["input_tokens"],
            "output_tokens": rec["usage"]["output_tokens"]}


def score_filter(q: dict, rec: dict) -> dict:
    """A filter turn (schema chains): the codes given against the gold codes. correct when the
    two sets are equal; recall and precision either way."""
    vals = (rec.get("answer") or {}).get("values") or []
    got = {str(v.get("value") or "").strip().lower() for v in vals} - {""}
    want = {s.lower() for s in q["gold"]}
    hit = len(got & want)
    return {"id": q["id"], "kind": "F", "outcome": "correct" if got == want else "wrong",
            "recall": hit / len(want), "precision": hit / len(got) if got else 0.0,
            "input_tokens": rec["usage"]["input_tokens"], "output_tokens": rec["usage"]["output_tokens"]}


SCORERS = {"P": score_provenance, "S": score_sources, "F": score_filter}


REF_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-/.#]{4,}")


def ref_grounded(ref, context: str) -> bool:
    """A ref is grounded if it names something the model was given: an identifier of 5 characters
    or more in the ref (a code, a path, a source_ref, a page) that occurs in the context. A ref
    made up, or naming a document the model never saw, is not."""
    if not ref or not context:
        return False
    low = context.lower()
    for tok in REF_ID.findall(str(ref)):
        tok = tok.lower().rstrip(".")
        for cand in {tok, tok.removesuffix(".md"), tok.rsplit("/", 1)[-1].removesuffix(".md")}:
            if len(cand) >= 5 and any(ch.isdigit() for ch in cand) and cand in low:
                return True
    return False


NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def value_supported(value, context: str) -> bool:
    """A value of the answer is supported if the model was given it: the same number (sign and
    unit aside) occurs in the context, or the same text. Otherwise it was made up."""
    if value in (None, ""):
        return False
    v = str(value).strip()
    if v and v in context:
        return True
    n = _num(v)
    if n is None:
        return v.lower() in context.lower()
    return any(_num(x) == abs(n) for x in NUMBER.findall(context))


def _plain_values(rec: dict) -> dict:
    """A small model may list bare values ("250") instead of {value, source, ref} objects: each
    becomes {"value": v}, so it is scored as a value with no source and no ref, not a crash."""
    ans = rec.get("answer")
    vals = ans.get("values") if isinstance(ans, dict) else None
    if not isinstance(vals, list) or all(isinstance(v, dict) for v in vals):
        return rec
    fixed = [v if isinstance(v, dict) else {"value": v} for v in vals]
    return {**rec, "answer": {**ans, "values": fixed}}


def _values(rec: dict) -> frozenset:
    out = set()
    for v in (rec.get("answer") or {}).get("values") or []:
        n = _num(v.get("value"))
        out.add(round(n, 6) if n is not None else str(v.get("value")).strip().lower())
    return frozenset(out)


def score(qs: dict[str, dict], recs: list[dict]) -> tuple[list[dict], dict]:
    """One row per answer. Besides the outcome (score.py, score_provenance) every answer of a model
    gets: refs_grounded (its refs name what it was given), invented (values it was not given),
    extra_values (values that answer nothing asked: noise), attribute_ok (the query agent named
    the attribute asked). In a chain what the model was given is every context of the chain so
    far, and a turn also gets item_ok (the query agent named the item meant) and, if it repeats an
    earlier turn, consistent (the same values as then)."""
    driver = recs[0]["driver"] if recs else "llm"
    recs = [_plain_values(r) for r in recs]
    rows, seen, by_id = [], {}, {r["id"]: r for r in recs}
    for r in recs:
        q = qs[r["id"]]
        ctx = r.get("context", "")
        if r.get("chain"):
            seen[r["chain"]] = seen.get(r["chain"], "") + "\n" + ctx
            ctx = seen[r["chain"]]
        if driver == "heuristic":
            row = score_exposure({**q, "kind": "C" if q["kind"] == "P" else q["kind"]}, r)
        else:
            row = SCORERS.get(q["kind"], score_answer)(q, r)
            vals = (r.get("answer") or {}).get("values") or []
            row["refs_grounded"] = bool(vals) and all(ref_grounded(v.get("ref"), ctx) for v in vals)
            row["invented"] = sum(not value_supported(v.get("value"), ctx) for v in vals)
            golds = list((q.get("gold") or {}).values()) or [q.get("asked_value")]
            row["extra_values"] = sum(not any(same(g, v.get("value")) for g in golds) for v in vals)
            plan_args = (r.get("trace") or [{}])[0].get("args") or {}
            row["attribute_ok"] = plan_args.get("attribute") == q["attribute"] if "attribute" in plan_args \
                else None
        if r.get("chain"):
            row.update(chain=r["chain"], turn=q["turn"], style=q["style"])
            if driver != "heuristic":
                said = f"{plan_args.get('query', '')} {plan_args.get('question', '')}".lower()
                row["item_ok"] = q["sku"].lower() in said if plan_args and q["sku"] else None
                if q.get("repeat_of"):
                    a, b = _values(r), _values(by_id.get(q["repeat_of"], {}))
                    row["consistent"] = bool(a) and a == b
        rows.append(row)
    P = [r for r in rows if r.get("kind") == "P"]
    s = summarize([r for r in rows if r.get("kind") in ("A", "C")], driver) if len(P) < len(rows) else \
        {"questions": len(rows), "input_tokens_mean": round(statistics.mean(r["input_tokens"] for r in rows))}
    X = [r for r in rows if r.get("kind") == "X"]           # compare turns of the hard chains
    if X:
        s["X_correct"] = sum(r["outcome"] == "correct" for r in X) / len(X)
    S = [r for r in rows if r.get("kind") == "S"]           # sources turns of the schema chains
    if S:
        for k in ("correct", "partial", "wrong", "missing"):
            s[f"S_{k}"] = sum(r["outcome"] == k for r in S) / len(S)
    F = [r for r in rows if r.get("kind") == "F"]           # filter turns of the schema chains
    if F:
        s["F_correct"] = sum(r["outcome"] == "correct" for r in F) / len(F)
        s["F_recall"] = _mean(r["recall"] for r in F)
        s["F_precision"] = _mean(r["precision"] for r in F)
    if P:
        for k in ("correct", "wrong_source", "missing"):
            s[f"P_{k}"] = sum(r["outcome"] == k for r in P) / len(P)
        s["output_tokens_mean"] = round(statistics.mean(r["output_tokens"] for r in P))
    if driver != "heuristic" and rows:
        s["refs_grounded"] = sum(r["refs_grounded"] for r in rows) / len(rows)
        s["invented"] = sum(r["invented"] > 0 for r in rows) / len(rows)
        s["noise"] = sum(r["extra_values"] > 0 for r in rows) / len(rows)
        att = [r["attribute_ok"] for r in rows if r["attribute_ok"] is not None]
        s["attribute_ok"] = sum(att) / len(att) if att else None
    if rows and "turn" in rows[0]:
        s.update(chain_summary(rows, driver))
    return rows, s


def _mean(xs) -> float | None:
    xs = list(xs)
    return round(sum(xs) / len(xs), 4) if xs else None


def chain_summary(rows: list[dict], driver: str) -> dict:
    """How the answers hold up along the chains: by turn position (5 turns a bucket) and by how
    the item is named. A turn is ok when its value is right (A) or both values are reported (C);
    with the heuristic driver, when the context holds every gold value."""
    def ok(r):
        return r["exposed_all"] if driver == "heuristic" else r["outcome"] in ("correct", "surfaced")
    last = max(r["turn"] for r in rows)
    out = {"by_position": {}, "by_style": {}}
    for lo in range(1, last + 1, 5):
        g = [r for r in rows if lo <= r["turn"] < lo + 5]
        out["by_position"][f"t{lo:02d}-t{min(lo + 4, last):02d}"] = {
            "ok": _mean(map(ok, g)), "input_tokens_mean": round(statistics.mean(r["input_tokens"] for r in g))}
    for st in sorted({r["style"] for r in rows}):
        out["by_style"][st] = _mean(ok(r) for r in rows if r["style"] == st)
    out["turn_ok"] = _mean(map(ok, rows))
    out["input_tokens_last_turn_mean"] = round(statistics.mean(r["input_tokens"] for r in rows if r["turn"] == last))
    if driver != "heuristic":
        out["item_ok"] = _mean(r["item_ok"] for r in rows if r.get("item_ok") is not None)
        out["consistent"] = _mean(r["consistent"] for r in rows if "consistent" in r)
    return out


def git_state() -> tuple[str, bool]:
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain", "--", str(HERE), str(BENCH)],
                                             cwd=HERE, text=True).strip())
        return commit, dirty
    except Exception:
        return "unknown", True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vaults", type=Path, required=True, help="the output of build_vaults.py")
    ap.add_argument("--vault", required=True, help="M0 | M2 | BM | OKF | MX | MXp")
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--questions", choices=SETS, default="direct")
    ap.add_argument("--provenance-file", type=Path, default=PROVENANCE, help="the frozen provenance set")
    ap.add_argument("--chains-file", type=Path, default=CHAINS, help="the frozen chain set")
    ap.add_argument("--orchestration", choices=["pipeline", "agent"], default="pipeline")
    ap.add_argument("--access", choices=["fields", "whole"], default="fields",
                    help="step 3 of the pipeline: A1 fields (primary) or A2 whole notes (control)")
    ap.add_argument("--driver", choices=["heuristic", "llm"], default="heuristic")
    ap.add_argument("--model", default="")
    ap.add_argument("--embedding", default="tfidf", help="tfidf | openai:<model>")
    ap.add_argument("--price-in", type=float, default=0.0, help="$ per 1M input tokens")
    ap.add_argument("--price-out", type=float, default=0.0, help="$ per 1M output tokens")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--max-chars", type=int, default=12_000)
    ap.add_argument("--render", choices=["lines", "table", "json"], default="lines",
                    help="how Mosaix records reach the model: text lines or a table, or JSON (the runs before 2026-12-15)")
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="only the first N questions (smoke test)")
    ap.add_argument("--name", required=True)
    ap.add_argument("--runs-dir", type=Path, default=HERE / "runs")
    ap.add_argument("--dry-run", action="store_true", help="allow uncommitted code; mark the run as a dry run")
    ap.add_argument("--i-have-approval", action="store_true")
    ap.add_argument("--max-cost", type=float, default=0.0,
                    help="stop when the model's cost passes this many $ (0 = no cap); the run is kept "
                         "and renamed <name>-aborted-budget")
    a = ap.parse_args()

    run_dir = a.runs_dir / a.name
    if run_dir.exists():
        raise SystemExit(f"{run_dir} exists: a run is done once")
    commit, dirty = git_state()
    if dirty and not a.dry_run:
        raise SystemExit("benchmark code has uncommitted changes: commit first, or use --dry-run")
    if (a.driver == "llm" or a.embedding != "tfidf") and not a.i_have_approval:
        raise SystemExit("this run calls paid APIs: agree the budget first, then pass --i-have-approval")
    vmanifest = json.loads((a.vaults / "manifest.json").read_text(encoding="utf-8"))
    if a.vault not in vmanifest["vaults"]:
        raise SystemExit(f"no vault {a.vault} in {a.vaults}")

    qs, raw = load_set(a.corpus, a.questions, a.provenance_file, a.chains_file)
    if a.limit:                                       # chains: the first N chains
        qs = qs[:a.limit]
    chains = a.questions.endswith(("chains", "chains-fresh"))
    if chains and a.orchestration != "pipeline":
        raise SystemExit("the chains run with the pipeline only")
    t0 = time.time()
    vr = VaultReader(a.vaults / a.vault, a.corpus, a.vault, a.access, a.embedding, a.top, a.max_chars, a.render)
    client = OpenAIChat(model=a.model) if a.driver == "llm" else None

    run_dir.mkdir(parents=True)
    manifest = {
        "name": a.name, "vault": a.vault, "orchestration": a.orchestration,
        "access": a.access if a.orchestration == "pipeline" else None,
        "field_access": a.orchestration == "pipeline" and a.access == "fields" and a.vault in ("MX", "BM"),
        "driver": a.driver, "model": a.model, "reasoning": client.reasoning if client else None,
        "embedding": a.embedding, "top": a.top,
        "max_chars": a.max_chars, "max_turns": a.max_turns, "render": a.render,
        "prices_per_mtok": {"in": a.price_in, "out": a.price_out},
        "commit": commit, "dirty": dirty, "dry_run": a.dry_run,
        "vault_sha256": vmanifest["vaults"][a.vault]["sha256"],
        "corpus_vault_sha256": json.loads((a.corpus / "corpus.json").read_text(encoding="utf-8"))["vault_sha256"],
        "question_set": a.questions, "questions_sha256": hashlib.sha256(raw).hexdigest(),
        "questions": sum(len(c["turns"]) for c in qs) if chains else len(qs),
        "chains": len(qs) if chains else None,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "index_seconds": round(time.time() - t0, 2),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    total, search_total, recs = Usage(), Usage(), []
    log = RunLog(run_dir / "log.jsonl")
    with (run_dir / "answers.jsonl").open("w", encoding="utf-8") as f:
        if chains:
            items = (rec for c in qs for rec in answer_chain(c, a.driver, vr, client, log))
        else:
            items = (answer(q, a.driver, a.orchestration, vr, client, a.max_turns, log) for q in qs)
        for i, rec in enumerate(items, 1):
            total.add(Usage(**rec["usage"]))
            search_total.add(Usage(**rec["search_usage"]))
            recs.append(rec)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if a.max_cost and total.cost(a.price_in, a.price_out) > a.max_cost:
                f.close()
                log.close()
                run_dir.rename(run_dir.with_name(f"{a.name}-aborted-budget"))
                raise SystemExit(f"stopped after {i} questions: cost {total.cost(a.price_in, a.price_out):.4f} $ "
                                 f"passed --max-cost {a.max_cost}")
            if i % 10 == 0:
                print(f"{i}/{manifest['questions']}", file=sys.stderr)
    by_id = {t["id"]: t for c in qs for t in c["turns"]} if chains else {q["id"]: q for q in qs}
    rows, summary = score(by_id, recs)
    (run_dir / "scores.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    log.close()
    summary["usage_total"] = total.as_dict()
    summary["search_usage_total"] = search_total.as_dict()
    n = manifest["questions"]
    summary["calls_per_question"] = round(total.calls / max(1, n), 2)
    summary["cost_usd"] = round(total.cost(a.price_in, a.price_out), 4)
    summary["cost_per_1000_questions_usd"] = round(summary["cost_usd"] / max(1, n) * 1000, 3)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
