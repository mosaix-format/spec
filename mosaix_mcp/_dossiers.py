"""Dossier tools of `VaultIndex` (§6.1): list, read, update. A mixin, split from `vault.py`
with no behaviour change."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .notefile import (
    _names, dossier_members, is_dossier, is_superseded, normalise, parse_frontmatter,
)


class DossierMixin:
    def list_dossiers(self, kind: str | None = None) -> list[dict]:
        """I dossier del vault (§6.1): titolo, tipo, criterio, origine, quante note raccolgono, se sono vecchi."""
        out: list[dict] = []
        for _rel, n in self._notes.items():
            fm = n["fm"] or {}
            if not is_dossier(fm) or is_superseded(n["stem"], fm):
                continue
            dos = fm["dossier"]
            if kind and str(dos.get("kind", "")).lower() != kind.lower():
                continue
            crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
            members = dossier_members(fm, lambda s: s in self._by_stem)
            out.append({
                "path": n["rel"], "title": fm.get("title", n["stem"]), "kind": dos.get("kind", ""),
                "basis": dos.get("basis", ""), "origin": dos.get("basis", ""),  # `origin`: 1.x name, kept for clients
                "criterion": crit.get("description", ""),
                "notes": len(members), "stale": set(_names(fm, "fragments")) != set(members),
                "updated": str(fm.get("updated", "")),
            })
        out.sort(key=lambda x: (str(x["kind"]).lower(), str(x["title"]).lower()))
        return out

    def read_dossier(self, path: str) -> dict:
        """Un dossier (§6.1) con le sue note risolte: per ciascuna titolo, path e summary, cosi' una domanda che
        attraversa molte note parte da un gruppo gia' fatto senza leggere i corpi."""
        _rel, n = self._resolve(path)
        fm = n["fm"] or {}
        if not is_dossier(fm):
            raise ValueError(f"{n['rel']!r} is not a dossier (no `dossier` map, §6.1)")
        dos = fm["dossier"]
        members = dossier_members(fm, lambda s: s in self._by_stem)
        notes: list[dict] = []
        for stem in members:
            try:
                rel = self._resolve_ref(stem)
            except ValueError:
                rel = None
            m = self._notes.get(rel) if rel else None
            mfm = (m or {}).get("fm") or {}
            notes.append({"stem": stem, "path": rel, "title": mfm.get("title", stem),
                          "summary": mfm.get("summary", ""), "status": mfm.get("status", "")})
        return {
            "path": n["rel"], "title": fm.get("title", n["stem"]), "summary": fm.get("summary", ""),
            "kind": dos.get("kind", ""), "basis": dos.get("basis", ""), "origin": dos.get("basis", ""), "criterion": dos.get("criterion", {}),
            "added": _names(fm, "added"), "excluded": _names(fm, "excluded"),
            "external_links": _names(fm, "external_links"), "notes": notes,
            "stale": set(_names(fm, "fragments")) != set(members),
        }

    def update_dossier(self, path: str, add: list[str] | None = None, exclude: list[str] | None = None,
                       members: list[str] | None = None, unexclude: list[str] | None = None,
                       remove_added: list[str] | None = None, criterion: str | None = None,
                       basis: str | None = None, supersede: bool = True,
                       recompute: bool = False, if_version: str | None = None) -> dict:
        """Change a dossier (§6.1) and write it as a new version (R7: the previous one is kept as
        `*_superseded.md`, with the same id). `members` replaces the computed list; `add` / `exclude`
        are a person's choices. An exclusion is a decision: `unexclude` exists only for a person's
        explicit request, never for an automated step. `fragments` and `links` are recomputed as
        members + added - excluded, restricted to existing notes, and `members_rev` is refreshed.
        The body is not touched. `recompute=True` sets `members` to the notes that match the
        criterion's `filters` now (RFC 0002 §6), with the query engine; `added` and `excluded`
        are left as they are."""
        with self._lock:
            return self._update_dossier(path, add, exclude, members, unexclude, remove_added,
                                        criterion, basis, supersede, recompute, if_version)

    def _update_dossier(self, path, add, exclude, members, unexclude, remove_added,
                        criterion, basis, supersede, recompute, if_version) -> dict:
        import datetime
        self._begin_write()
        rel, n = self._resolve(path)
        self._check_version(n["path"], rel, if_version)
        if recompute:
            if members is not None:
                raise ValueError("give either members or recompute, not both")
            from .server import _query_engine
            engine = _query_engine()
            try:
                members = engine.Vault(self.root).dossier_members(rel)["computed"]
            except engine.QueryError as exc:
                raise ValueError(str(exc)) from exc
        text = n["path"].read_text(encoding="utf-8")
        raw, body = parse_frontmatter(text)
        if not is_dossier(normalise(dict(raw or {}))):
            raise ValueError(f"{rel!r} is not a dossier (no `dossier` map, §6.1)")
        fm = normalise(dict(raw))
        dos = dict(fm["dossier"])
        dos.pop("_deprecated_origin", None)
        exists = lambda s: s in self._by_stem or s in self._all_stems
        def resolve(names):
            out = []
            for x in names or []:
                x = str(x).strip()
                if x.endswith(".md"):
                    x = Path(x).stem
                if not exists(x):
                    raise ValueError(f"no note named {x!r}")
                out.append(x)
            return out
        cur_members = _names(fm, "members") if "members" in fm else []
        cur_added, cur_excl = _names(fm, "added"), _names(fm, "excluded")
        if members is not None:
            cur_members = resolve(members)
        cur_added = [x for x in dict.fromkeys(cur_added + resolve(add)) if x not in set(remove_added or [])]
        cur_excl = list(dict.fromkeys(cur_excl + resolve(exclude)))
        if unexclude:
            cur_excl = [x for x in cur_excl if x not in set(unexclude)]
        if criterion is not None:
            crit = dict(dos.get("criterion") or {}) if isinstance(dos.get("criterion"), dict) else {}
            crit["description"] = criterion
            dos["criterion"] = crit
        if basis is not None:
            if basis not in ("document", "model", "owner"):
                raise ValueError("basis must be document, model or owner")
            dos["basis"] = basis
        excluded = set(cur_excl)
        resolved = [s for s in dict.fromkeys(cur_members + cur_added) if s not in excluded and exists(s)]
        new = {}
        for k, v in fm.items():
            new[k] = v
        new["dossier"] = dos
        new["members"], new["added"], new["excluded"] = cur_members, cur_added, cur_excl
        new["fragments"] = resolved
        new["links"] = resolved
        new["members_rev"] = hashlib.sha256("\n".join(sorted(resolved)).encode("utf-8")).hexdigest()[:12]
        new["updated"] = datetime.date.today().isoformat()
        res = self.write_note(rel, new, body, supersede=supersede, if_version=if_version)
        return {**res, "notes": len(resolved), "fragments": resolved, "excluded": cur_excl}
