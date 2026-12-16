"""Two more ways of asking the frozen questions: the same ids, items, attributes and gold.

- vague (gold/questions-vague.jsonl): the item is described, not named.
  "What is the <attribute> of the <family> item in size <size>, <packaging>?"
  Kept only when family, size and packaging identify one item of the ERP records; the others
  are left out (their count is printed), so every vague question still has one right item.
- followup (gold/questions-followup.jsonl): the last turn of a conversation. The person first
  asked what the item is, the assistant described it (family and description from its ERP
  record, no attribute value), and the scored question does not name it:
  "And what is its <attribute>?"
  `history` holds the two earlier turns; every arm sends them to its model (agents.answer).

Both measure what the direct set cannot: a question that does not carry the item's name, as in
a real chat. Frozen like the direct set: an existing file is never rewritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def erp_items(corpus: Path) -> dict[str, dict]:
    """ERP item records by name, with the family's display name."""
    fam = {}
    for p in (corpus / "raw" / "erp_api" / "family").glob("*.json"):
        r = json.loads(p.read_text(encoding="utf-8"))
        fam[r["fields"]["code"]] = r["name"]
    items = {}
    for p in (corpus / "raw" / "erp_api" / "item").glob("*.json"):
        r = json.loads(p.read_text(encoding="utf-8"))
        f = r["fields"]
        items[r["name"]] = {"family": fam.get(f.get("family"), f.get("family", "")),
                            "size": f.get("size", ""), "packaging": f.get("packaging", ""),
                            "description": r.get("description", "")}
    return items


def write(out: Path, qs: list[dict]) -> str:
    if out.exists():
        raise SystemExit(f"{out} exists: the question set is frozen.")
    text = "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs)
    out.write_text(text, encoding="utf-8", newline="\n")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, required=True)
    a = ap.parse_args()
    gold = a.corpus / "gold"
    base = [json.loads(x) for x in (gold / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    items = erp_items(a.corpus)
    key = lambda it: (it["family"].lower(), it["size"].lower(), it["packaging"].lower())
    seen = Counter(key(it) for it in items.values())

    vague, dropped = [], 0
    for q in base:
        it = items[q["sku"]]
        if seen[key(it)] != 1:
            dropped += 1
            continue
        vague.append({**q, "style": "vague",
                      "question": f"What is the {q['attribute']} of the {it['family']} item in size "
                                  f"{it['size']}, {it['packaging']}?"})
    h = write(gold / "questions-vague.jsonl", vague)
    print(f"vague: {len(vague)} questions ({sum(q['kind'] == 'C' for q in vague)} C), "
          f"{dropped} left out (not one item), sha256 {h}")

    followup = []
    for q in base:
        it = items[q["sku"]]
        followup.append({**q, "style": "followup", "history": [
            {"role": "user", "content": f"What can you tell me about {q['sku']}?"},
            {"role": "assistant", "content": f"{q['sku']} belongs to the {it['family']} family. "
                                             f"{it['description']}"}],
            "question": f"And what is its {q['attribute']}?"})
    h = write(gold / "questions-followup.jsonl", followup)
    print(f"followup: {len(followup)} questions, sha256 {h}")


if __name__ == "__main__":
    main()
