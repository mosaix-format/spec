"""The search a subagent runs itself in a local run with self-search (local_runs.py export
--self-search): steps 2 and 3 of the pipeline (search, then the format's read) for the cell's
vault, the same command for every format.

  python vault_search.py --cell <export dir> --turn ch01-t03 --query "<item name or code>" \\
      --attribute "<attribute, or empty>"

It prints what the vault's read gives (the context), and appends the call to
<cell>/<chain>/searches.jsonl, so the run's score knows what the model was given.

A Mosaix cell exported with --access schema has the vault's meta note in its instructions and
lets the model choose what it reads, with the Mosaix query (RFC 0002):

  python vault_search.py --cell <dir> --turn sc01-t07 --query "<words>" --fields "type,status,..."
  python vault_search.py --cell <dir> --turn sc01-t07 --where "<one-line query>" --fields "..."

--query searches the text as every cell does (top 5) and reads the fields named of the notes
found; --where filters the notes with the query (30 at most). The rows are printed as text
(vaultread.mx_rows; JSON in exports made before 2026-12-15). Without --fields a note found is read
directly: its body, with status, source, catalogues and any conflict (vaultread.mx_lite); the
other metadata are reached only by naming them in --fields.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WHERE_LIMIT = 30
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))
sys.path.insert(0, str(HERE))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cell", type=Path, required=True)
    ap.add_argument("--turn", required=True)
    ap.add_argument("--query", default="")
    ap.add_argument("--attribute", default="")
    ap.add_argument("--fields", default="", help="schema cells: the fields to read, comma separated")
    ap.add_argument("--where", default="", help="schema cells: a one-line Mosaix query instead of --query")
    a = ap.parse_args()
    from run_vault import VaultReader
    from vaultread import ATTRIBUTES, mx_lite, mx_rows
    meta = json.loads((a.cell / "export.json").read_text(encoding="utf-8"))
    attr = a.attribute.strip() if a.attribute.strip() in ATTRIBUTES else None
    schema = meta["access"] == "schema"
    if not (a.query.strip() or (schema and a.where.strip())):
        raise SystemExit("--query is required" + (" (or --where)" if schema else ""))
    render = meta.get("render", "json")            # exports before the text render printed JSON
    vr = VaultReader(Path(meta["vaults"]) / meta["vault"], Path(meta["corpus"]), meta["vault"],
                     "fields" if schema else meta["access"], render=render)
    fields = [f.strip() for f in a.fields.split(",") if f.strip() and f.strip() not in ("path", "title")]
    error = None
    if schema:
        try:
            lite = render != "json" and not fields           # a note read directly: body + lite fields
            if render == "lean":                              # the library's text for models
                from mosaix.read import default_status, note_text, rows_text
                v = vr.reader.v
                if a.where.strip():
                    rows = v.query(a.where, fields=fields or ["status"], limit=WHERE_LIMIT)
                    ctx = rows_text(rows)
                else:
                    hits, _ = vr.index.search(a.query, vr.top)
                    stems = [Path(h["id"]).stem for h in hits]
                    ctx = note_text(v, stems, fields=("status", "source_ref", "cataloghi"), exact=a.query) \
                        if lite else rows_text(v.query({"paths": stems}, fields=fields),
                                               exact=a.query)
            elif a.where.strip():
                rows = vr.reader.v.query(a.where, fields=fields or (["status"] if lite else []), limit=WHERE_LIMIT)
                ctx = mx_rows(rows, render)
            else:
                hits, _ = vr.index.search(a.query, vr.top)
                stems = [Path(h["id"]).stem for h in hits]
                ctx = mx_lite(vr.reader.v, vr.vault, stems) if lite else \
                    mx_rows(vr.reader.v.query({"paths": stems}, fields=fields), render)
        except Exception as exc:                      # a query the model wrote wrong: say so, as the CLI does
            error = f"{type(exc).__name__}: {exc}"
            ctx = ""
    else:
        ctx, _, _ = vr.context(a.query, attr)
    chain = a.turn.split("-")[0]
    rec = {"turn": a.turn, "query": a.query, "attribute_given": a.attribute, "attribute": attr,
           "context": ctx, "t": round(time.time(), 2)}
    if schema:
        rec.update(fields=fields, where=a.where, error=error)
    with (a.cell / chain / "searches.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if error:
        sys.stdout.reconfigure(encoding="utf-8")
        print(f"query error: {error}")
        return
    sys.stdout.reconfigure(encoding="utf-8")
    print(ctx if ctx.strip() else "(nothing found)")


if __name__ == "__main__":
    main()
