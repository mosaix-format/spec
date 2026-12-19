"""Runs answered by Claude Code subagents instead of a paid API (PROTOCOL.md, section 6, "Local
runs"). Two steps around the subagents:

  export   writes, for one cell (vault, access, set), what each question puts in front of the
           answering model: the instructions (agents.SYSTEM), the context read from the vault and
           the question. Single questions go in batch files of --batch questions; a chain goes in
           one folder, one file per turn (t01.md ...), to be read in order as one conversation.
  collect  reads the subagents' answers back, builds a run folder like run_vault.py's
           (manifest, answers.jsonl, scores.jsonl, summary.json) and scores it with the same code.

What differs from a run of run_vault.py, and is written in the manifest:
- the query agent is the stand-in of the heuristic driver (query_of / attribute_of; in a chain
  the item and attribute of the gold), so the read is the same for every model: what is measured
  is the format's read and the answer;
- the answering model is a subagent with its own system prompt (Claude Code's) on top of the
  instructions; it is the same for every vault;
- single questions are answered in batches, one after the other in the same conversation, each
  from its own context block; a chain is answered turn by turn in one conversation, as in the
  chain runs;
- tokens are estimated (llm.estimate_tokens), not read from an API: the cost of the plan is not
  in dollars.

Usage:
  python local_runs.py export --vaults vaults-synth --corpus <corpus> --vault MX --access fields \\
      --questions vague --out <dir>
  python local_runs.py collect --export <dir> --model sonnet --name sub-sonnet-MX-fields-vague-r1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rag-vs-mosaix"))
sys.path.insert(0, str(HERE))

from agents import SYSTEM, parse_answer  # noqa: E402
from llm import Usage, estimate_tokens  # noqa: E402
from run_vault import CHAINS, PROVENANCE, VaultReader, git_state, load_set, score  # noqa: E402
from vaultread import attribute_of, query_of  # noqa: E402

RULES = """You are the answering model of a benchmark. Answer every question only from the Context
given with it (in a conversation, also from what was said and given before in it). Do not use
anything else you know. Each answer ends with the JSON block the instructions ask for."""


SEARCH_RULES = """Before you answer a turn, find what it asks in the vault with the search command below,
run with the Bash tool: one search per item the turn asks about (a comparison of three items
needs three), plus one more at most if a search finds nothing useful.
  python "{script}" --cell "{cell}" --turn <turn id> --query "<item name or code>" --attribute "<attribute>"
where <attribute> is the attribute asked, written exactly as one of: {attrs}; or empty.
It prints what the vault gives for that item and attribute; answer from it and from the
conversation so far. Run no other command."""


FAMILY_RULE = """A question about every item of a family may use 12 searches at most."""

SCHEMA_RULES = """Before you answer a turn, read what it asks from the vault with the command below, run with
the Bash tool. The vault is a Mosaix vault: every note has a frontmatter of fields, and the
vault's meta note, printed after these rules, declares them (domain_keys, with their types, and
the reliability key). Every note also has the core fields of the format: type, status,
source_ref (the source record the note was made from), values_by_source (the value each source
gives, where the vault keeps more than one), summary, links, relations. Choose the fields the
turn needs; title and path always come.
  python "{script}" --cell "{cell}" --turn <turn id> --query "<item name or code>" --fields "<f1,f2,...>"
searches the text (the 5 best notes) and reads those fields of the notes found;
  python "{script}" --cell "{cell}" --turn <turn id> --where "<query>" --fields "<f1,f2,...>"
reads those fields of every note the query matches (30 at most). The query is Mosaix's one-line
syntax: key:value, key>value, key>=value, key<value, -key:value for "not", quoted values with
spaces, e.g. type:item family:ABC weight_kg_m>1.5 .
One search per item the turn asks about (a comparison of three items needs three; --where counts
as one), plus one more at most if a search finds nothing useful. {family}
Answer from what it prints and from the conversation so far. Run no other command.

Meta note of the vault:

{meta}"""

# the same rules for exports that print text (2026-12-15): a note read directly gives its body and
# the few fields an answer needs; every other field is reached only by naming it
SCHEMA_RULES_TEXT = """Before you answer a turn, read what it asks from the vault with the command below, run with
the Bash tool. The vault is a Mosaix vault: every note has a body, as a person reads it, and a
frontmatter of fields, which the vault's meta note, printed after these rules, declares
(domain_keys, with their types, and the reliability key); the core fields of the format are
type, status, source_ref (the source record the note was made from), values_by_source (the value
each source gives, where the sources disagree), summary, links, relations.
  python "{script}" --cell "{cell}" --turn <turn id> --query "<item name or code>"
