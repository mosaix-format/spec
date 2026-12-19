"""CLI.

    mosaix check <vault> [--json] [--check-rev] [--verbose] [--target=1.3|2.0] [--profile=lite]
    mosaix query <vault> [QUERY] [--filter JSON] [--fields a,b] [--order-by [-]col] [--limit N] [--json|--count]
    mosaix triples <vault> [--from X] [--type T] [--to Y] [--json]
    mosaix entities <vault> [--type T] [--json]
    mosaix neighbours <vault> START [--depth 1-3] [--via relations,mentions,links] [--type T …] [--json]
    mosaix index <vault> [--rebuild]
    mosaix sql <vault> "SELECT …" [--json]
    mosaix search <vault> TEXT [--in QUERY] [--limit N] [--json]
    mosaix export <vault> OUT --okf [--no-superseded]
    mosaix export <vault> OUT.jsonl --chunks [--changed-since DATE|FILE] [--include-superseded] [--all-notes]
    mosaix questions <vault> [--group entity|sources] [--all] [--json]
    mosaix reconcile MAPPING (--dry-run | --out VAULT) [--base DIR] [--report FILE] [--date D] [--json]
    mosaix mcp [vault] [--writable] [--index] [--allow-sql] [--verbose]
"""
from __future__ import annotations

import argparse
import json as _json
import sys
from pathlib import Path

from .validator import validate_vault


