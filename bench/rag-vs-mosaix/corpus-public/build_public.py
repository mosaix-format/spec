"""Build the public synthetic corpus end to end and check it is the published one.

  python corpus-public/build_public.py --out _synth            # from bench/rag-vs-mosaix/

Steps:
  1. generate.py           -> <out>/source   the synthetic source vault (+ _truth/injected.jsonl)
  2. build_corpus.py       -> <out>/corpus   the same build as the private corpus, identity config
  3. make_questions.py     -> <out>/corpus/gold/questions.jsonl (60 C + 40 A, frozen seed)
  4. checks: the gold conflicts are exactly the disagreements the generator injected (rounding-only
     ones excluded by the precision rule), and every hash matches EXPECTED.json.

`--write-expected` rewrites EXPECTED.json (only when the generator changes on purpose, with a
protocol note). Exit code 1 if a check fails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
EXPECTED = HERE / "EXPECTED.json"


def run(args: list[str], env: dict | None = None) -> str:
    res = subprocess.run([sys.executable, *args], cwd=BENCH, env={**os.environ, **(env or {})},
                         capture_output=True, text=True)
    if res.returncode:
        sys.stderr.write(res.stdout + res.stderr)
        raise SystemExit(f"failed: {' '.join(args)}")
    return res.stdout


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def tree_sha(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in root.rglob("*") if x.is_file()):
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def check_gold(source: Path, corpus: Path) -> list[str]:
    """Gold conflicts == injected value disagreements, matched on (family, dash size, attribute)."""
    injected = [json.loads(x) for x in (source / "_truth" / "injected.jsonl").read_text(encoding="utf-8").splitlines()]
    want = {(i["family"], i["dash"], a) for i in injected if i["kind"] == "value" for a in i["attributes"]}
    got = set()
    for line in (corpus / "gold" / "conflicts.jsonl").read_text(encoding="utf-8").splitlines():
        c = json.loads(line)
        dash = int(c["sku"].split(" -")[-1].split()[0])
        got.add((c["family"], dash, c["attribute"]))
    errors = []
    if got - want:
        errors.append(f"{len(got - want)} gold conflicts were not injected, e.g. {sorted(got - want)[:3]}")
    if want - got:
        errors.append(f"{len(want - got)} injected disagreements are missing from the gold set, e.g. {sorted(want - got)[:3]}")
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--write-expected", action="store_true")
    a = ap.parse_args()
    out = a.out.resolve()
    source, corpus = out / "source", out / "corpus"
    for d in (source, corpus):
        if d.exists() and any(d.iterdir()):
            raise SystemExit(f"{d} is not empty: build into an empty folder")

    run([str(HERE / "generate.py"), "--out", str(source)])
    manifest = json.loads(run(["build_corpus.py", "--vault", str(source), "--out", str(corpus)],
                              {"MOSAIX_BENCH_PRIVATE": str(HERE / "config.json")}))
    print(run(["make_questions.py", "--corpus", str(corpus)]).strip())

    got = {
        "notes_out": manifest["notes_out"], "erp_records": manifest["erp_records"],
        "conflicts": manifest["conflicts"], "conflict_skus": manifest["conflict_skus"],
        "agreements": manifest["agreements"],
        "source_sha256": tree_sha(source),
        "vault_sha256": manifest["vault_sha256"],
        "raw_sha256": tree_sha(corpus / "raw"),
        "gold_sha256": {f: sha(corpus / "gold" / f) for f in ("conflicts.jsonl", "agreements.jsonl", "questions.jsonl")},
    }
    errors = check_gold(source, corpus)
    if manifest["leaks"]["contact_hits"] or manifest["leaks"]["brand_hits"]:
        errors.append(f"leak check: {manifest['leaks']}")
    if a.write_expected:
        EXPECTED.write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {EXPECTED.name}")
    else:
        exp = json.loads(EXPECTED.read_text(encoding="utf-8"))
        for k, v in exp.items():
            if got.get(k) != v:
                errors.append(f"{k}: expected {v}, got {got.get(k)}")
    print(json.dumps({k: v for k, v in got.items() if not k.endswith("sha256")}, indent=1))
    if errors:
        print("\n".join("FAIL " + e for e in errors), file=sys.stderr)
        raise SystemExit(1)
    print(f"OK: corpus in {corpus}, identical to the published one")


if __name__ == "__main__":
    main()
