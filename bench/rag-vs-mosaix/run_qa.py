"""Run the question set through one arm, once. Writes runs/<name>/{manifest.json, answers.jsonl, summary.json}.

Protocol rules enforced here (PROTOCOL.md):
- a run name is used once (no reruns "to see if it improves");
- the benchmark code must be committed (the commit goes in the manifest), unless --dry-run;
- the corpus and question set hashes go in the manifest;
- a paid run needs --i-have-approval (the budget is agreed with the owner before spending).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from agents import DirectMosaix, FileTools, MosaixTools, PipelineMosaix, PreRetrievalMosaix, answer  # noqa: E402
from llm import OpenAIChat, Usage  # noqa: E402
from rag import RagIndex  # noqa: E402
from score import load_questions, questions_file, score_run  # noqa: E402


def git_state() -> tuple[str, bool]:
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain", "--", "."], cwd=HERE, text=True).strip())
        return commit, dirty
    except Exception:
        return "unknown", True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--arm", choices=["rag", "rag-agent", "rag-joined", "rag-joined-agent", "rag-vault", "mosaix", "mosaix-direct", "mosaix-preretrieval",
                                         "mosaix-pipeline", "files-agent"], required=True)
    ap.add_argument("--driver", choices=["heuristic", "llm"], default="heuristic")
    ap.add_argument("--model", default="")
    ap.add_argument("--embedding", default="tfidf", help="tfidf | openai:<model>")
    ap.add_argument("--price-in", type=float, default=0.0, help="$ per 1M input tokens")
    ap.add_argument("--price-out", type=float, default=0.0, help="$ per 1M output tokens")
    ap.add_argument("--price-emb", type=float, default=0.0, help="$ per 1M embedding tokens")
    ap.add_argument("--questions", choices=["direct", "vague", "followup"], default="direct",
                    help="question set: direct (names the item), vague, followup (make_variants.py)")
    ap.add_argument("--read", choices=["full", "lean"], default="full",
                    help="what the Mosaix arms read: full (JSON, whole frontmatter) or lean (text, lite read_note, #60)")
    ap.add_argument("--vault", default=None,
                    help="rag-vault only: the vault to export (default: the corpus's own), or `reconcile` to "
                         "build it here from the raw sources with mosaix reconcile")
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="only the first N questions (smoke test)")
    ap.add_argument("--name", required=True)
    ap.add_argument("--runs-dir", type=Path, default=HERE / "runs")
    ap.add_argument("--dry-run", action="store_true", help="allow uncommitted code; mark the run as a dry run")
    ap.add_argument("--pilot", action="store_true",
                    help="a model run that is not counted under the protocol: allowed on uncommitted code, "
                         "recorded as counted: false (use it instead of --dry-run for paid pilots)")
    ap.add_argument("--i-have-approval", action="store_true")
    a = ap.parse_args()

    run_dir = a.runs_dir / a.name
    if run_dir.exists():
        raise SystemExit(f"{run_dir} exists: a run is done once")
    commit, dirty = git_state()
    if dirty and not (a.dry_run or a.pilot):
        raise SystemExit("benchmark code has uncommitted changes: commit first, or use --dry-run / --pilot")
    paid = a.driver == "llm" or a.embedding != "tfidf"
    if paid and not a.i_have_approval:
        raise SystemExit("this run calls paid APIs: agree the budget first, then pass --i-have-approval")

    corpus_manifest = json.loads((a.corpus / "corpus.json").read_text(encoding="utf-8"))
    qtext = questions_file(a.corpus, a.questions).read_bytes()
    qs = list(load_questions(a.corpus, a.questions).values())
    if a.limit:
        qs = qs[:a.limit]

    rag = mosaix = client = direct = files = pre = pipe = None
    join_stats = None
    t0 = time.time()
    import_usage = Usage()
    if a.arm.startswith("rag"):
        chunks = None
        if "joined" in a.arm:                       # the control: RAG given the reconciled table
            from joined import joined_chunks
            chunks, join_stats = joined_chunks(a.corpus)
        elif a.arm == "rag-vault":                  # plain RAG over `mosaix export --chunks`
            from vault_store import vault_chunks
            chunks, join_stats = vault_chunks(a.corpus, a.vault)
        rag = RagIndex(a.corpus, a.embedding, chunks=chunks)
        import_usage = rag.import_usage
    elif a.arm == "files-agent":
        files = FileTools(a.corpus / "raw")
    else:
        mosaix = MosaixTools(a.corpus / "vault", read=a.read)
        if a.arm == "mosaix-direct":
            direct = DirectMosaix(mosaix)
        elif a.arm in ("mosaix-preretrieval", "mosaix-pipeline"):
            pre = PreRetrievalMosaix(mosaix, a.corpus, a.embedding)
            import_usage = pre.import_usage
            if a.arm == "mosaix-pipeline":
                pipe = PipelineMosaix(pre)
    import_seconds = time.time() - t0
    if a.driver == "llm":
        client = OpenAIChat(model=a.model)

    run_dir.mkdir(parents=True)
    manifest = {
        "name": a.name, "arm": a.arm, "driver": a.driver, "model": a.model,
        "reasoning": client.reasoning if client else None, "embedding": a.embedding,
        "read": a.read, "k": a.k, "max_turns": a.max_turns, "prices_per_mtok": {"in": a.price_in, "out": a.price_out,
                                                                 "emb": a.price_emb},
        "commit": commit, "dirty": dirty, "dry_run": a.dry_run, "pilot": a.pilot,
        "counted": not (dirty or a.dry_run or a.pilot), "join": join_stats,
        "corpus_vault_sha256": corpus_manifest["vault_sha256"],
        "corpus_raw_sha256": hashlib.sha256(json.dumps(corpus_manifest["sha256"], sort_keys=True).encode()).hexdigest(),
        "question_set": a.questions,
        "questions_sha256": hashlib.sha256(qtext).hexdigest(), "questions": len(qs),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "import": {**import_usage.as_dict(), "build_seconds": round(import_seconds, 2)},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    total = Usage()
    with (run_dir / "answers.jsonl").open("w", encoding="utf-8") as f:
        for i, q in enumerate(qs, 1):
            rec = answer(a.arm, a.driver, q, rag=rag, mosaix=mosaix, client=client, k=a.k, max_turns=a.max_turns,
                         direct=direct, files=files, pre=pre, pipe=pipe)
            total.add(Usage(**{k: v for k, v in rec["usage"].items()}))
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0:
                print(f"{i}/{len(qs)}", file=sys.stderr)
    summary = score_run(a.corpus, run_dir)
    summary["usage_total"] = total.as_dict()
    summary["cost_questions_usd"] = round(total.cost(a.price_in, a.price_out), 4)
    summary["cost_import_usd"] = round(import_usage.input_tokens / 1e6 * a.price_emb, 4)
    summary["cost_per_question_usd"] = round(summary["cost_questions_usd"] / max(1, len(qs)), 5)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
