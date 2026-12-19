"""Reading tools of `VaultIndex`: search, list_notes, compose and check. A mixin: the state
(`_notes`, `_resolve`, ...) is set up by `VaultIndex` in `vault.py`. Split from there with no
behaviour change."""
from __future__ import annotations

import hashlib
import math

from .safe_io import atomic_write
from .notefile import (
    SEARCH_MODE, dossier_members, is_dossier, is_superseded,
)
from .checks import _reference_checker


class ReadMixin:
    def _search_fusion(self, query: str,
                       include_superseded: bool = False) -> list[dict]:
        """BM25-like fusion search: body + metadata field weighting.

        Three-branch scoring (approximation of production weights):
          - body:     BM25(body_text)        weight 0.55
          - meta:     BM25(summary+keywords) weight 0.25
          - title:    exact/partial match    weight 0.20

        BM25 params: k1=1.5, b=0.75 (standard).
        """
        k1, b = 1.5, 0.75
        q_terms = query.lower().split()
        if not q_terms:
            return []

        # Pre-compute average doc lengths
        body_lengths: list[int] = []
        meta_lengths: list[int] = []
        active_notes: list[tuple[str, dict]] = []

        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            active_notes.append((_rel, n))
            body_lengths.append(len(n["body"].split()))
            fm = n["fm"] or {}
            meta_text = " ".join([
                str(fm.get("summary", "")),
                " ".join(str(k) for k in fm.get("keywords", []) if isinstance(fm.get("keywords"), list)),
                " ".join(str(e.get("name", "")) for e in fm.get("entities", [])
                         if isinstance(e, dict) and isinstance(fm.get("entities"), list)),
            ])
            meta_lengths.append(len(meta_text.split()))

        if not active_notes:
            return []

        N = len(active_notes)
        avgdl_body = sum(body_lengths) / N if N else 1
        avgdl_meta = sum(meta_lengths) / N if N else 1

        def bm25_score(text: str, dl: int, avgdl: float) -> float:
            """BM25 score for all query terms against a text."""
            words = text.lower().split()
            if not words:
                return 0.0
            score = 0.0
            for term in q_terms:
                tf = words.count(term) if len(term) >= 3 else text.lower().count(term)
                if tf == 0:
                    continue
                # IDF approximation: log(N / (df + 0.5)) — estimate df from tf presence
                # Since we compute per-document, use a simplified IDF
                idf = math.log(N + 1)  # constant boost, varies by corpus size
                numerator = tf * (k1 + 1)
                denominator = tf + k1 * (1 - b + b * dl / avgdl)
                score += idf * numerator / denominator
            return score

        results: list[dict] = []
        for idx, (_rel, n) in enumerate(active_notes):
            fm = n["fm"] or {}

            # Branch 1: body (weight 0.55)
            body_score = bm25_score(n["body"], body_lengths[idx], avgdl_body)

            # Branch 2: metadata (weight 0.25)
            meta_text = " ".join([
                str(fm.get("summary", "")),
                " ".join(str(k) for k in fm.get("keywords", []) if isinstance(fm.get("keywords"), list)),
                " ".join(str(e.get("name", "")) for e in fm.get("entities", [])
                         if isinstance(e, dict) and isinstance(fm.get("entities"), list)),
            ])
            meta_score = bm25_score(meta_text, meta_lengths[idx], avgdl_meta)

            # Branch 3: title (weight 0.20)
            title = str(fm.get("title", n["stem"])).lower()
            title_score = 0.0
            for term in q_terms:
                if term in title:
                    title_score += 2.0  # exact substring bonus
                    if title.startswith(term) or f" {term}" in title:
                        title_score += 1.0  # prefix/word-boundary bonus

            # Fusion
            total = body_score * 0.55 + meta_score * 0.25 + title_score * 0.20

            if total > 0:
                results.append({
                    "path": n["rel"],
                    "title": fm.get("title", n["stem"]),
                    "summary": fm.get("summary", ""),
                    "score": round(total, 4),
                    "version": n.get("version"),
                })

        results.sort(key=lambda x: -x["score"])
        return results

    def search(self, query: str, field: str | None = None,
               include_superseded: bool = False) -> list[dict]:
        """Search notes: first the notes the question names by title, `id` or code (step 0, #33,
        `match` says which), then the text ranking of `_search_ranked`. ≤20 results."""
        ranked = self._search_ranked(query, field, include_superseded)
        if field is not None:
            return ranked
        from .resolve import resolve
        named = resolve(self._notes, query, include_superseded, is_superseded)
        if not named:
            return ranked
        by_path = {r["path"]: r for r in ranked}
        first = []
        for rel, how in named:
            n = self._notes[rel]
            fm = n["fm"] or {}
            hit = by_path.pop(rel, None) or {"path": rel, "title": fm.get("title", n["stem"]),
                                             "summary": fm.get("summary", ""), "score": None}
            first.append({**hit, "match": how})
        return (first + [r for r in ranked if r["path"] in by_path])[:20]

    def _search_ranked(self, query: str, field: str | None = None,
                       include_superseded: bool = False) -> list[dict]:
        """Rank notes by text. Mode depends on SEARCH_MODE env var:
          - "reference": substring count across frontmatter fields (original)
          - "fusion": BM25 body + metadata field weighting (Mnemora approximation)

        Returns ≤20 results by score.
        """
        if SEARCH_MODE == "fusion" and field is None:
            return self._search_fusion(query, include_superseded)

        # Original reference search (substring count)
        q = query.lower()
        fields = [field] if field else ["summary", "keywords", "title"]
        results: list[dict] = []

        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            fm = n["fm"] or {}
            score = 0
            for f in fields:
                if f == "title":
                    score += str(fm.get("title", n["stem"])).lower().count(q)
                elif f == "summary":
                    score += str(fm.get("summary", "")).lower().count(q)
                elif f == "keywords":
                    kw = fm.get("keywords", [])
                    if isinstance(kw, list):
                        score += sum(q in str(k).lower() for k in kw)
                elif f == "entities":
                    ents = fm.get("entities", [])
                    if isinstance(ents, list):
                        score += sum(q in str(e.get("name", "")).lower()
                                     for e in ents if isinstance(e, dict))
                elif f == "body":
                    score += n["body"].lower().count(q)
            if score > 0:
                results.append({
                    "path": n["rel"],
                    "title": fm.get("title", n["stem"]),
                    "summary": fm.get("summary", ""),
                    "score": score,
                    "version": n.get("version"),
                })

        results.sort(key=lambda x: -x["score"])
        return results

    def list_notes(self, tag: str | None = None, note_type: str | None = None,
                   include_superseded: bool = False) -> list[dict]:
        """List notes with optional tag/type filter, sorted by updated descending.

        Le note ritirate (R7) restano fuori dal catalogo di default: sono storia. Si
        includono con `include_superseded=True`.
        """
        out: list[dict] = []
        for _rel, n in self._notes.items():
            if not include_superseded and is_superseded(n["stem"], n["fm"]):
                continue
            fm = n["fm"] or {}
            if note_type and str(fm.get("type", "")).lower() != note_type.lower():
                continue
            tags = fm.get("tags", [])
            if isinstance(tags, str):
                tags = [tags]
            if tag and tag not in [str(t) for t in (tags or [])]:
                continue
            out.append({
                "path": n["rel"],
                "title": fm.get("title", n["stem"]),
                "type": fm.get("type", ""),
                "tags": tags or [],
                "updated": str(fm.get("updated", "")),
                "summary": fm.get("summary", ""),
                "version": n.get("version"),
            })
        out.sort(key=lambda x: x["updated"] or "", reverse=True)
        return out

    def compose(self, path: str, mode: str = "text", fragments: list[str] | None = None) -> dict:
        _rel, n = self._resolve(path)
        stem = n["stem"]
        fm = n["fm"] or {}
        dossier = is_dossier(fm)
        if str(fm.get("type", "")).lower() != "document" and not dossier:
            raise ValueError(f"{n['rel']!r} is not type: document nor a dossier")
        # un dossier si compone dai suoi membri risolti (§6.1), non da `fragments` che puo' essere vecchio
        frags = (dossier_members(fm, lambda s: s in self._by_stem) if dossier
                 else fm.get("fragments", []) or [])
        if not frags:
            raise ValueError(f"{n['rel']}: no fragments declared")
        if fragments is not None:
            for f in fragments:
                if f not in frags:
                    raise ValueError(f"Fragment not requested by document: {f!r}")
        target_frags = fragments if fragments is not None else frags
        parts: list[str] = []
        frag_paths: list[str] = []
        frag_meta: list[dict] = []
        total_bytes = 0
        total_words = 0
        for frag_name in target_frags:
            frag_stem = str(frag_name).strip()
            frag_rel = self._resolve_ref(frag_stem)   # ValueError se lo stem e' ambiguo
            if frag_rel is not None:
                frag_n = self._notes[frag_rel]
                frag_paths.append(frag_n["rel"])
                body = frag_n["body"].strip()
                parts.append(body)
                b = len(body.encode("utf-8"))
                w = len(body.split())
                total_bytes += b
                total_words += w
                frag_meta.append({
                    "stem": frag_n["stem"],
                    "rel": frag_n["rel"],
                    "title": (frag_n["fm"] or {}).get("title", frag_n["stem"]),
                    "bytes": b,
                    "words": w,
                })
            elif frag_stem in self._all_stems:
                raise ValueError(f"Fragment {frag_name!r} exists but is in an excluded directory")
            else:
                raise ValueError(f"Fragment not found: {frag_name!r}")
        composed_text = "\n\n---\n\n".join(parts)
        if mode == "text":
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_paths, "composed_text": composed_text}
        if mode == "structure":
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_meta, "total_bytes": total_bytes,
                    "total_words": total_words}
        if mode == "file":
            out_dir = self.root / "_composed"
            out_dir.mkdir(parents=True, exist_ok=True)
            file_path = out_dir / f"{n['stem']}.txt"
            atomic_write(file_path, composed_text)
            return {"path": n["rel"], "title": fm.get("title", n["stem"]),
                    "fragments": frag_paths, "composed_path": str(file_path),
                    "bytes": len(composed_text.encode("utf-8")),
                    "sha256": hashlib.sha256(composed_text.encode("utf-8")).hexdigest()}
        raise ValueError(f"unknown mode: {mode!r}")

    def check(self, path: str | None = None, target: str | None = None) -> dict:
        """Run the §10 conformance check with the reference checker (the library's `mosaix._audit`,
        generated from audit_reference.py): same codes and verdict, 1.x/2.0 by the version the vault
        declares (or `target`). With `path`, only that note's findings (vault-level ones are left out)."""
        _audit = _reference_checker()
        target_rel: str | None = None
        if path:
            try:
                _, n = self._resolve(path)
                target_rel = n["rel"]
            except KeyError:
                raise ValueError(f"Note not found: {path!r}")
        r = _audit.audit(self.root, target=target)
        out: dict[str, list] = {"errors": [], "warnings": [], "info": []}
        for f in r["findings"]:
            if target_rel and f["path"] != target_rel:
                continue
            out[{"error": "errors", "warning": "warnings", "info": "info"}[f["severity"]]].append(
                {"id": f["code"], "message": f["message"]})
        return {**out, "notes_checked": 1 if target_rel else r["notes"], "target": r["target"],
                "declared": r["mosaix"], "would_fail_2_0": r["would_fail_2_0"],
                "conformant": not out["errors"]}
