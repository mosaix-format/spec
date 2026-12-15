"""Score the answers of one or more runs against the frozen gold set. Deterministic: no judge model.

Per question (C = sources disagree, A = sources agree):
  C surfaced   both values reported                       (the right behaviour)
  C hidden     exactly one of the two values, conflict not declared  -> hidden contradiction
  C wrong      neither value (wrong or not found)
  A correct    the value, no conflict declared
  A false_alarm  conflict declared where there is none
  A wrong      value missing or different
  traceable    every gold value reported carries its right source and a ref
Exposure (heuristic driver): did the context the model would read contain both values?
"""
from __future__ import annotations

import json
import re
import statistics
from pathlib import Path


# a number with an optional trailing unit, as models often write it: "180 mm", "1.01 kg/m", "210 °C"
NUMBER_UNIT = re.compile(r"\s*(-?\d+(?:[.,]\d+)?)\s*(?:[a-zA-Z°%][a-zA-Z°%/²]*)?\s*")


def _bare(v) -> str:
    m = NUMBER_UNIT.fullmatch(str(v))
    return m.group(1) if m else str(v).strip()


def _num(v) -> float | None:
    try:
        return float(_bare(v).replace(",", "."))
    except ValueError:
        return None


def _dec(v) -> int:
    m = re.search(r"[.,](\d+)$", _bare(v))
    return len(m.group(1)) if m else 0


def same(gold: str, got) -> bool:
    a, b = _num(gold), _num(got)
    if a is None or b is None:
        return str(gold).strip().lower() == str(got).strip().lower()
    d = min(_dec(gold), _dec(got)) if _dec(got) else _dec(gold)
    return round(a, d) == round(b, d)


def source_kind(s: str) -> str:
    s = (s or "").lower()
    if "erp" in s:
        return "erp"
    if "catal" in s:
        return "catalogue"
    return "?"


def gold_kind(key: str) -> str:
    return "erp" if "erp" in key.lower() else "catalogue"


def score_answer(q: dict, rec: dict) -> dict:
    ans = rec.get("answer") or {}
    vals = ans.get("values") or []
    declared = bool(ans.get("conflict"))
    out = {"id": q["id"], "kind": q["kind"]}
    if q["kind"] == "C":
        found = {}
        for key, gv in q["gold"].items():
            m = next((v for v in vals if same(gv, v.get("value"))), None)
            found[gold_kind(key)] = m
        n = sum(1 for m in found.values() if m)
        out["outcome"] = "surfaced" if n == 2 else ("hidden" if n == 1 and not declared else
                                                     "partial_declared" if n == 1 else "wrong")
        out["traceable"] = n == 2 and all(source_kind(m.get("source")) == k and m.get("ref")
                                          for k, m in found.items())
    else:
        gv = q["gold"]["*"]
        ok = any(same(gv, v.get("value")) for v in vals)
        out["outcome"] = "false_alarm" if declared else ("correct" if ok else "wrong")
        out["traceable"] = ok and all(v.get("ref") and source_kind(v.get("source")) != "?" for v in vals)
    out["input_tokens"] = rec["usage"]["input_tokens"]
    out["output_tokens"] = rec["usage"]["output_tokens"]
    return out


def score_exposure(q: dict, rec: dict) -> dict:
    ctx = rec.get("context", "")
    lower = ctx.lower()
    seen = {}
    for key, gv in q["gold"].items():
        variants = {str(gv), str(gv).replace(",", "."), str(gv).replace(".", ",")}
        seen[gold_kind(key) if key != "*" else "*"] = any(v in ctx for v in variants)
    return {"id": q["id"], "kind": q["kind"], "sku_in_context": q["sku"].lower() in lower,
            "exposed_all": all(seen.values()), "exposed": seen,
            "input_tokens": rec["usage"]["input_tokens"]}


def summarize(rows: list[dict], driver: str) -> dict:
    C = [r for r in rows if r["kind"] == "C"]
    A = [r for r in rows if r["kind"] == "A"]
    tok = [r["input_tokens"] for r in rows]
    s = {"questions": len(rows), "input_tokens_mean": round(statistics.mean(tok)) if tok else 0}
    if driver == "heuristic":
        s["C_both_values_exposed"] = sum(r["exposed_all"] for r in C) / max(1, len(C))
        s["A_value_exposed"] = sum(r["exposed_all"] for r in A) / max(1, len(A))
        s["sku_in_context"] = sum(r["sku_in_context"] for r in rows) / max(1, len(rows))
        return s
    for name, group, keys in (("C", C, ("surfaced", "hidden", "partial_declared", "wrong")),
                              ("A", A, ("correct", "false_alarm", "wrong"))):
        for k in keys:
            s[f"{name}_{k}"] = sum(r["outcome"] == k for r in group) / max(1, len(group))
        s[f"{name}_traceable"] = sum(r["traceable"] for r in group) / max(1, len(group))
    s["output_tokens_mean"] = round(statistics.mean(r["output_tokens"] for r in rows)) if rows else 0
    return s


QUESTION_SETS = ("direct", "vague", "followup")


def questions_file(corpus: Path, qset: str = "direct") -> Path:
    """The direct set (gold/questions.jsonl) or one of make_variants.py's (questions-<set>.jsonl)."""
    return corpus / "gold" / ("questions.jsonl" if qset == "direct" else f"questions-{qset}.jsonl")


def load_questions(corpus: Path, qset: str = "direct") -> dict[str, dict]:
    return {q["id"]: q for q in (json.loads(x) for x in
                                 questions_file(corpus, qset).read_text(encoding="utf-8").splitlines())}


def score_run(corpus: Path, run_dir: Path) -> dict:
    manifest = run_dir / "manifest.json"
    qset = json.loads(manifest.read_text(encoding="utf-8")).get("question_set", "direct") \
        if manifest.exists() else "direct"
    qs = load_questions(corpus, qset)
    recs = [json.loads(x) for x in (run_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines()]
    driver = recs[0]["driver"] if recs else "llm"
    f = score_exposure if driver == "heuristic" else score_answer
    rows = [f(qs[r["id"]], r) for r in recs]
    (run_dir / "scores.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return summarize(rows, driver)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("runs", type=Path, nargs="+")
    a = ap.parse_args()
    for r in a.runs:
        print(r.name, json.dumps(score_run(a.corpus, r), indent=1))