def main() -> None:
    parser = argparse.ArgumentParser(prog="mosaix", description="Mosaix Format tools")
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="Validate a vault")
    check.add_argument("vault", type=Path)
    check.add_argument("--json", action="store_true", help="Output JSON")
    check.add_argument("--check-rev", action="store_true", help="Check rev digest")
    check.add_argument("--verbose", action="store_true", help="Show all issues")
    check.add_argument(
        "--exclude",
        default="",
        metavar="PATHS",
        help="Comma-separated path prefixes to exclude",
    )

    check.add_argument("--target", default=None, metavar="VERSION",
                       help="Check against this version instead of the one the vault declares (1.3 or 2.0)")
    check.add_argument("--profile", default="full", choices=["full", "lite"],
                       help="lite: errors only for frontmatter, id and unresolved links; "
                            "the other errors are reported as warnings (an entry level, not a spec level)")

    q = sub.add_parser("query", help="Query a vault (RFC 0002): one-line syntax or --filter JSON")
    q.add_argument("vault", type=Path)
    q.add_argument("query", nargs="?", default="", help='e.g. \'type:decision entity:"Northline Foods" as_of>=2026-01-01\'')
    q.add_argument("--filter", default=None, metavar="JSON", help="the query as a JSON filter (or @file.json)")
    q.add_argument("--fields", default="", help="comma-separated columns to show besides path and title")
    q.add_argument("--order-by", default=None, metavar="[-]COLUMN")
    q.add_argument("--limit", type=int, default=None)
    q.add_argument("--json", action="store_true", help="Output JSON")
    q.add_argument("--count", action="store_true", help="Print only the number of matching notes")
    q.add_argument("--explain", action="store_true", help="Print the JSON filter the query compiles to")

    t = sub.add_parser("triples", help="List relations (from, type, to) across the vault")
    t.add_argument("vault", type=Path)
    t.add_argument("--from", dest="from_", default=None)
    t.add_argument("--type", default=None)
    t.add_argument("--to", default=None)
    t.add_argument("--json", action="store_true")

    en = sub.add_parser("entities", help="List the entities named in the vault and the notes naming them")
    en.add_argument("vault", type=Path)
    en.add_argument("--type", default=None)
    en.add_argument("--json", action="store_true")

    nb = sub.add_parser("neighbours", help="Notes and entities reachable from a note or an entity")
    nb.add_argument("vault", type=Path)
    nb.add_argument("start", help="a note (path, name or id) or an entity name; a note wins if both exist")
    nb.add_argument("--depth", type=int, default=1)
    nb.add_argument("--via", default="", help="comma-separated: relations, mentions, links (default all)")
    nb.add_argument("--type", action="append", default=None, help="relation type to follow (repeatable)")
    nb.add_argument("--json", action="store_true")

    ix = sub.add_parser("index", help="Build or refresh the query index (.mosaix/index.sqlite)")
    ix.add_argument("vault", type=Path)
    ix.add_argument("--rebuild", action="store_true", help="Drop the cache and read every file again")

    sq = sub.add_parser("sql", help="Read-only SQL on the index (refreshed first)")
    sq.add_argument("vault", type=Path)
    sq.add_argument("statement")
    sq.add_argument("--json", action="store_true")

    se = sub.add_parser("search", help="Ranked full-text search on the index (BM25)")
    se.add_argument("vault", type=Path)
    se.add_argument("text")
    se.add_argument("--in", dest="within", default=None, metavar="QUERY", help="only notes matching this query")
    se.add_argument("--limit", type=int, default=20)
    se.add_argument("--fields", default="")
    se.add_argument("--json", action="store_true")

    ex = sub.add_parser("export", help="Write a one-way, lossy copy of the vault in another format")
    ex.add_argument("vault", type=Path)
    ex.add_argument("out", type=Path, help="--okf: a new or empty directory; --chunks: a .jsonl file. Outside the vault")
    fmt = ex.add_mutually_exclusive_group(required=True)
    fmt.add_argument("--okf", action="store_true", help="as an Open Knowledge Format v0.3 bundle")
    fmt.add_argument("--chunks", action="store_true",
                     help="as text chunks for a vector index: one JSON line per note (id, rev, version, text, metadata)")
    ex.add_argument("--no-superseded", action="store_true", help="--okf: leave out retired notes (R7)")
    ex.add_argument("--include-superseded", action="store_true", help="--chunks: also retired notes (R7)")
    ex.add_argument("--all-notes", action="store_true", help="--chunks: also the meta note, the ledger and maps of content")
    ex.add_argument("--changed-since", default=None, metavar="DATE|FILE",
                    help="--chunks: only notes updated since a date, or new or changed since an earlier export file")
    ex.add_argument("--max-chars", type=int, default=6000, help="--chunks: split a longer note on its sections")

    qs = sub.add_parser("questions", help="Open questions (ledger entries and to-confirm notes), optionally grouped")
    qs.add_argument("vault", type=Path)
    qs.add_argument("--group", nargs="?", const="entity", default=None, choices=["entity", "sources"],
                    help="group by entity (default) or by the competing sources")
    qs.add_argument("--all", action="store_true", help="include closed ledger entries")
    qs.add_argument("--json", action="store_true", help="Output JSON")

    from .reconcile import cli as reconcile_cli
    reconcile_cli.add_parser(sub)
    from . import extract_tables
    extract_tables.add_parser(sub)

    mc = sub.add_parser("mcp", help="Start the reference MCP server on stdio (read-only unless --writable)")
    mc.add_argument("vault", nargs="?", default=None,
                    help="Vault to load (optional: the switch_vault tool loads one at runtime)")
    mc.add_argument("--writable", action="store_true", help="Allow write tools")
    mc.add_argument("--index", action="store_true", help="Keep the query cache in <vault>/.mosaix/index.sqlite")
    mc.add_argument("--allow-sql", action="store_true", help="Expose the read-only sql tool (implies --index)")
    mc.add_argument("--verbose", action="store_true", help="Verbose errors on stderr")

    args = parser.parse_args()
    if args.command == "mcp":
        _mcp(args)
        return
    if args.command == "export":
        sys.exit(_export(args))
    if args.command == "questions":
        sys.exit(_questions(args))
    if args.command == "reconcile":
        sys.exit(reconcile_cli.run(args))
    if args.command == "extract-tables":
        sys.exit(extract_tables.run(args))
    if args.command == "diff-source":
        sys.exit(reconcile_cli.run_diff(args))
    if args.command == "resolve":
        sys.exit(reconcile_cli.run_resolve(args))
    if args.command is None:
        parser.print_help()
        sys.exit(0)
    if args.command in ("query", "triples", "entities", "neighbours", "index", "sql", "search"):
        sys.exit(_query_commands(args))

    # command == "check"
    vault = args.vault.resolve()
    exclude = tuple(x.strip() for x in args.exclude.split(",") if x.strip())
    report = validate_vault(vault, check_rev=args.check_rev, exclude=exclude, target=args.target,
                            profile=args.profile)

    if args.json:
        data = {
            "vault": str(vault),
            "errors": [{"code": i.code, "message": i.message, "path": i.path} for i in report.errors],
            "warnings": [{"code": i.code, "message": i.message, "path": i.path} for i in report.warnings],
            "info": [{"code": i.code, "message": i.message, "path": i.path} for i in report.info],
            "target": report.target,
            "declared": report.declared,
            "would_fail_2_0": report.would_fail_2_0,
            "conformant": report.conformant,
            "profile": report.profile,
            "demoted": report.demoted,
        }
        print(_json.dumps(data, ensure_ascii=False, indent=2))
    else:
        status = "CONFORMANT" if report.conformant else "NOT CONFORMANT"
        if report.profile != "full":
            status += f" ({report.profile} profile: {report.demoted} error(s) reported as warnings)"
        print(f"Mosaix {report.target} audit — {vault}" + (f" (declares {report.declared})" if report.declared else ""))
        print(f"errors: {len(report.errors)}  warnings: {len(report.warnings)}  info: {len(report.info)}  {status}")
        if report.would_fail_2_0:
            print(f"under 2.0: {report.would_fail_2_0} finding(s) would be errors (run with --target=2.0)")
        for issue in report.errors:
            print(f"  E  [{issue.code}] {issue.message}")
        if args.verbose or not report.errors:
            for issue in report.warnings:
                print(f"  W  [{issue.code}] {issue.message}")
        if args.verbose:
            for issue in report.info:
                print(f"  I  [{issue.code}] {issue.message}")

    if report.errors:
        sys.exit(1)
    if report.warnings:
        sys.exit(2)
    sys.exit(0)


