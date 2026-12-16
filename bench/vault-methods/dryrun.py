"""Zero-cost check (PROTOCOL.md, section 5): does the context reach the model with both values?

For every vault built by build_vaults.py and every question set, run the pipeline's retrieval
without a model. The query is the question, or, for `followup`, the person's turns joined (the
stand-in the heuristic driver of rag-vs-mosaix uses in place of the query agent). The search runs
over the whole knowledge notes (`notes/`, `catalogue_pdf/`) of the vault, the first `top` notes
go into the context whole (at most `max_chars` each), and `score.score_exposure` checks whether
the gold values appear in it.

No network: the embedding is TF-IDF. The paid runs use the protocol's embedding; this check only
says whether a vault *can* put both values in front of the model.

Usage:
  python dryrun.py --vaults vaults-synth --corpus ../rag-vs-mosaix/corpus-synth --out dryrun-synth
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))

from llm import estimate_tokens  # noqa: E402
from rag import RagIndex  # noqa: E402
from score import load_questions, score_exposure  # noqa: E402

sys.path.insert(0, str(HERE))
from vaultread import FieldAccess, attribute_of, query_of, vault_notes  # noqa: E402

SETS = ("direct", "vague", "followup")
ACCESS = ("whole", "fields")


def run(vault: Path, corpus: Path, sets, top: int, max_chars: int, access: str = "whole") -> dict:
    notes = vault_notes(vault)
    index = RagIndex(corpus, "tfidf", chunks=notes)
    reader = FieldAccess(vault, vault.name if access == "fields" else "whole")
    out = {"notes_searched": len(notes), "access": access,
           "field_access": access == "fields" and vault.name in ("MX", "BM")}
    for qset in sets:
        rows, kinds = [], Counter()
        for q in load_questions(corpus, qset).values():
            hits, _ = index.search(query_of(q), top)
            for h in hits:
                kinds[h["id"].split("/")[0] if not h["id"].startswith("notes/") else h["id"].split("/")[1]] += 1
            ctx = reader.slice(hits, attribute_of(q["question"]), max_chars)
            rows.append(score_exposure(q, {"context": ctx, "usage": {"input_tokens": estimate_tokens(ctx)}}))
        C = [r for r in rows if r["kind"] == "C"]
        A = [r for r in rows if r["kind"] == "A"]
        out[qset] = {
            "C_both_values_exposed": round(sum(r["exposed_all"] for r in C) / max(1, len(C)), 3),
            "A_value_exposed": round(sum(r["exposed_all"] for r in A) / max(1, len(A)), 3),
            "sku_in_context": round(sum(r["sku_in_context"] for r in rows) / max(1, len(rows)), 3),
            "context_tokens_mean": round(statistics.mean(r["input_tokens"] for r in rows)),
            "hits_by_folder": dict(kinds.most_common()),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vaults", type=Path, required=True)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sets", nargs="*", default=list(SETS), choices=SETS)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--max-chars", type=int, default=12_000)
    ap.add_argument("--access", nargs="*", default=list(ACCESS), choices=ACCESS)
    a = ap.parse_args()
    manifest = json.loads((a.vaults / "manifest.json").read_text(encoding="utf-8"))
    res = {"vaults_manifest": {v: m["sha256"] for v, m in manifest["vaults"].items()},
           "top": a.top, "max_chars": a.max_chars, "embedding": "tfidf", "results": {}}
    for acc in a.access:
        for v in manifest["vaults"]:
            r = run(a.vaults / v, a.corpus, a.sets, a.top, a.max_chars, acc)
            res["results"][f"{v}/{acc}"] = r
            print(f"{v:4} {acc:6}", "  ".join(
                f"{s}: C {r[s]['C_both_values_exposed']:.0%} A {r[s]['A_value_exposed']:.0%} "
                f"tok {r[s]['context_tokens_mean']}" for s in a.sets))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "exposure.json").write_text(json.dumps(res, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