searches the text (the 5 best notes) and prints each note found as a person reads it: its body,
then its status, its source, the catalogues that print it and, if the sources disagree, each
value with its source;
  python "{script}" --cell "{cell}" --turn <turn id> --query "<item name or code>" --fields "<f1,f2,...>"
prints instead only the fields named of the notes found, one line per note. Choose the fields
the turn needs; title and path always come;
  python "{script}" --cell "{cell}" --turn <turn id> --where "<query>" --fields "<f1,f2,...>"
prints those fields of every note the query matches (30 at most). The query is Mosaix's one-line
syntax: key:value, key>value, key>=value, key<value, -key:value for "not", quoted values with
spaces, e.g. type:item family:ABC weight_kg_m>1.5 .
One search per item the turn asks about (a comparison of three items needs three; --where counts
as one), plus one more at most if a search finds nothing useful. {family}
Answer from what it prints and from the conversation so far. Run no other command.

Meta note of the vault:

{meta}"""

# lean reads (2026-12-18, issue #60, mosaix.read): the library's text for models. Same commands;
# what they print leaves out what the model can assume or did not ask for
SCHEMA_RULES_LEAN = SCHEMA_RULES_TEXT.replace(
    "One search per item",
    "What they print: a note read directly without status has the default status; values_by_source\n"
    "shows only the attributes you asked for, when you asked for some, and none when they agree;\n"
    "when --query is exactly a note's name, that note is printed in full and the other notes found\n"
    "by their names only.\n"
    "One search per item")
assert SCHEMA_RULES_LEAN != SCHEMA_RULES_TEXT

# --where-hint (2026-12-19): a local 9B model with the lean rules wrote no --where and searched a
# family code as text for filter turns, which prints 5 notes; the hint says which command a
# condition over many items needs. Mosaix's own query, so only the schema exports get it.
WHERE_HINT = (
    "A turn about every item that meets a condition (a family, a size, a value above or below a\n"
    "limit) is one --where search: --query prints 5 notes at most and misses the rest.\n"
    "One search per item")


def user_text(q: dict, ctx: str) -> str:
    hist = "".join(f"{m['role']}: {m['content']}\n" for m in q.get("history") or [])
    said = f"Conversation so far:\n{hist}\n" if hist else ""
    return f"Context:\n{ctx}\n\n{said}Question: {q['question']}"


def export(a) -> None:
    out: Path = a.out
    if out.exists():
        raise SystemExit(f"{out} exists")
    qs, raw = load_set(a.corpus, a.questions, a.provenance_file, a.chains_file)
    if a.limit:
        qs = qs[:a.limit]
    if a.access == "schema" and a.vault not in ("MX", "MXp"):
        raise SystemExit("--access schema is for the Mosaix vaults")
    if a.meta_note and a.access != "schema":
        raise SystemExit("--meta-note is for --access schema")
    if a.where_hint and a.access != "schema":
        raise SystemExit("--where-hint is for --access schema")
    if a.access == "schema" and not a.self_search:
        raise SystemExit("--access schema needs --self-search")
    vr = VaultReader(a.vaults / a.vault, a.corpus, a.vault, "fields" if a.access == "schema" else a.access,
                     render=a.render)
    vman = json.loads((a.vaults / "manifest.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True)
    head = f"# Instructions\n\n{SYSTEM}\n\n{RULES}\n"
    if a.self_search:
        if not a.questions.endswith(("chains", "chains-fresh")):
            raise SystemExit("--self-search is for the chains")
        from vaultread import ATTRIBUTES
        family = FAMILY_RULE if a.questions.startswith("schema-chains") else ""
        if a.access == "schema":
            note_file = a.meta_note or a.vaults / a.vault / "_meta" / "Conventions.md"
            note = note_file.read_text(encoding="utf-8")
            if a.render == "lean":                  # the meta note as the library serves it to a model
                if a.meta_note:
                    raise SystemExit("--meta-note is not read with --render lean")
                from mosaix.read import meta_text
                note = meta_text(vr.reader.v)
            rules = {"json": SCHEMA_RULES, "lean": SCHEMA_RULES_LEAN}.get(a.render, SCHEMA_RULES_TEXT)
            if a.where_hint:
                rules = rules.replace("One search per item", WHERE_HINT, 1)
            head += "\n" + rules.format(script=HERE / "vault_search.py", cell=out.resolve(),
                                               family=family, meta=note.strip()) + "\n"
        else:
            head += "\n" + SEARCH_RULES.format(script=HERE / "vault_search.py", cell=out.resolve(),
                                               attrs="; ".join(ATTRIBUTES)) + (" " + family if family else "") + "\n"
    items, tasks = [], []
    if a.questions.endswith(("chains", "chains-fresh")):
        for c in qs:
            d = out / c["id"]
            d.mkdir()
            for t in c["turns"]:
                if a.self_search:
                    ctx, text = "", f"Turn id: {t['id']}\n\nQuestion: {t['question']}"
                else:
                    ctx, _, _ = vr.context(f"{t['sku']} {t['attribute']}", t["attribute"])
                    text = user_text(t, ctx)
                (d / f"t{t['turn']:02d}.md").write_text((head + "\n" if t["turn"] == 1 else "") +
                                                         f"# Turn {t['turn']}\n\n{text}\n", encoding="utf-8")
                items.append({"id": t["id"], "chain": c["id"], "turn": t["turn"], "context": ctx, "user": text})
            tasks.append({"kind": "chain", "dir": str(d), "turns": len(c["turns"])})
    else:
        for i in range(0, len(qs), a.batch):
            part, blocks = qs[i:i + a.batch], []
            for q in part:
                ctx, _, _ = vr.context(query_of(q), attribute_of(q["question"]))
                text = user_text(q, ctx)
                blocks.append(f"## Question {q['id']}\n\n{text}\n")
                items.append({"id": q["id"], "context": ctx, "user": text})
            f = out / f"batch{i // a.batch + 1:02d}.md"
            f.write_text(head + "\n" + "\n".join(blocks), encoding="utf-8")
            tasks.append({"kind": "batch", "file": str(f), "ids": [q["id"] for q in part]})
    meta = {"vault": a.vault, "access": a.access, "question_set": a.questions,
            "questions_sha256": hashlib.sha256(raw).hexdigest(),
            "vault_sha256": vman["vaults"][a.vault]["sha256"],
            "corpus_vault_sha256": json.loads((a.corpus / "corpus.json").read_text(encoding="utf-8"))["vault_sha256"],
            "limit": a.limit, "self_search": a.self_search, "render": a.render,
            "where_hint": a.where_hint, "tasks": tasks,
            "meta_note": ({"file": str(a.meta_note), "sha256": hashlib.sha256(a.meta_note.read_bytes()).hexdigest()}
                          if a.meta_note else None),
            "vaults": str(a.vaults.resolve()), "corpus": str(a.corpus.resolve())}
    (out / "export.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "items.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items),
                                     encoding="utf-8")
    print(json.dumps({"tasks": len(tasks), "questions": len(items), "dir": str(out)}))


def read_answers(task: dict) -> dict[str, str]:
    """batchNN.answers.jsonl ({"id", "reply"} per line) or, for a chain, aNN.json per turn."""
    if task["kind"] == "batch":
        f = Path(task["file"]).with_suffix(".answers.jsonl")
        if not f.exists():
            return {}
        out = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[r["id"]] = r["reply"] if isinstance(r["reply"], str) else json.dumps(r["reply"])
        return out
    out = {}
    for f in sorted(Path(task["dir"]).glob("a*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        out[r["id"]] = r["reply"] if isinstance(r["reply"], str) else json.dumps(r["reply"])
    return out


def collect(a) -> None:
    meta = json.loads((a.export / "export.json").read_text(encoding="utf-8"))
    items = [json.loads(x) for x in (a.export / "items.jsonl").read_text(encoding="utf-8").splitlines()]
    run_dir = a.runs_dir / a.name
    if run_dir.exists():
        raise SystemExit(f"{run_dir} exists: a run is done once")
    replies: dict[str, str] = {}
    for t in meta["tasks"]:
        replies.update(read_answers(t))
    missing = [x["id"] for x in items if x["id"] not in replies]
    qs, _ = load_set(a.corpus, meta["question_set"], a.provenance_file, a.chains_file)
    by_id = {t["id"]: t for c in qs for t in c["turns"]} if meta["question_set"].endswith(("chains", "chains-fresh")) else \
        {q["id"]: q for q in qs}
    searched: dict[str, list[dict]] = {}                 # self-search: the searches of each turn
    if meta.get("self_search"):
        for t in meta["tasks"]:
            f = Path(t["dir"]) / "searches.jsonl"
            for line in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []):
                srch = json.loads(line)
                searched.setdefault(srch["turn"], []).append(srch)
    recs, convo = [], {}
    for x in items:
        trace = [{"tool": "standin"}]
        if meta.get("self_search"):
            ss = searched.get(x["id"], [])
            x = {**x, "context": "\n\n".join(s_["context"] for s_ in ss)}
            x["user"] += "\n" + x["context"]
            if meta["access"] == "schema":                # no attribute argument: the fields chosen instead
                args = {"query": " ".join(f"{s_['query']} {s_.get('where') or ''}".strip() for s_ in ss),
                        "fields": [s_.get("fields") for s_ in ss], "where": [s_.get("where") for s_ in ss],
                        "errors": sum(bool(s_.get("error")) for s_ in ss)} if ss else {}
            else:
                args = {"query": " ".join(s_["query"] for s_ in ss), "attribute": ss[-1]["attribute"]} if ss else {}
            trace = [{"tool": "vault_search", "args": args, "searches": len(ss)}]
        reply = replies.get(x["id"], "")
        hist = convo.get(x.get("chain"), "")
        u = Usage(estimate_tokens(SYSTEM + RULES + hist + x["user"]), estimate_tokens(reply), 1, 0.0, True)
        if x.get("chain"):
            convo[x["chain"]] = hist + x["user"] + reply
        rec = {"id": x["id"], "driver": f"subagent:{a.model}", "reply": reply, "answer": parse_answer(reply),
               "context": x["context"], "usage": u.as_dict(), "search_usage": Usage().as_dict(),
               "trace": trace, "missing": x["id"] in missing}
        if x.get("chain"):
            rec.update(chain=x["chain"], turn=x["turn"])
        recs.append(rec)
    commit, dirty = git_state()
    run_dir.mkdir(parents=True)
    manifest = {"name": a.name, **{k: v for k, v in meta.items() if k != "tasks"},
                "orchestration": "pipeline",
                "query_agent": "the subagent, with vault_search.py" if meta.get("self_search") else "standin", "driver": f"subagent:{a.model}",
                "model": a.model, "answering": "Claude Code subagent, batches" if not meta["question_set"].endswith(("chains", "chains-fresh"))
                else "Claude Code subagent, one conversation per chain",
                "tool_uses_checked": a.tool_uses_checked, "export": str(a.export.resolve()), "commit": commit, "dirty": dirty,
                "questions": len(items), "missing": len(missing),
                "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (run_dir / "answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs),
                                           encoding="utf-8")
    rows, summary = score(by_id, recs)
    (run_dir / "scores.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    summary["missing"] = len(missing)
    summary["tokens_estimated"] = True
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--vaults", type=Path, required=True)
    e.add_argument("--vault", required=True)
    e.add_argument("--access", choices=["fields", "whole", "schema"], default="fields",
                   help="schema: Mosaix only, with --self-search; the meta note in the instructions and "
                        "the fields chosen by the model")
    e.add_argument("--meta-note", type=Path, default=None,
                   help="schema: the meta note given in place of the vault's (make_meta_note.py)")
    e.add_argument("--batch", type=int, default=25)
    e.add_argument("--limit", type=int, default=0, help="the first N questions or chains")
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--where-hint", action="store_true",
                   help="schema exports: tell the model a condition over many items is one --where search")
    e.add_argument("--render", choices=["lines", "table", "json", "lean"], default="lines",
                   help="how Mosaix records reach the model: text lines or a table, or JSON (exports before "
                        "2026-12-15); lean: the library's text for models (mosaix.read, 2026-12-18)")
    e.add_argument("--self-search", action="store_true",
                   help="chains: the turn files hold only the question; the subagent searches the vault "
                        "itself with vault_search.py")
    c = sub.add_parser("collect")
    c.add_argument("--export", type=Path, required=True)
    c.add_argument("--model", required=True, help="the subagent's model: sonnet | opus | fable")
    c.add_argument("--name", required=True)
    c.add_argument("--runs-dir", type=Path, default=HERE / "runs")
    c.add_argument("--tool-uses-checked", action="store_true",
                   help="every subagent used only the reads and writes of its task")
    for p in (e, c):
        p.add_argument("--corpus", type=Path, required=True)
        p.add_argument("--questions", default="direct", help="export: the set (direct, vague, followup, "
                                                              "provenance, chains)")
        p.add_argument("--provenance-file", type=Path, default=PROVENANCE)
        p.add_argument("--chains-file", type=Path, default=CHAINS)
    a = ap.parse_args()
    export(a) if a.cmd == "export" else collect(a)


if __name__ == "__main__":
    main()