def _mcp(args) -> None:
    try:
        from mosaix_mcp.__main__ import main as mcp_main
    except ImportError:
        print("mosaix mcp: the server module is missing; reinstall with pip install -U mosaix-format", file=sys.stderr)
        sys.exit(1)
    argv = [args.vault] if args.vault else []
    argv += [f for f, on in (("--writable", args.writable), ("--index", args.index),
                             ("--allow-sql", args.allow_sql), ("--verbose", args.verbose)) if on]
    mcp_main(argv)


def _cell(v) -> str:
    if isinstance(v, list):
        return ", ".join(_cell(x) if not isinstance(x, dict) else " ".join(str(y) for y in x.values()) for x in v)
    return "" if v is None else str(v)


def _table(rows: list[dict]) -> str:
    if not rows:
        return "(no results)"
    cols = list(rows[0])
    cells = [[_cell(r.get(c)) for c in cols] for r in rows]
    width = [min(60, max(len(c), *(len(row[i]) for row in cells))) for i, c in enumerate(cols)]
    fmt = lambda vals: "  ".join(v[:w].ljust(w) for v, w in zip(vals, width)).rstrip()
    return "\n".join([fmt(cols), fmt(["-" * w for w in width])] + [fmt(r) for r in cells])


def _export(args) -> int:
    if args.chunks:
        from .export_chunks import export_chunks
        try:
            rep = export_chunks(args.vault, args.out, changed_since=args.changed_since,
                                include_superseded=args.include_superseded, all_notes=args.all_notes,
                                max_chars=args.max_chars)
        except (ValueError, OSError) as exc:
            print(f"mosaix export: {exc}", file=sys.stderr)
            return 2
        print(f"chunks: {rep['out']}")
        print(f"  {rep['chunks']} chunk(s) of {rep['notes']} note(s), {rep['with_conflict']} with a conflict, "
              f"{rep['characters']} characters" + (f"; {rep['total']} in the whole vault" if args.changed_since else ""))
        if rep["removed"]:
            print(f"  {len(rep['removed'])} id(s) no longer in the vault, to delete from the index: "
                  + ", ".join(rep["removed"][:10]) + (" ..." if len(rep["removed"]) > 10 else ""))
        print("One-way: the vault stays the source of truth. Nothing was embedded.")
        return 0
    from .export_okf import export_okf
    try:
        rep = export_okf(args.vault, args.out, include_superseded=not args.no_superseded)
    except ValueError as exc:
        print(f"mosaix export: {exc}", file=sys.stderr)
        return 2
    print(f"OKF bundle: {rep.out}")
    print(f"  {rep.concepts} concept(s), {rep.links} link(s), {rep.assets} asset(s), {rep.indexes} index.md")
    if rep.renamed:
        print(f"  renamed (reserved in OKF): " + ", ".join(f"{a} -> {b}" for a, b in rep.renamed))
    if rep.unresolved:
        print(f"  {len(rep.unresolved)} wikilink(s) resolve to nothing: written as plain text")
    print("One-way and lossy: the vault stays the source of truth.")
    return 0


