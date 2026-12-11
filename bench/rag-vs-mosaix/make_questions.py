"""Freeze the question set from the gold set (once, before any run).

- C (conflict): one question per SKU whose sources disagree, on one of the attributes in conflict.
  The right behaviour is to report both values with their source.
- A (agreement): one question per SKU (different SKUs) on a value both sources print the same way.
  The right behaviour is one value, no conflict claimed.

The order is shuffled with a fixed seed so that the two kinds are mixed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--conflicts", type=int, default=60)
    ap.add_argument("--agreements", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20261207)
    args = ap.parse_args()
    rnd = random.Random(args.seed)
    gold = args.corpus / "gold"
    out = gold / "questions.jsonl"
    if out.exists():
        raise SystemExit(f"{out} exists: the question set is frozen. Delete it only with a new protocol version.")
    conflicts = [json.loads(x) for x in (gold / "conflicts.jsonl").read_text(encoding="utf-8").splitlines()]
    agreements = [json.loads(x) for x in (gold / "agreements.jsonl").read_text(encoding="utf-8").splitlines()]

    by_sku: dict[str, list[dict]] = {}
    for c in conflicts:
        if not c["unique_name"]:
            continue
        by_sku.setdefault(c["sku"], []).append(c)
    skus = sorted(by_sku)
    rnd.shuffle(skus)
    qs = []
    for sku in skus[:args.conflicts]:
        c = rnd.choice(sorted(by_sku[sku], key=lambda r: r["attribute"]))
        qs.append({"kind": "C", "sku": sku, "attribute": c["attribute"], "gold": c["values"],
                   "family": c["family"], "catalogue_pages": c["catalogue_pages"], "note": c["note"]})
    a_by_sku: dict[str, list[dict]] = {}
    for a in agreements:
        if a["unique_name"] and a["sku"] not in by_sku:
            a_by_sku.setdefault(a["sku"], []).append(a)
    a_skus = sorted(a_by_sku)
    rnd.shuffle(a_skus)
    for sku in a_skus[:args.agreements]:
        a = rnd.choice(sorted(a_by_sku[sku], key=lambda r: r["attribute"]))
        qs.append({"kind": "A", "sku": sku, "attribute": a["attribute"], "gold": {"*": a["value"]},
                   "family": a["family"], "catalogue_pages": a["catalogue_pages"], "note": a["note"]})
    rnd.shuffle(qs)
    lines = []
    for i, q in enumerate(qs, 1):
        q = {"id": f"q{i:03d}", **q,
             "question": f"What is the {q['attribute']} of the item {q['sku']}?"}
        lines.append(json.dumps(q, ensure_ascii=False))
    text = "\n".join(lines) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")      # same bytes, same hash, on every OS
    print(f"{len(qs)} questions ({sum(1 for q in qs if q['kind'] == 'C')} C, "
          f"{sum(1 for q in qs if q['kind'] == 'A')} A), sha256 {hashlib.sha256(text.encode()).hexdigest()[:16]}")


if __name__ == "__main__":
    main()
