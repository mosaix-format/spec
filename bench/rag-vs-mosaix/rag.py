"""The RAG arm's store: the raw documents, chunked and embedded, as a standard pipeline does.

- ERP API records: one chunk per record (the JSON as text, as a JSON loader gives it).
- Catalogue: recursive character split, 1,500 characters with 200 of overlap (~400 tokens),
  on paragraph boundaries first.
- Retrieval: cosine similarity, top-k (default 8).

Embeddings: `tfidf` (local, free, for dry runs and as a lexical baseline) or an OpenAI-compatible
model (`openai:text-embedding-3-large`). The index is cached per corpus hash and model, and its
build cost is the arm's import cost.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

from llm import Usage, embed_openai, estimate_tokens

CHUNK = 1500
OVERLAP = 200
WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")


def split_text(text: str, size: int = CHUNK, overlap: int = OVERLAP) -> list[str]:
    """Recursive character splitter: paragraphs, then lines, then hard cut."""
    def rec(t: str, seps: list[str]) -> list[str]:
        if len(t) <= size:
            return [t]
        if not seps:
            return [t[i:i + size] for i in range(0, len(t), size - overlap)]
        sep, rest = seps[0], seps[1:]
        pieces, cur = [], ""
        for part in t.split(sep):
            cand = cur + (sep if cur else "") + part
            if len(cand) <= size:
                cur = cand
                continue
            if cur:
                pieces.append(cur)
            if len(part) > size:
                pieces += rec(part, rest)
                cur = ""
            else:
                tail = cur[-overlap:] if cur else ""
                cur = (tail + sep + part) if tail and len(tail) + len(part) < size else part
        if cur:
            pieces.append(cur)
        return pieces
    return [p.strip() for p in rec(text, ["\n\n", "\n", " "]) if p.strip()]


def load_chunks(corpus: Path) -> list[dict]:
    chunks = []
    for p in sorted((corpus / "raw" / "erp_api").rglob("*.json")):
        rel = p.relative_to(corpus / "raw").as_posix()
        chunks.append({"id": rel, "doc": rel, "source": "ERP API", "text": p.read_text(encoding="utf-8")})
    cat = (corpus / "raw" / "catalogue-2022.md").read_text(encoding="utf-8")
    for i, c in enumerate(split_text(cat)):
        chunks.append({"id": f"catalogue-2022.md#{i:04d}", "doc": "catalogue-2022.md",
                       "source": "catalogue 2022", "text": c})
    return chunks


def _tokens(t: str) -> list[str]:
    return WORD.findall(t.lower())


class TfidfEmbedder:
    """Sparse TF-IDF with cosine similarity, through an inverted index (no dense matrix)."""

    def fit(self, texts: list[str]) -> None:
        df = Counter()
        toks = [Counter(_tokens(t)) for t in texts]
        for c in toks:
            df.update(c.keys())
        n = len(texts)
        self.idf = {w: math.log((1 + n) / (1 + d)) + 1 for w, d in df.items()}
        self.post: dict[str, list[tuple[int, float]]] = {}
        for i, c in enumerate(toks):
            vec = {w: (1 + math.log(k)) * self.idf[w] for w, k in c.items()}
            norm = math.sqrt(sum(x * x for x in vec.values())) or 1.0
            for w, x in vec.items():
                self.post.setdefault(w, []).append((i, x / norm))
        self.n = n

    def scores(self, q: str) -> np.ndarray:
        c = Counter(_tokens(q))
        vec = {w: (1 + math.log(k)) * self.idf[w] for w, k in c.items() if w in self.idf}
        norm = math.sqrt(sum(x * x for x in vec.values())) or 1.0
        out = np.zeros(self.n, dtype=np.float32)
        for w, x in vec.items():
            for i, y in self.post[w]:
                out[i] += x / norm * y
        return out


class RagIndex:
    def __init__(self, corpus: Path, embedding: str = "tfidf", cache: Path | None = None,
                 chunks: list[dict] | None = None):
        """`chunks` replaces the raw documents' chunks (the vault's notes, for `mosaix-preretrieval`)."""
        self.chunks = load_chunks(corpus) if chunks is None else chunks
        self.embedding = embedding
        self.import_usage = Usage()
        texts = [c["text"] for c in self.chunks]
        if embedding == "tfidf":
            self.emb = TfidfEmbedder()
            self.emb.fit(texts)
            self.import_usage = Usage(sum(map(estimate_tokens, texts)), 0, 0, 0.0, True)
        elif embedding.startswith("openai:"):
            model = embedding.split(":", 1)[1]
            h = hashlib.sha256(("\n\x00".join(texts) + model).encode()).hexdigest()[:16]
            cache = cache or corpus / "_cache"
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", model)   # OpenRouter ids contain "/"
            f = cache / f"emb_{safe}_{h}.npy"
            meta = cache / f"emb_{safe}_{h}.json"
            if f.exists():
                self.matrix = np.load(f)
                self.import_usage = Usage(**json.loads(meta.read_text()))
            else:
                vecs, self.import_usage = embed_openai(texts, model)
                self.matrix = np.array(vecs, dtype=np.float32)
                self.matrix /= np.maximum(np.linalg.norm(self.matrix, axis=1, keepdims=True), 1e-9)
                cache.mkdir(parents=True, exist_ok=True)
                np.save(f, self.matrix)
                meta.write_text(json.dumps(self.import_usage.as_dict()))
            self.model = model
        else:
            raise SystemExit(f"unknown embedding {embedding!r}")

    def search(self, q: str, k: int = 8) -> tuple[list[dict], Usage]:
        if self.embedding == "tfidf":
            scores, u = self.emb.scores(q), Usage(estimate_tokens(q), 0, 0, 0.0, True)
        else:
            vecs, u = embed_openai([q], self.model)
            v = np.array(vecs[0], dtype=np.float32)
            scores = self.matrix @ (v / max(np.linalg.norm(v), 1e-9))
        top = np.argsort(-scores)[:k]
        return [{**self.chunks[i], "score": float(scores[i])} for i in top], u