def _questions(args) -> int:
    from .questions import collect, group
    items = collect(args.vault.resolve(), include_closed=args.all)
    if args.group:
        groups = group(items, args.group)
        if args.json:
            print(_json.dumps(groups, ensure_ascii=False, indent=2))
        else:
            print(f"{len(items)} open item(s) in {len(groups)} group(s) by {args.group}")
            for g in groups:
                print(f"\n{g['key'] or '(nothing to group on)'} — {g['count']}")
                for i in g["items"]:
                    print(f"  [{i['kind']}] {i['ref']}  ({i['path']})")
        return 0
    if args.json:
        print(_json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=2))
    else:
        print(f"{len(items)} open item(s)")
        for i in items:
            extra = f"  sources: {'; '.join(i.sources)}" if i.sources else ""
            print(f"  [{i.kind}] {i.ref}  ({i.path}){extra}")
    return 0


def _query_commands(args) -> int:
    from .query import QueryError, Vault, canonical, parse
    import sqlite3
    hints: list[str] = []
    try:
        if args.command in ("index", "sql", "search"):
            vault = Vault(args.vault, index=True)
            if args.command == "index":
                if args.rebuild:
                    vault.refresh(rebuild=True)
                st = vault.index.stats
                print(f"{vault.index.path}: {len(vault)} notes "
                      f"({st['read']} read, {st['unchanged']} unchanged, {st['removed']} removed)"
                      + ("" if vault.index.fts else "; full-text search unavailable (no FTS5)"))
                return 0
            if args.command == "sql":
                rows = vault.sql(args.statement)
            else:
                fields = [f.strip() for f in args.fields.split(",") if f.strip()]
                rows = vault.search(args.text, parse(args.within) if args.within else None,
                                    limit=args.limit, fields=fields)
                if not rows:
                    from .query.suggest import search_hints
                    for h in search_hints(vault, args.text):
                        print(f"try: {h}", file=sys.stderr)
            if args.json:
                print(_json.dumps(rows, ensure_ascii=False, indent=2, default=str))
            else:
                print(_table(rows))
            return 0
        vault = Vault(args.vault)
        if args.command == "neighbours":
            via = [x.strip() for x in args.via.split(",") if x.strip()] or None
            res = vault.neighbours(args.start, depth=args.depth, via=via, types=args.type)
            if args.json:
                print(_json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"from {res['start']['kind']} {res['start']['name']!r}: {res['total']} reachable")
                rows = [{"depth": r["depth"], "kind": r["kind"], "name": r["name"],
                         "via": " → ".join(f"{st['edge']}{'' if st['dir'] == 'out' else ' (in)'}" for st in r["path"])}
                        for r in res["results"]]
                print(_table(rows))
            return 0
        if args.command == "triples":
            rows = vault.triples(from_=args.from_, type=args.type, to=args.to)
            rows = [{k: r[k] for k in ("from", "type", "to", "note")} for r in rows] if not args.json else rows
        elif args.command == "entities":
            rows = vault.entities(type=args.type)
            if not args.json:
                rows = [{"name": r["name"], "types": r["types"], "notes": len(r["notes"])} for r in rows]
        else:
            if args.filter:
                raw = args.filter
                if raw.startswith("@"):
                    raw = Path(raw[1:]).read_text(encoding="utf-8")
                query = _json.loads(raw)
                if args.query:
                    query = {**parse(args.query), **query}
            else:
                query = parse(args.query)
            if args.explain:
                print(_json.dumps(canonical(query), ensure_ascii=False, indent=2))
                return 0
            if args.count:
                print(vault.count(query))
                return 0
            fields = [f.strip() for f in args.fields.split(",") if f.strip()]
            rows = vault.query(query, fields=fields, order_by=args.order_by, limit=args.limit)
            if not rows:
                from .query.suggest import query_hints
                hints = query_hints(vault, query)
    except (QueryError, ValueError, FileNotFoundError, KeyError, sqlite3.Error, RuntimeError) as exc:
        print(f"mosaix {args.command}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(_json.dumps(rows, ensure_ascii=False, indent=2, default=str))
    else:
        print(_table(rows))
        if args.command == "query":
            print(f"\n{len(rows)} note(s)")
    for h in hints:   # on stderr: stdout stays the rows, for scripts
        print(f"try: {h}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    main()
