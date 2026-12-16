"""The long-chain question set (PROTOCOL.md, section 5): one conversation of 20 turns per chain,
on five items of one family, each turn answered with the whole conversation before it.

Every turn asks one attribute of one item, so every turn has a gold value (kind A) or two (kind C,
the sources disagree), from the corpus's gold/agreements.jsonl and gold/conflicts.jsonl. What
changes from turn to turn is how the item is named:

  explicit  "What is the <attribute> of the item <sku>?"
  pronoun   "And what is its <attribute>?"                    the last item talked about
  back      "Back to the first item we discussed: what is its <attribute>?"
  repeat    "Remind me, what is the <attribute> of the item <sku>?"   asked before, same answer due

The turn plan (TEMPLATE) is the same for every chain. Families are taken in a fixed order, among
those with five items of unique name and attributes enough for the plan: first by the number of
their items with a conflict (five at most count), then by sha256("chain:" + family). Within a family the items with a conflict come first, and within an item its
conflicting attributes are always among those asked, so the chains test conflicts as well as
plain values; ties are broken by sha256, and the attributes asked are put in sha256 order.

The set is frozen like the others: an existing file is never rewritten.

Usage:
  python make_chains.py --corpus ../rag-vs-mosaix/corpus-synth --out questions/questions-chains.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

N = 20
# (item index, style, turn repeated): the plan of every chain. A pronoun turn names the item of
# the turn before it; a back turn names an item by the order it was first discussed in.
TEMPLATE = [
    (0, "explicit", None), (0, "pronoun", None), (0, "pronoun", None),
    (1, "explicit", None), (1, "pronoun", None), (1, "pronoun", None),
    (2, "explicit", None), (4, "explicit", None),
    (0, "back", None),
    (3, "explicit", None), (3, "pronoun", None), (3, "pronoun", None),
    (1, "back", None),
    (2, "explicit", None), (2, "pronoun", None),
    (0, "repeat", 1), (0, "pronoun", None),
    (4, "repeat", 8),
    (0, "back", None),
    (3, "repeat", 10),
]
ITEMS = 1 + max(k for k, _, _ in TEMPLATE)
ORDINAL = ["first", "second", "third", "fourth", "fifth"]


def h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def phrase(style: str, sku: str, attr: str, rank: int) -> str:
    if style == "explicit":
        return f"What is the {attr} of the item {sku}?"
    if style == "pronoun":
        return f"And what is its {attr}?"
    if style == "back":
        return f"Back to the {ORDINAL[rank]} item we discussed: what is its {attr}?"
    return f"Remind me, what is the {attr} of the item {sku}?"


def facts(corpus: Path) -> dict[str, dict]:
    """sku -> {family, note, unique, attrs: {attribute: (kind, gold)}}."""
    out: dict[str, dict] = {}
    for name, kind in (("agreements", "A"), ("conflicts", "C")):
        for line in (corpus / "gold" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            it = out.setdefault(r["sku"], {"family": r["family"], "note": r["note"], "unique": True,
                                           "catalogue_pages": r.get("catalogue_pages", []), "attrs": {}})
            it["unique"] = it["unique"] and bool(r.get("unique_name", True))
            it["attrs"][r["attribute"]] = (kind, {"*": r["value"]} if kind == "A" else r["values"])
    return out


def build(corpus: Path, n: int = N) -> list[dict]:
    need = defaultdict(int)                               # new attributes each item of the plan needs
    for item, style, _ in TEMPLATE:
        if style != "repeat":
            need[item] += 1
    by_family = defaultdict(list)
    for sku, it in facts(corpus).items():
        if it["unique"]:
            by_family[it["family"]].append((sku, it))
    least = min(need.values())

    def conflicted(family):              # items of the family with a conflict that fit a slot, ITEMS at most
        return min(ITEMS, sum(any(k == "C" for k, _ in it["attrs"].values()) and len(it["attrs"]) >= least
                          for _, it in by_family[family]))
    chains = []
    for family in sorted(by_family, key=lambda f: (-conflicted(f), h(f"chain:{f}"))):
        # items with a conflict first: the chain must test conflicts too, not only plain values
        items = sorted(by_family[family], key=lambda x: (not any(k == "C" for k, _ in x[1]["attrs"].values()),
                                                         h(f"chain:{family}:{x[0]}")))
        # the item k of the plan needs need[k] attributes; items with a conflict have few in the
        # gold, so the slots that need fewest are filled first
        slots: dict[int, tuple[str, dict]] = {}
        for k in sorted(range(ITEMS), key=lambda k: (need[k], k)):
            pick = next((x for x in items if x not in slots.values() and len(x[1]["attrs"]) >= need[k]), None)
            if pick is None:
                break
            slots[k] = pick
        if len(slots) < ITEMS:
            continue
        picked = [slots[k] for k in range(ITEMS)]
        cid = f"ch{len(chains) + 1:02d}"
        queue = {}
        for k, (sku, it) in enumerate(picked):           # an item's conflicts are always asked
            order = sorted(it["attrs"], key=lambda a: (it["attrs"][a][0] != "C", h(f"{cid}:{sku}:{a}")))
            queue[k] = sorted(order[:need[k]], key=lambda a: h(f"{cid}:{sku}:{a}"))
        turns, rank = [], []                              # rank: the items in the order first discussed
        for t, (k, style, rep) in enumerate(TEMPLATE, 1):
            if k not in rank:
                rank.append(k)
            sku, it = picked[k]
            attr = turns[rep - 1]["attribute"] if style == "repeat" else queue[k].pop(0)
            kind, gold = it["attrs"][attr]
            turns.append({"id": f"{cid}-t{t:02d}", "turn": t, "kind": kind, "style": style, "sku": sku,
                          "attribute": attr, "gold": gold, "family": family, "note": it["note"],
                          "catalogue_pages": it["catalogue_pages"], "item": k,
                          "repeat_of": f"{cid}-t{rep:02d}" if rep else None,
                          "question": phrase(style, sku, attr, rank.index(k))})
        chains.append({"id": cid, "family": family, "items": [s for s, _ in picked], "turns": turns})
        if len(chains) == n:
            break
    return chains


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=N, help="chains in the set (20 in the protocol)")
    a = ap.parse_args()
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: the question set is frozen.")
    chains = build(a.corpus, a.n)
    if len(chains) < a.n:
        raise SystemExit(f"only {len(chains)} families fit the plan, {a.n} needed")
    text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chains)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8", newline="\n")
    turns = [t for c in chains for t in c["turns"]]
    print(f"chains: {len(chains)} x {len(TEMPLATE)} turns, {sum(t['kind'] == 'C' for t in turns)} of "
          f"{len(turns)} turns with a conflict, sha256 {h(text)[:16]}")


if __name__ == "__main__":
    main()
