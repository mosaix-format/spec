"""Run the retrieval test on the private fixed vault and write the rankings (private output).

Needs the private inputs, none of which is in this repository:
  --bench   the private bench folder (bench/test_set of the vault repo): the frozen questions
            (ricerca_modelli.SETS), the relevance labels and the embedding cache
  --vault   the fixed vault (bench/test_set/vault_fisso/2026-10-03_r140_r143, 3,291 notes)
  VAULT_MCP_REPO  a checkout of the vault MCP server at the measured commit (3bdd5de): its card
            builder, BM25 index and ranking (note_cards, index, note_search) decide every order.

No network call: every embedding (cards and questions, openai/text-embedding-3-large) comes from
the cache, and the run stops if one is missing instead of paying for it.

Methods (all over the same 3,288 cards: the vault's notes minus its system notes):
  bm25                  keywords only: the server's BM25 index (body + metadata), best chunk per note
  embeddings            cosine of the question with each note's card (title, summary, keywords,
                        entities), nothing else
  embeddings+structure  the same plus the structure boost (best neighbour: parent, children, dossier)
  mosaix                the server's full ranking as published: structure, variants under their
                        family, keywords only when the question holds a code, exact-key and
                        whole-question rules

Output (--out, private): questions.json, labels.json, targets.json, rankings.json, run.json. Then score_retrieval.py
(aggregates) and anonymize_questions.py (public question list, leak check).

Usage:
  VAULT_MCP_REPO=<vault-mcp at 3bdd5de> python run_private.py --bench <bench/test_set> \
      --vault <vault_fisso/2026-10-03_r140_r143> --out <private folder>
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

MODEL = "openai/text-embedding-3-large"
MAX_CHARS = 6000          # the bench embeds the first 6,000 characters of a text (cache key below)
TOP = 10
SET_NAMES = {"prodotto": "product", "panorama": "overview"}


def load_vault(vault: Path) -> dict[str, str]:
    out = {}
    for f in glob.glob(str(vault / "**" / "*.md"), recursive=True):
        rel = os.path.relpath(f, vault).replace("\\", "/")
        if not rel.startswith("_meta/imports/"):
            out[rel] = Path(f).read_text(encoding="utf-8")
    return out


def cache_key(text: str) -> str:
    return hashlib.sha256((MODEL + "|" + text[:MAX_CHARS]).encode("utf-8")).hexdigest()[:20]


def vectors(texts: list[str], cache) -> np.ndarray:
    keys = [cache_key(t) for t in texts]
    missing = sum(k not in cache for k in keys)
    if missing:
        sys.exit(f"{missing} texts not in the embedding cache for {MODEL}: stopping (no paid calls)")
    m = np.stack([cache[k] for k in keys]).astype(np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


def git_head(path: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown (not a git checkout)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bench", required=True)
    ap.add_argument("--vault", required=True)
    ap.add_argument("--labels", default="", help="default: <bench>/runs/ricerca/etichette_claude_moc.json")
    ap.add_argument("--cache", default="", help="default: <bench>/runs/ricerca/emb_mistral.npz")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    bench, vault, out = Path(a.bench), Path(a.vault), Path(a.out)
    vm = os.environ.get("VAULT_MCP_REPO")
    if not vm:
        sys.exit("VAULT_MCP_REPO is not set (vault MCP server checkout at the measured commit)")
    os.environ.setdefault("VAULT_MCP_EMBEDDINGS", "0")      # the server must not load a local model
    sys.path[:0] = [vm] + [str(Path(vm) / "vendors" / p) for p in ("slim_obs", "slim_llm", "slim_types")]
    sys.path.insert(0, str(bench))
    import ricerca_modelli as rm                              # private: the frozen question sets
    from vault_mcp import config, note_cards, note_search
    from vault_mcp.index import VaultIndex
    from vault_mcp.notes import build_graph

    files = load_vault(vault)
    cards = note_cards.build_cards(files)
    graph = build_graph({p: t for p, t in files.items() if p.endswith(".md")})
    neigh = note_cards.neighbours(cards, graph)
    parents = note_cards.variant_parents(cards) if hasattr(note_cards, "variant_parents") else None
    idx = VaultIndex(slug="retrieval", index_dir=Path(tempfile.mkdtemp(prefix="retrieval-")))
    idx.reindex(files, head="local")

    z = np.load(a.cache or bench / "runs" / "ricerca" / "emb_mistral.npz")
    cache = {k: z[k] for k in z.files}
    paths = sorted(cards)
    card_set = set(paths)
    S = vectors([cards[p].text for p in paths], cache)

    questions, texts, targets = {}, [], {}
    for name, (it, en, tt) in rm.SETS.items():
        for q_it, q_en, t in zip(it, en, tt):
            qid = str(len(texts))                             # the labels' numbering: 0..55 in set order
            questions[qid] = {"set": SET_NAMES[name], "text_it": q_it, "text_en": q_en}
            targets[qid] = t                                  # hand targets, written with the questions
            texts.append(q_it)
    Q = vectors(texts, cache)

    rankings: dict[str, dict[str, list[str]]] = {m: {} for m in ("bm25", "embeddings", "embeddings+structure",
                                                                  "mosaix")}
    with_code = 0
    for n, (q, qv) in enumerate(zip(texts, Q)):
        qid = str(n)
        cos = dict(zip(paths, (S @ qv).tolist()))
        kw = {}
        for i, s in idx.search_bm25(q, limit=500, kinds=("note",)):
            p = idx.chunks[i].path
            if p in card_set and s > kw.get(p, 0.0):
                kw[p] = s
        rankings["bm25"][qid] = [p for p, _ in sorted(kw.items(), key=lambda x: -x[1])[:TOP]]
        rankings["embeddings"][qid] = [p for p, _ in sorted(cos.items(), key=lambda x: -x[1])[:TOP]]
        boosted = note_search.structure_boost(note_search.minmax(cos), neigh, config.PESO_STRUTTURA)
        rankings["embeddings+structure"][qid] = [p for p, _ in sorted(boosted.items(), key=lambda x: -x[1])[:TOP]]
        codes = note_search.codes_in(q)
        keyword = exact = None
        if codes:
            with_code += 1
            exact = {p for p, c in cards.items() if c.exact_keys & set(codes)}
            keyword = note_search.keyword_scores(idx, q, card_set)
        extra = {"parents": parents} if parents is not None else {}
        ranked = note_search.rank(cos, neighbours=neigh, keyword=keyword, exact=exact,
                                  whole=note_search.whole_query_matches(q, cards), **extra)
        rankings["mosaix"][qid] = [p for p, _ in ranked[:TOP]]

    labels = json.loads(Path(a.labels or bench / "runs" / "ricerca" / "etichette_claude_moc.json")
                        .read_text(encoding="utf-8"))
    run = {"vault_notes": len(files), "cards": len(cards), "questions": len(texts),
           "questions_with_code": with_code, "embedding_model": MODEL, "vault_mcp_commit": os.environ.get("VAULT_MCP_COMMIT") or git_head(Path(vm)),
           "structure_weight": config.PESO_STRUTTURA, "code_keyword_weight": config.PESO_CODICI,
           "labelled_notes": sum(len(v) for v in labels.values())}
    out.mkdir(parents=True, exist_ok=True)
    for name, data in (("questions.json", questions), ("labels.json", labels), ("rankings.json", rankings),
                       ("targets.json", targets),
                       ("run.json", run)):
        (out / name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(run, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
