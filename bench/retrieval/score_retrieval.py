"""Scoring of the retrieval test: hit@3 and nDCG@5 per question type and per method.

Pure functions on plain data, no private input needed to run them:

  questions  {qid: {"set": "product" | "overview", ...}}
  rankings   {method: {qid: [note id, ...]}}        best first, at least 5 per question
  labels     {qid: {note id: grade}}                2 answers, 1 related, 0 does not answer
  targets    {qid: [name or path fragment, ...]}    optional: the hand targets written with the
                                                 questions, before any run (no pooling)

A note in the top 3 that has no label counts as not answering (grade 0) and is reported in
`unjudged_top3`: when that number is not zero the method's hit@3 is a lower bound.

Usage (on the private run folder written by run_private.py):
  python score_retrieval.py <run folder>            -> <run folder>/results.json (aggregates only)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

K_HIT = 3
K_NDCG = 5


def hit_at(top: list[str], grades: dict[str, int], k: int = K_HIT) -> bool:
    """At least one note graded 2 (answers) among the first k."""
    return any(grades.get(n, 0) == 2 for n in top[:k])


def ndcg_at(top: list[str], grades: dict[str, int], k: int = K_NDCG) -> float:
    """nDCG with gains 2^grade - 1; the ideal order is the best k labels of the question."""
    dcg = sum((2 ** grades.get(n, 0) - 1) / math.log2(r + 2) for r, n in enumerate(top[:k]))
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2 ** g - 1) / math.log2(r + 2) for r, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def hit_target(top: list[str], targets: list[str], k: int = K_HIT) -> bool:
    """A hand target matches a note: a fragment with "/" is a path fragment, otherwise part of the file name."""
    def match(note: str) -> bool:
        x = note.lower()
        stem = Path(x).stem
        return any((t in x) if "/" in t else (t in stem) for t in targets)
    return any(match(n) for n in top[:k])


def score(questions: dict, rankings: dict, labels: dict, targets: dict | None = None) -> dict:
    """Aggregates per method and per question set: counts, hit@3, nDCG@5, unjudged notes in the top 3."""
    out: dict = {}
    sets = sorted({q["set"] for q in questions.values()})
    for method, ranked in rankings.items():
        per_set = {}
        for s in sets + ["all"]:
            qids = [q for q, v in questions.items() if s == "all" or v["set"] == s]
            hits = nd = unjudged = thits = 0
            for q in qids:
                top = ranked.get(q, [])
                g = labels.get(q, {})
                hits += hit_at(top, g)
                nd += ndcg_at(top, g)
                unjudged += sum(n not in g for n in top[:K_HIT])
                thits += hit_target(top, (targets or {}).get(q, []))
            n = len(qids)
            per_set[s] = {"questions": n, "hit3": hits, "hit3_rate": round(hits / n, 4) if n else None,
                          "ndcg5": round(nd / n, 4) if n else None, "unjudged_top3": unjudged}
            if targets is not None:
                per_set[s]["hit3_targets"] = thits
                per_set[s]["hit3_targets_rate"] = round(thits / n, 4) if n else None
        out[method] = per_set
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    run = Path(argv[1])
    read = lambda name: json.loads((run / name).read_text(encoding="utf-8"))  # noqa: E731
    questions, rankings, labels = read("questions.json"), read("rankings.json"), read("labels.json")
    targets = read("targets.json") if (run / "targets.json").exists() else None
    results = {"run": read("run.json"), "metrics": score(questions, rankings, labels, targets)}
    (run / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for method, per_set in results["metrics"].items():
        print(method, {s: f"{v['hit3']}/{v['questions']} ({v['hit3_rate']:.0%}), nDCG {v['ndcg5']:.2f}, "
                          f"unjudged {v['unjudged_top3']}, targets {v.get('hit3_targets')}" for s, v in per_set.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
