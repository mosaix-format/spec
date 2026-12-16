"""The hard chain set (PROTOCOL.md, section 5): chains of 60 turns in three blocks of 20, each
block on five items of another family, answered as one conversation. Besides the turns of
make_chains.py it asks:

  compare     "Of <a>, <b> and <c>, which has the highest <attribute>?"   gold: the item's name
              (only attributes where the items agree across sources and the values differ)
  provenance  "Which source gives <value> as the <attribute> of the item <sku>?"   gold: the source
  back        across blocks too: in block 3, "the first item we discussed" is turn 1's item,
              40 turns earlier

The set is frozen like the others: an existing file is never rewritten.

Usage:
  python make_hard_chains.py --corpus ../rag-vs-mosaix/corpus-synth --out questions/questions-hard-chains.jsonl

Wording changed on 2026-12-16: comparison and filter turns ask for the item's name, not its
code; in the vault `code` is the ERP code and `name` the item's name. The frozen sets keep
the old wording ("Give its code"), so this script no longer rebuilds them byte for byte.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from make_chains import ORDINAL, facts, h, phrase

BLOCK = [  # (item, style, arg): arg is the turn repeated (block-relative) or the items compared
    (0, "explicit", None), (0, "pronoun", None), (0, "pronoun", None),
    (1, "explicit", None), (1, "pronoun", None), (None, "compare", (0, 1)),
    (2, "explicit", None), (4, "explicit", None),
    ("first", "back", None),
    (3, "explicit", None), (3, "pronoun", None), (4, "provenance", None),
    ("second", "back", None),
    (2, "explicit", None), (2, "pronoun", None),
    (0, "repeat", 1), (None, "compare", (1, 2, 3)),
    (4, "repeat", 8),
    ("first", "back", None),
    (3, "repeat", 10),
]
ITEMS = 5
NEED = {0: 4, 1: 3, 2: 3, 3: 3, 4: 1}            # new attributes each slot needs, with spares for "back"


def compare_attr(items: list[tuple[str, dict]], cid: str) -> tuple[str, str] | None:
    """An attribute every compared item has, agreed across sources, numeric, with one highest."""
    common = set.intersection(*(set(a for a, (k, _) in it["attrs"].items() if k == "A") for _, it in items))
    for attr in sorted(common, key=lambda a: h(f"{cid}:cmp:{a}")):
        vals = [(float(it["attrs"][attr][1]["*"]), sku) for sku, it in items]
        top = max(v for v, _ in vals)
        if sum(v == top for v, _ in vals) == 1:
            return attr, next(s for v, s in vals if v == top)
    return None


def build(corpus: Path, n: int, blocks: int = 3) -> list[dict]:
    by_family: dict[str, list] = {}
    for sku, it in facts(corpus).items():
        if it["unique"]:
            by_family.setdefault(it["family"], []).append((sku, it))

    def pick(family):
        items = sorted(by_family[family], key=lambda x: (not any(k == "C" for k, _ in x[1]["attrs"].values()),
                                                         h(f"hard:{family}:{x[0]}")))
        slots = {}
        for k in sorted(range(ITEMS), key=lambda k: (NEED[k], k)):
            need_c = k == 4                                  # the provenance item needs a conflict
            got = next((x for x in items if x not in slots.values() and len(x[1]["attrs"]) >= NEED[k] and
                        (not need_c or any(kk == "C" for kk, _ in x[1]["attrs"].values()))), None)
            if got is None:
                return None
            slots[k] = got
        return [slots[k] for k in range(ITEMS)]

    fams = [f for f in sorted(by_family, key=lambda f: h(f"hard:{f}")) if pick(f)]
    chains = []
    for c in range(n):
        if len(fams) < (c + 1) * blocks:
            break
        cid = f"hc{c + 1:02d}"
        turns, rank = [], []                                 # rank: (block, item) in order first discussed
        for b in range(blocks):
            family = fams[c * blocks + b]
            picked = pick(family)
            queue = {}
            for k, (sku, it) in enumerate(picked):
                order = sorted(it["attrs"], key=lambda a: (it["attrs"][a][0] != "C", h(f"{cid}:{sku}:{a}")))
                queue[k] = sorted(order[:NEED[k]], key=lambda a: h(f"{cid}:{sku}:{a}"))
            base = b * len(BLOCK)
            last_item = None
            for j, (k, style, arg) in enumerate(BLOCK):
                t = base + j + 1
                q = {"id": f"{cid}-t{t:02d}", "turn": t, "style": style, "family": family, "repeat_of": None}
                if style == "compare":
                    items = [picked[i] for i in arg]
                    got = compare_attr(items, f"{cid}-{t}")
                    if got is None:                          # no attribute fits: ask the last item instead
                        k, style = last_item, "pronoun"
                        q["style"] = style
                    else:
                        attr, top = got
                        names = [s for s, _ in items]
                        q.update(kind="X", sku=top, attribute=attr, gold={"*": top}, compared=names,
                                 question=f"Of {', '.join(names[:-1])} and {names[-1]}, which item has the "
                                          f"highest {attr}? Give its name as the value.")
                        turns.append(q)
                        continue
                if style == "back":
                    which = 0 if k == "first" else 1
                    bb, k = rank[which]
                    if bb != b:                              # an item of an earlier block
                        src = next(x for x in turns if x["sku"] == rank_sku[which])
                        sku, it = src["sku"], facts_cache[src["sku"]]
                        left = [a for a in it["attrs"] if a not in asked[sku]] or list(it["attrs"])
                        attr = sorted(left, key=lambda a: h(f"{cid}:{t}:{a}"))[0]
                        kind, gold = it["attrs"][attr]
                        asked[sku].add(attr)
                        q.update(kind=kind, sku=sku, attribute=attr, gold=gold, item=which,
                                 question=phrase("back", sku, attr, which))
                        turns.append(q)
                        last_item = None
                        continue
                sku, it = picked[k]
                if style == "provenance":
                    attr = next(a for a, (kk, _) in it["attrs"].items() if kk == "C")
                    gold = it["attrs"][attr][1]
                    src = sorted(gold, key=lambda s: h(f"{cid}:{t}:{s}"))[0]
                    q.update(kind="P", sku=sku, attribute=attr, gold=gold, asked_value=gold[src], gold_source=src,
                             question=f"Which source gives {gold[src]} as the {attr} of the item {sku}?")
                    turns.append(q)
                    last_item = k
                    continue
                if style == "repeat":
                    first = turns[base + arg - 1]
                    attr = first["attribute"]
                    q["repeat_of"] = first["id"]
                else:
                    if style == "pronoun" and last_item is not None and last_item != k:
                        k = last_item                        # "its" always names the item of the turn before
                        sku, it = picked[k]
                    left = [a for a in it["attrs"] if a not in asked.get(sku, set())] or list(it["attrs"])
                    attr = queue[k].pop(0) if queue[k] else sorted(left, key=lambda a: h(f"{cid}:{t}:{a}"))[0]
                kind, gold = it["attrs"][attr]
                if (b, k) not in rank:
                    rank.append((b, k))
                    rank_sku.append(sku)
                asked.setdefault(sku, set()).add(attr)
                q.update(kind=kind, sku=sku, attribute=attr, gold=gold, item=k,
                         question=phrase(style, sku, attr, rank.index((b, k))))
                turns.append(q)
                last_item = k
        chains.append({"id": cid, "families": fams[c * blocks:(c + 1) * blocks], "turns": turns})
        rank_sku.clear()
        asked.clear()
    return chains


facts_cache: dict = {}
rank_sku: list = []
asked: dict = {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=8)
    a = ap.parse_args()
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: the question set is frozen.")
    facts_cache.update(facts(a.corpus))
    chains = build(a.corpus, a.n)
    if len(chains) < a.n:
        raise SystemExit(f"only {len(chains)} chains fit, {a.n} needed")
    text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chains)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8", newline="\n")
    turns = [t for c in chains for t in c["turns"]]
    kinds = {k: sum(t["kind"] == k for t in turns) for k in ("A", "C", "X", "P")}
    print(f"hard chains: {len(chains)} x {len(turns) // len(chains)} turns, kinds {kinds}, "
          f"sha256 {h(text)[:16]}")


if __name__ == "__main__":
    main()
