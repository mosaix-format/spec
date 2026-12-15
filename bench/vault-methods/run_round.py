"""One round of the first protocol round (PROTOCOL.md, section 6): every cell, 3 runs, one model.

Cells: the 6 vaults with the pipeline and A1 (field access), plus A2 (whole notes) for MX and BM,
on the 4 question sets. Run names: <model-tag>-<vault>-<access>-<set>-r<n>. A run that exists is
skipped (a run is done once), so an interrupted round is resumed by running the same command.

The budget is a hard cap for the whole round: each run gets --max-cost = what is left of it, and
the round stops at the first run that passes it.

  python run_round.py --vaults vaults-synth --corpus ../rag-vs-mosaix/corpus-synth \\
      --model openai/gpt-6-luna --tag luna --price-in 0.1 --price-out 0.5 --budget 3.14 --list
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VAULTS = ["M0", "M2", "BM", "OKF", "MX", "MXp"]
SETS = ["direct", "vague", "followup", "provenance"]


def cells(reps: int) -> list[tuple[str, str, str, int]]:
    out = []
    for r in range(1, reps + 1):                     # run 1 of every cell first: a stopped round is balanced
        for s in SETS:
            for v in VAULTS:
                out.append((v, "fields", s, r))
            for v in ("MX", "BM"):
                out.append((v, "whole", s, r))
    return out


def spent(runs_dir: Path, tag: str) -> float:
    total = 0.0
    for d in runs_dir.glob(f"{tag}-*"):
        f = d / "summary.json"
        if f.exists():
            total += json.loads(f.read_text(encoding="utf-8")).get("cost_usd", 0.0)
        elif (d / "answers.jsonl").exists():         # an aborted run: its cost, from its records
            m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))["prices_per_mtok"]
            for line in (d / "answers.jsonl").read_text(encoding="utf-8").splitlines():
                u = json.loads(line)["usage"]
                total += (u["input_tokens"] * m["in"] + u["output_tokens"] * m["out"]) / 1e6
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vaults", type=Path, required=True)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True, help="short model name used in the run names")
    ap.add_argument("--price-in", type=float, required=True)
    ap.add_argument("--price-out", type=float, required=True)
    ap.add_argument("--budget", type=float, required=True, help="$ approved for the whole round")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--runs-dir", type=Path, default=HERE / "runs")
    ap.add_argument("--list", action="store_true", help="print the runs and exit")
    ap.add_argument("--i-have-approval", action="store_true")
    a = ap.parse_args()
    plan = cells(a.reps)
    if a.list:
        for v, acc, s, r in plan:
            print(f"{a.tag}-{v}-{acc}-{s}-r{r}")
        print(f"{len(plan)} runs", file=sys.stderr)
        return
    for v, acc, s, r in plan:
        name = f"{a.tag}-{v}-{acc}-{s}-r{r}"
        if (a.runs_dir / name).exists() or any(a.runs_dir.glob(f"{name}-aborted*")):
            continue
        left = a.budget - spent(a.runs_dir, a.tag)
        if left <= 0:
            raise SystemExit(f"budget of {a.budget} $ used: stopped before {name}")
        cmd = [sys.executable, str(HERE / "run_vault.py"), "--vaults", a.vaults, "--vault", v,
               "--corpus", a.corpus, "--questions", s, "--access", acc, "--driver", "llm",
               "--model", a.model, "--price-in", a.price_in, "--price-out", a.price_out,
               "--name", name, "--runs-dir", a.runs_dir, "--max-cost", round(left, 4)]
        if a.i_have_approval:
            cmd.append("--i-have-approval")
        print(f"{name} (left {left:.3f} $)", file=sys.stderr, flush=True)
        res = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
        if res.returncode != 0:
            raise SystemExit(f"{name} failed:\n{res.stderr[-2000:]}")
    print(f"round done, spent {spent(a.runs_dir, a.tag):.4f} $", file=sys.stderr)


if __name__ == "__main__":
    main()
