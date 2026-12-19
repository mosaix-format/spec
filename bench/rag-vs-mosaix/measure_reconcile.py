"""Measure `mosaix reconcile` on the synthetic corpus (#40): what it finds, what it refuses to
guess, and how long it takes. No model, no network: free to run.

The synthetic corpus plants its contradictions, so the truth is known. Three measurements:

1. **Clean sources.** The plan is built from `raw/` only (ERP API records and the catalogue
   text) and compared with `gold/conflicts.jsonl`: recall, precision, the values themselves, and
   the planted precision-only differences, which must not be recorded as conflicts. Then the plan
   is written to a new vault: notes, ledger entries, checker verdict, seconds, and a second run
   that must write nothing.
2. **Join errors, planted on purpose** in a copy of the catalogue (`plant_join_errors`):
   a row printed twice with two values, a size written another way, a family renamed in one
   source, two column headers exchanged. For each one: is it in the plan's problems and in the
   ledger? And across the whole run: how many rows were joined to the wrong record, and how many
   conflicts were recorded that the clean sources do not have? Both must be 0.
3. **Time**, per step.

    python synthetic_corpus.py --out corpus-synth
    python measure_reconcile.py --corpus corpus-synth --out runs/reconcile-measure

Prints a summary and writes `measure.json` in `--out`.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "mosaix-py" / "src"))   # this clone's library

from mosaix.reconcile import apply, load_mapping, plan            # noqa: E402
from mosaix.reconcile.tables import markdown_tables               # noqa: E402
from mosaix.reconcile.write import problem_id                     # noqa: E402

MAPPING = HERE / "reconcile-synth.json"
PRIMARY, CATALOGUE = "ERP API", "catalogue 2022"
KINDS = ("duplicate_row", "size_rewritten", "family_renamed", "headers_exchanged")
SWAP = ("O.D. (mm)", "W.P. (bar)")


def _conflicts(p) -> dict:
    return {(r.key_id, a): dict(r.values[a]) for r in p.records for a in r.conflicts}


def _catalogue_values(p) -> dict:
    """record id → {attribute: catalogue value}, for the records joined to a catalogue row."""
    return {r.key_id: {a: by[CATALOGUE] for a, by in r.values.items() if CATALOGUE in by}
            for r in p.records if CATALOGUE in r.sources}


# ── planting ────────────────────────────────────────────────────────────────

def plant_join_errors(corpus: Path, out: Path, seed: int = 1, per_kind: int = 5) -> list[dict]:
    """Copy `corpus/raw` to `out/raw` with join errors planted in the catalogue. Returns what was
    planted: kind, family, the key the error is about, and the ERP records it touches."""
    rnd = random.Random(seed)
    shutil.copytree(corpus / "raw", out / "raw")
    clean = plan(load_mapping(MAPPING, base=corpus))
    by_family: dict[str, list] = {}
    for r in clean.records:
        if CATALOGUE in r.sources:
            by_family.setdefault(r.key[0], []).append(r)
    path = out / "raw" / "catalogue-2022.md"
    lines = path.read_text(encoding="utf-8").split("\n")
    tables = [t for t in markdown_tables("\n".join(lines))
              if t.header and t.header[0] == "Size" and len(t.rows) >= 3 and t.heading.casefold() in by_family
              and all(h in t.header for h in SWAP)]
    rnd.shuffle(tables)
    need = per_kind * len(KINDS)
    if len(tables) < need:
        raise SystemExit(f"the corpus has {len(tables)} usable catalogue tables, {need} are needed")
    planted, inserts = [], []
    for i, t in enumerate(tables[:need]):
        kind = KINDS[i % len(KINDS)]
        family = t.heading.casefold()
        recs = by_family[family]
        head = t.line - 1                                   # index of the header line
        sizes = {r.key[1] for r in recs}
        rows = [j for j, row in enumerate(t.rows) if row[0].replace('"', "") in sizes]
        j = rnd.choice(rows or list(range(len(t.rows))))
        size = t.rows[j][0].replace('"', "")
        row_line = head + 2 + j
        touched = sorted(r.key_id for r in recs if r.key[1] == size)
        if kind == "duplicate_row":
            cells = list(t.rows[j])
            k = t.header.index("W.P. (bar)")
            cells[k] = str(int(float(cells[k])) + 7)
            inserts.append((row_line + 1, "| " + " | ".join(cells) + " |"))
            planted.append({"kind": kind, "family": family, "key": f"{family} | {size}", "records": touched})
        elif kind == "size_rewritten":
            new = size.lstrip("-") if size.startswith("-") else f"{size} inch"
            lines[row_line] = lines[row_line].replace(f"| {t.rows[j][0]} |", f"| {new} |", 1)
            planted.append({"kind": kind, "family": family, "key": f"{family} | {new}", "records": touched,
                            "was": size})
        elif kind == "family_renamed":
            h = next(k for k in range(head, -1, -1) if lines[k].startswith("# "))
            new = lines[h][2:].strip() + " (new range)"
            lines[h] = "# " + new
            planted.append({"kind": kind, "family": family, "key": new.casefold(), "rows": len(t.rows),
                            "records": sorted(r.key_id for r in recs)})
        else:
            a, b = (f"| {x} |" for x in SWAP)
            lines[head] = lines[head].replace(a, "| \0 |").replace(b, a).replace("| \0 |", b)
            planted.append({"kind": kind, "family": family, "key": t.heading, "columns": list(SWAP),
                            "records": sorted(r.key_id for r in recs)})
    for at, text in sorted(inserts, reverse=True):
        lines.insert(at, text)
    path.write_text("\n".join(lines), encoding="utf-8", newline="")
    return planted


def _detected(e: dict, p) -> str | None:
    """The id of the problem that reports a planted error, or None."""
    by_id = {r.key_id: r for r in p.records}
    untouched = all(CATALOGUE not in by_id[k].sources for k in e["records"])
    for pr in p.problems:
        if e["kind"] == "duplicate_row" and pr.kind == "ambiguous" and pr.key == e["key"] and untouched:
            return problem_id(pr)
        if e["kind"] == "size_rewritten" and pr.kind == "orphan_row" and pr.key == e["key"] and untouched:
            return problem_id(pr)
        if e["kind"] == "headers_exchanged" and pr.kind == "swapped_columns" and f"({e['key']})" in pr.key:
            return problem_id(pr)
    if e["kind"] == "family_renamed":
        hits = [pr for pr in p.problems if pr.kind == "orphan_row" and pr.key.startswith(e["key"] + " | ")]
        if len(hits) == e["rows"] and untouched:
            return problem_id(hits[0])
    return None


# ── the measurements ────────────────────────────────────────────────────────

def measure_clean(corpus: Path, work: Path) -> dict:
    t0 = time.perf_counter()
    p = plan(load_mapping(MAPPING, base=corpus))
    t_plan = time.perf_counter() - t0
    gold = {}
    for line in (corpus / "gold" / "conflicts.jsonl").read_text(encoding="utf-8").splitlines():
        c = json.loads(line)
        gold[(c["erp_codes"][0], c["attribute"])] = c["values"]
    got = _conflicts(p)
    hit = set(gold) & set(got)
    manifest = json.loads((corpus / "corpus.json").read_text(encoding="utf-8"))
    # the generator wrote its own vault from what it planted: per item, the same values by source?
    from mosaix import _audit
    same = items = 0
    for r in p.records:
        note = corpus / "vault" / "notes" / "item" / f"{r.key_id}.md"
        if not note.is_file():
            continue
        items += 1
        theirs = (_audit.parse_frontmatter(note.read_text(encoding="utf-8"))[0] or {}).get("values_by_source") or {}
        ours = {a: r.values[a] for a in r.conflicts + r.precision_only}
        same += int({a: dict(v) for a, v in theirs.items()} == ours)
    vault = work / "vault"
    rep = apply(p, vault, today="2026-12-19")
    t1 = time.perf_counter()
    again = apply(plan(load_mapping(MAPPING, base=corpus)), vault, today="2026-12-20")
    t_again = time.perf_counter() - t1
    return {
        "records": p.stats["records"], "joined": p.stats[f"joined:{CATALOGUE}"],
        "not_in_catalogue": p.stats[f"not_in_source:{CATALOGUE}"],
        "values_compared": p.stats["values_compared"],
        "conflicts_planted": len(gold), "conflicts_recorded": len(got), "conflicts_found": len(hit),
        "recall": round(len(hit) / len(gold), 4) if gold else None,
        "precision": round(len(hit) / len(got), 4) if got else None,
        "values_equal_to_gold": sum(gold[k] == got[k] for k in hit),
        "precision_only_planted": manifest.get("synthetic", {}).get("precision_only"),
        "precision_only_seen": p.stats["precision_only"],
        "precision_only_recorded_as_conflict": len(set(got) - set(gold)),
        "items_in_generator_vault": items, "items_with_the_same_values_by_source": same,
        "decisions": p.stats["groups"], "problems": {k: v for k, v in _kinds(p).items()},
        "notes_written": rep["notes"]["created"], "ledger_entries": rep["notes"]["ledger"]["opened"],
        "checker": rep["checker"],
        "rerun_files_written": again["notes"]["files_written"],
        "seconds": {"plan": round(t_plan, 3), **rep["seconds"], "rerun_total": round(t_again, 3)},
    }


def _kinds(p) -> dict:
    out: dict[str, int] = {}
    for pr in p.problems:
        out[pr.kind] = out.get(pr.kind, 0) + 1
    return dict(sorted(out.items()))


def measure_errors(corpus: Path, work: Path, seed: int, per_kind: int) -> dict:
    clean = plan(load_mapping(MAPPING, base=corpus))
    dirty = work / "dirty"
    planted = plant_join_errors(corpus, dirty, seed, per_kind)
    p = plan(load_mapping(MAPPING, base=dirty))
    rep = apply(p, work / "dirty-vault", today="2026-12-19")
    ledger = (work / "dirty-vault" / rep["notes"]["ledger_path"]).read_text(encoding="utf-8")
    per: dict[str, dict] = {k: {"planted": 0, "in_problems": 0, "in_ledger": 0} for k in KINDS}
    for e in planted:
        per[e["kind"]]["planted"] += 1
        pid = _detected(e, p)
        if pid:
            per[e["kind"]]["in_problems"] += 1
            per[e["kind"]]["in_ledger"] += int(pid in ledger)
    before, after = _catalogue_values(clean), _catalogue_values(p)
    wrong = [k for k, vals in after.items()
             if any(before.get(k, {}).get(a) != v for a, v in vals.items())]
    c0, c1 = _conflicts(clean), _conflicts(p)
    touched = {k for e in planted for k in e["records"]}
    lost = set(c0) - set(c1)
    return {
        "seed": seed, "planted": len(planted), "per_kind": per,
        "detected": sum(v["in_problems"] for v in per.values()),
        "in_ledger": sum(v["in_ledger"] for v in per.values()),
        "records_touched": len(touched),
        "records_joined_to_a_wrong_row": len(wrong),
        "conflicts_recorded_that_clean_sources_do_not_have": len(set(c1) - set(c0)),
        "conflicts_not_compared_because_of_an_error": len(lost),
        "of_which_on_untouched_records": len({k for k in lost if k[0] not in touched}),
        "problems": _kinds(p), "checker": rep["checker"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus", required=True, type=Path, help="a corpus written by synthetic_corpus.py")
    ap.add_argument("--out", type=Path, default=None, help="folder for measure.json (default: not written)")
    ap.add_argument("--seed", type=int, default=1, help="seed of the planted join errors")
    ap.add_argument("--per-kind", type=int, default=5, help="join errors planted per kind (4 kinds)")
    ap.add_argument("--seeds", type=int, default=1, help="repeat the join-error run with this many seeds")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        result = {"corpus": str(args.corpus), "clean": measure_clean(args.corpus, work / "clean"), "join_errors": []}
        for s in range(args.seed, args.seed + args.seeds):
            result["join_errors"].append(measure_errors(args.corpus, work / f"errors-{s}", s, args.per_kind))
    c = result["clean"]
    print(f"clean sources: {c['records']} records, {c['joined']} joined, {c['values_compared']} values compared")
    print(f"  conflicts: {c['conflicts_found']} of {c['conflicts_planted']} planted found "
          f"(recall {c['recall']}, precision {c['precision']}), values equal to the gold: {c['values_equal_to_gold']}")
    print(f"  precision only: {c['precision_only_seen']} seen ({c['precision_only_planted']} planted), "
          f"{c['precision_only_recorded_as_conflict']} recorded as conflicts")
    print(f"  generator's vault: {c['items_with_the_same_values_by_source']} of {c['items_in_generator_vault']} "
          "items have the same values by source")
    print(f"  vault: {c['notes_written']} notes, {c['ledger_entries']} ledger entries, "
          f"checker {'CONFORMANT' if c['checker']['conformant'] else 'NOT CONFORMANT'} "
          f"({c['checker']['errors']} errors, {c['checker']['warnings']} warnings); "
          f"rerun wrote {c['rerun_files_written']} file(s)")
    print(f"  seconds: {c['seconds']}")
    for e in result["join_errors"]:
        print(f"join errors, seed {e['seed']}: {e['detected']} of {e['planted']} in the problems, "
              f"{e['in_ledger']} in the ledger; wrong joins {e['records_joined_to_a_wrong_row']}, "
              f"conflicts the clean sources do not have {e['conflicts_recorded_that_clean_sources_do_not_have']}, "
              f"conflicts not compared {e['conflicts_not_compared_because_of_an_error']}")
        for kind, v in e["per_kind"].items():
            print(f"  {kind}: {v['in_problems']} of {v['planted']} reported, {v['in_ledger']} in the ledger")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        with open(args.out / "measure.json", "w", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(f"written: {args.out / 'measure.json'}")


if __name__ == "__main__":
    main()
