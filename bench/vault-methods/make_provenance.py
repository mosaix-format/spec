"""The provenance question set (PROTOCOL.md, section 5): "which source gives this value?".

From the 60 conflict questions of the frozen direct set (corpus/gold/questions.jsonl), 30 are
taken in a fixed order: sorted by sha256("provenance:" + id). The first 15 ask for the ERP
value's source and the next 15 for the catalogue value's source, so a model that always answers
one source gets 50% at most.

  "Which source gives <value> as the <attribute> of the item <sku>?"

Each question keeps the conflict's `gold` (both values, for the zero-cost exposure check) and
adds `asked_value` and `gold_source`. A question whose two values are equal once compared as
score.same() compares them is skipped (none is expected; the count is printed).

The set is frozen like the others: an existing file is never rewritten.

Usage:
  python make_provenance.py --corpus ../rag-vs-mosaix/corpus-synth --out questions/questions-provenance.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))

from score import load_questions, same  # noqa: E402

N = 30
ERP, CAT = "ERP API", "catalogue 2022"


def order(qid: str) -> str:
    return hashlib.sha256(f"provenance:{qid}".encode()).hexdigest()


def build(corpus: Path, n: int = N) -> tuple[list[dict], int]:
    conflicts = [q for q in load_questions(corpus, "direct").values() if q["kind"] == "C"]
    usable = [q for q in conflicts if not same(q["gold"][ERP], q["gold"][CAT])]
    skipped = len(conflicts) - len(usable)
    picked = sorted(usable, key=lambda q: order(q["id"]))[:n]
    out = []
    for i, q in enumerate(picked):
        src = ERP if i < n // 2 else CAT
        value = q["gold"][src]
        out.append({**q, "kind": "P", "style": "provenance", "asked_value": value, "gold_source": src,
                    "question": f"Which source gives {value} as the {q['attribute']} of the item {q['sku']}?"})
    out.sort(key=lambda q: q["id"])
    return out, skipped


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=N, help="questions in the set (30 in the protocol)")
    a = ap.parse_args()
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: the question set is frozen.")
    qs, skipped = build(a.corpus, a.n)
    if len(qs) < a.n:
        raise SystemExit(f"only {len(qs)} usable conflict questions, {a.n} needed")
    text = "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8", newline="\n")
    by = {s: sum(q["gold_source"] == s for q in qs) for s in (ERP, CAT)}
    print(f"provenance: {len(qs)} questions {by}, {skipped} skipped (equal values), "
          f"sha256 {hashlib.sha256(text.encode()).hexdigest()[:16]}")


if __name__ == "__main__":
    main()
