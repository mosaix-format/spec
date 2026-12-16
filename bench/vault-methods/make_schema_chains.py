"""The schema chain set (PROTOCOL.md, section 5): chains of 40 turns in two blocks of 20, each
block on five items of another family, answered as one conversation. Besides the turns of
make_hard_chains.py it asks what only metadata answers:

  sources  "Which sources give <value> as the <attribute> of the item <sku>? Name every source
           that gives it."   An attribute where the sources agree. gold: ERP API, and the
           catalogue 2022 too when the catalogue prints the item.
  filter   "Which items of the <family> family have a <attribute> above <n>? Give the name of
           each one as a value."   gold: every such item of the family, items whose name is not
           unique included. Only attributes that every item of the family has, with no
           conflict between sources, with four values at least; n splits the items, two at least on each side.
           The items are those of the ERP API records (the gold files hold only what the
           catalogue prints too). The family has six items at least, more than one search
           finds (top 5).
           A block's filters ask a family of their own, never one of the blocks' families.

The set is frozen like the others: an existing file is never rewritten.

Usage:
  python make_schema_chains.py --corpus ../rag-vs-mosaix/corpus-synth --out questions/questions-schema-chains.jsonl
  python make_schema_chains.py --corpus ... --fresh fresh-1 --out questions/questions-schema-chains-fresh.jsonl

--fresh draws a new set with the same design, for a repetition on questions not seen before;
in it the second sources turn of each block asks an item the catalogue does not print (no row
for its size in the family's table of raw/catalogue-2022.md), so "both sources" is right for
half of the sources turns and wrong for the other half. Every sources gold of a fresh set is
checked against the raw sources.

Wording changed on 2026-12-16: comparison and filter turns ask for the item's name, not its
code; in the vault `code` is the ERP code and `name` the item's name. The frozen sets keep
the old wording ("Give its code"), so this script no longer rebuilds them byte for byte.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from make_chains import facts, h, phrase
from make_hard_chains import compare_attr

BLOCK = [  # (item, style, arg): arg is the turn repeated (block-relative, 1-based) or the items compared
    (0, "explicit", None), (0, "pronoun", None), (0, "sources", None),
    (1, "explicit", None), (1, "pronoun", None), (None, "compare", (0, 1)),
    (None, "filter", 0),
    (2, "explicit", None), (4, "explicit", None),
    ("first", "back", None),
    (3, "explicit", None), (3, "sources", None), (4, "provenance", None),
    ("second", "back", None),
    (2, "explicit", None), (2, "pronoun", None),
    (0, "repeat", 1), (None, "filter", 1),
    (4, "repeat", 9), (3, "repeat", 11),
]
ITEMS = 5
NEED = {0: 4, 1: 3, 2: 3, 3: 3, 4: 1}
SOURCES = ("ERP API", "catalogue 2022")


def erp_families(corpus: Path) -> dict[str, dict[str, dict]]:
    """family name -> {item name: the ERP attributes of each record with that name}, every item of
    the ERP API records (a name can have two records). The gold files hold only what the
    catalogue prints too, so a filter's gold comes from here."""
    raw = corpus / "raw" / "erp_api"
    names = {}
    for f in sorted((raw / "family").glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        names[r["fields"]["code"]] = r["name"]
    out: dict[str, dict[str, list]] = {}
    for f in sorted((raw / "item").glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        fam = names.get(r["fields"].get("family"))
        if fam:
            out.setdefault(fam, {}).setdefault(r["name"], []).append(r["attributes"])
            erp_size[r["name"]] = r["fields"].get("size", "")
    return out


def filters(family: str) -> list[tuple[str, str, list[str]]]:
    """(attribute, n, items above n) for each attribute that fits a filter turn, in a fixed order:
    every ERP record of the family has it, the records of one name give the same value, and no item
    has a conflict on it (gold/conflicts.jsonl)."""
    items = erp_cache.get(family, {})
    if len(items) < 6:
        return []
    out = []
    attrs = set.union(*(set(a) for recs in items.values() for a in recs))
    for attr in sorted(attrs, key=lambda a: hs(f"filter:{family}:{a}")):
        if not all(attr in a for recs in items.values() for a in recs):
            continue
        if any(len({a[attr] for a in recs}) > 1 for recs in items.values()):
            continue
        if any(facts_cache.get(sku, {}).get("attrs", {}).get(attr, ("A",))[0] == "C" for sku in items):
            continue
        try:
            vals = {sku: float(recs[0][attr]) for sku, recs in items.items()}
        except ValueError:
            continue
        levels = sorted(set(vals.values()))
        if len(levels) < 4:
            continue
        for cut in levels[len(levels) // 2 - 1::-1] + levels[len(levels) // 2:]:
            above = sorted(s for s, v in vals.items() if v > cut)
            if 2 <= len(above) <= len(items) - 2:
                printed = next(items[s][0][attr] for s in items if vals[s] == cut)
                out.append((attr, printed, above))
                break
    return out


def build(corpus: Path, n: int, blocks: int = 2) -> list[dict]:
    every: dict[str, list] = {}
    by_family: dict[str, list] = {}
    for sku, it in facts_cache.items():
        every.setdefault(it["family"], []).append((sku, it))
        if it["unique"]:
            by_family.setdefault(it["family"], []).append((sku, it))

    def agreed(it):
        return [a for a, (k, _) in it["attrs"].items() if k == "A"]

    def pick(family):
        if family not in by_family:
            return None
        items = sorted(by_family[family], key=lambda x: (not any(k == "C" for k, _ in x[1]["attrs"].values()),
                                                         hs(f"schema:{family}:{x[0]}")))
        slots = {}
        for k in sorted(range(ITEMS), key=lambda k: (NEED[k], k)):
            need_c = k == 4                                  # the provenance item needs a conflict
            need_a = k in (0, 3)                             # the sources items need an agreed attribute
            got = next((x for x in items if x not in slots.values() and len(x[1]["attrs"]) >= NEED[k] + need_a and
                        (not need_c or any(kk == "C" for kk, _ in x[1]["attrs"].values())) and
                        (not need_a or len(agreed(x[1])) >= 2)), None)
            if got is None:
                return None
            slots[k] = got
        return [slots[k] for k in range(ITEMS)]

    fams = [f for f in sorted(every, key=lambda f: hs(f"schema:{f}")) if pick(f)]
    side = [f for f in sorted(erp_cache, key=lambda f: hs(f"filter:{f}")) if len(filters(f)) >= 2]
    side = [f for f in side if f not in fams[:n * blocks]]   # a filter family is never a block's family
    used = set(fams[:n * blocks]) | set(side[:n * blocks])
    pool = sorted(((f, x) for f in erp_cache if f not in used for x in erp_only(f)),
                  key=lambda fx: hs(f"erp-only:{fx[1]}"))
    chains = []
    for c in range(n):
        if len(fams) < (c + 1) * blocks:
            break
        cid = f"{PREFIX}{c + 1:02d}"
        turns, rank, rank_sku, asked = [], [], [], {}
        for b in range(blocks):
            family = fams[c * blocks + b]
            picked = pick(family)
            ffam = side[(c * blocks + b) % len(side)]       # the filters ask another family, one per block
            flt = filters(ffam)
            queue = {}
            for k, (sku, it) in enumerate(picked):
                order = sorted(it["attrs"], key=lambda a: (it["attrs"][a][0] != "C", hs(f"{cid}:{sku}:{a}")))
                queue[k] = sorted(order[:NEED[k]], key=lambda a: hs(f"{cid}:{sku}:{a}"))
            base = b * len(BLOCK)
            last_item = None
            for j, (k, style, arg) in enumerate(BLOCK):
                t = base + j + 1
                q = {"id": f"{cid}-t{t:02d}", "turn": t, "style": style, "family": family, "repeat_of": None}
                if style == "filter":
                    attr, cut, above = flt[arg]
                    q.update(kind="F", sku="", attribute=attr, threshold=cut, gold={s: s for s in above},
                             filter_family=ffam,
                             question=f"Which items of the {ffam} family have a {attr} above {cut}? "
                                      f"Give the name of each one as a value.")
                    turns.append(q)
                    continue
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
                        sku = rank_sku[which]
                        it = facts_cache[sku]
                        left = [a for a in it["attrs"] if a not in asked[sku]] or list(it["attrs"])
                        attr = sorted(left, key=lambda a: hs(f"{cid}:{t}:{a}"))[0]
                        kind, gold = it["attrs"][attr]
                        asked[sku].add(attr)
                        q.update(kind=kind, sku=sku, attribute=attr, gold=gold, item=which,
                                 question=phrase("back", sku, attr, which))
                        turns.append(q)
                        last_item = None
                        continue
                if style == "sources" and SALT and k == 3:      # --fresh: an item the catalogue does not print
                    ofam, name = pool[c * blocks + b]           # an item of another family, asked by its code
                    rec = erp_cache[ofam][name][0]
                    nums = [a for a, v in rec.items() if re.fullmatch(r"-?[\d.]+", str(v))]
                    attr = sorted(nums, key=lambda a: hs(f"{cid}:{t}:{a}"))[0]
                    assert sources_of(ofam, name, attr, rec[attr]) == [SOURCES[0]]
                    q.update(kind="S", sku=name, attribute=attr, gold={"*": rec[attr]}, asked_value=rec[attr],
                             gold_sources=[SOURCES[0]], catalogue=False,
                             question=f"Which sources give {rec[attr]} as the {attr} of the item {name}? "
                                      f"Name every source that gives it.")
                    turns.append(q)
                    continue
                sku, it = picked[k]
                if style == "sources":
                    left = [a for a in agreed(it) if a not in asked.get(sku, set())] or agreed(it)
                    attr = sorted(left, key=lambda a: hs(f"{cid}:{t}:{a}"))[0]
                    value = it["attrs"][attr][1]["*"]
                    gold_sources = [SOURCES[0]] + ([SOURCES[1]] if it.get("catalogue_pages") else [])
                    if SALT:                                 # --fresh: checked against the raw sources
                        assert sources_of(family, sku, attr, value) == gold_sources, (sku, attr)
                    asked.setdefault(sku, set()).add(attr)
                    q.update(kind="S", sku=sku, attribute=attr, gold={"*": value}, asked_value=value,
                             gold_sources=gold_sources,
                             question=f"Which sources give {value} as the {attr} of the item {sku}? "
                                      f"Name every source that gives it.")
                    turns.append(q)
                    last_item = k
                    continue
                if style == "provenance":
                    attr = next(a for a, (kk, _) in it["attrs"].items() if kk == "C")
                    gold = it["attrs"][attr][1]
                    src = sorted(gold, key=lambda s: hs(f"{cid}:{t}:{s}"))[0]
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
                    attr = queue[k].pop(0) if queue[k] else sorted(left, key=lambda a: hs(f"{cid}:{t}:{a}"))[0]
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
    return chains


facts_cache: dict = {}
erp_cache: dict = {}
cat_cache: dict = {}
erp_size: dict = {}
SALT = ""          # --fresh: another draw of every choice, and the ERP-only sources turns
PREFIX = "sc"


def hs(x: str) -> str:
    return h(SALT + x)


COLUMNS = {"I.D. (mm)": "Inner diameter (mm)", "O.D. (mm)": "Outer diameter (mm)",
           "W.P. (bar)": "Working pressure (bar)", "W.P. (psi)": "Working pressure (psi)",
           "B.P. (bar)": "Burst pressure (bar)", "Vacuum (bar)": "Vacuum (bar)",
           "Bend radius (mm)": "Min bend radius (mm)", "Weight (kg/m)": "Weight (kg/m)"}


def catalogue_rows(corpus: Path) -> dict[str, dict[str, dict]]:
    """family -> {size row: {attribute: value}}, read from the catalogue's source text: what the
    catalogue prints, independent of the vaults and of the gold files."""
    out: dict[str, dict[str, dict]] = {}
    family, head = None, None
    for line in (corpus / "raw" / "catalogue-2022.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            family, head = line[2:].strip(), None
        elif line.startswith("| Size") and family:
            head = [c.strip() for c in line.strip("|").split("|")]
        elif line.startswith("|") and head and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            out.setdefault(family, {}).setdefault(cells[0], {}).update(
                {COLUMNS[h]: v for h, v in zip(head, cells) if h in COLUMNS})
        elif not line.startswith("|"):
            head = None if line.strip() else head
    return out


def size_row(size_field: str) -> str:
    """As build_vaults.size_key: '-16 (1 in, DN 25)' -> '-16', '1 1/2 in (ID 38 mm)' -> '1 1/2"'."""
    s = size_field.strip()
    return s.split()[0] if s.startswith("-") else s.split(" in")[0] + '"'


def erp_only(family: str) -> list[str]:
    """Items of the family the catalogue does not print: one ERP record, and no row of the
    family's catalogue table for its size."""
    rows = cat_cache.get(family, {})
    names = [n for n, recs in erp_cache.get(family, {}).items()
             if len(recs) == 1 and size_row(erp_size[n]) not in rows]
    return sorted(names, key=lambda n: hs(f"erp-only:{family}:{n}"))


def sources_of(family: str, name: str, attr: str, value: str) -> list[str]:
    """The sources that give `value` for the item's attribute, from the raw sources."""
    out = []
    if any(_same(r.get(attr), value) for r in erp_cache[family][name]):
        out.append(SOURCES[0])
    row = cat_cache.get(family, {}).get(size_row(erp_size[name]), {})
    if _same(row.get(attr), value):
        out.append(SOURCES[1])
    return out


def _same(a, b) -> bool:
    try:
        return a is not None and abs(float(a) - float(b)) < 1e-9
    except ValueError:
        return str(a).strip().lower() == str(b).strip().lower()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true", help="print the counts, write nothing")
    ap.add_argument("--fresh", default="", help="a salt: a fresh draw of the set (ids sd..), where the "
                                                "second sources turn of each block asks an item the "
                                                "catalogue does not print (gold: ERP API only)")
    a = ap.parse_args()
    global SALT, PREFIX
    if a.fresh:
        SALT, PREFIX = a.fresh + ":", "sd"
    if a.out.exists() and not a.dry_run:
        raise SystemExit(f"{a.out} exists: the question set is frozen.")
    facts_cache.update(facts(a.corpus))
    erp_cache.update(erp_families(a.corpus))
    cat_cache.update(catalogue_rows(a.corpus))
    chains = build(a.corpus, a.n)
    if len(chains) < a.n:
        raise SystemExit(f"only {len(chains)} chains fit, {a.n} needed")
    text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chains)
    turns = [t for c in chains for t in c["turns"]]
    kinds = {k: sum(t["kind"] == k for t in turns) for k in ("A", "C", "X", "P", "S", "F")}
    print(f"schema chains: {len(chains)} x {len(turns) // len(chains)} turns, kinds {kinds}, "
          f"sha256 {h(text)[:16]}")
    if a.dry_run:
        return
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
