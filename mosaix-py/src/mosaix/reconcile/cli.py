"""The `mosaix reconcile` command."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def add_parser(sub) -> None:
    rc = sub.add_parser("reconcile", help="Join tabular sources by a mapping file: values, conflicts, join problems")
    rc.add_argument("mapping", type=Path, help="the mapping file (JSON): sources, join keys, columns, precision rule")
    rc.add_argument("--base", type=Path, default=None,
                    help="folder the source paths are relative to (default: the mapping file's folder)")
    rc.add_argument("--dry-run", action="store_true", help="plan only: read the sources, write nothing")
    rc.add_argument("--out", type=Path, default=None, metavar="VAULT",
                    help="the vault to write: one note per record, the ledger entries, the report")
    rc.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                    help="the date written in `updated` of the notes that change (default: today)")
    rc.add_argument("--report", type=Path, default=None, metavar="FILE",
                    help="also write the full report as JSON (counts, conflicts, decisions, problems)")
    rc.add_argument("--json", action="store_true", help="print the report as JSON instead of the summary")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def _apply(args: argparse.Namespace, p, plan_seconds: float) -> int:
    from ..safe_io import ConflictError
    from .write import apply
    try:
        report = apply(p, args.out, today=args.date)
    except (ConflictError, ValueError, OSError) as exc:
        print(f"mosaix reconcile: {exc}", file=sys.stderr)
        return 2
    report["seconds"]["plan"] = plan_seconds
    report["dry_run"] = False
    write_json(args.report or args.out / ".mosaix" / "reconcile-report.json", report)
    n, chk = report["notes"], report.get("checker", {})
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(p.summary())
        print(f"vault {args.out}: {n['created']} note(s) created, {n['updated']} updated, "
              f"{n['unchanged']} unchanged" + (f", {n['name_taken']} not written (name taken)" if n["name_taken"] else ""))
        led = n["ledger"]
        print(f"ledger {n['ledger_path']}: {led['opened']} entries opened, {led['kept']} still open, "
              f"{led['closed']} closed, {led['decided']} already decided")
        print(f"checker: {'CONFORMANT' if chk.get('conformant') else 'NOT CONFORMANT'} "
              f"({chk.get('errors', 0)} error(s), {chk.get('warnings', 0)} warning(s))")
        for e in chk.get("first_errors", []):
            print(f"  E {e}")
        print(f"report: {args.report or args.out / '.mosaix' / 'reconcile-report.json'}")
    return 0 if chk.get("conformant", True) else 1


def run(args: argparse.Namespace) -> int:
    from . import MappingError, load_mapping, plan
    try:
        t0 = time.perf_counter()
        p = plan(load_mapping(args.mapping, base=args.base))
        seconds = round(time.perf_counter() - t0, 3)
    except (MappingError, OSError, ValueError) as exc:
        print(f"mosaix reconcile: {exc}", file=sys.stderr)
        return 2
    if not args.dry_run and args.out is None:
        print("mosaix reconcile: pass --dry-run (plan only) or --out VAULT (write the notes)", file=sys.stderr)
        return 2
    if not args.dry_run:
        return _apply(args, p, seconds)
    report = {**p.report(), "seconds": {"plan": seconds}, "dry_run": True}
    if args.report:
        write_json(args.report, report)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(p.summary())
        for g in p.groups()[:10]:
            print(f"  decide: {g.parent or '(no group)'} / {g.quantity}: {len(g.values)} value(s), "
                  f"{' vs '.join(g.sources)}")
        if len(p.groups()) > 10:
            print(f"  ... {len(p.groups()) - 10} more decision(s) in the report")
        for pr in p.problems[:10]:
            print(f"  problem [{pr.kind}] {pr.detail}")
        if len(p.problems) > 10:
            print(f"  ... {len(p.problems) - 10} more problem(s) in the report")
        print(f"dry run, nothing written ({seconds} s)")
    return 0
