"""Writing tools of `VaultIndex`: write_note (R7), move_note, delete_note, and history. A
mixin, split from `vault.py` with no behaviour change."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .safe_io import Transaction, file_version, recover, version_of
from mosaix import vault_writes  # safe_io ran ensure_library(): the library is importable
from .notefile import (
    EXCLUDED_DIRS, META_DIRS, META_NAMES, STATE_DIR_NAME, ULID_RE, _validate_note,
    is_superseded, new_ulid, normalise, parse_frontmatter, serialize_frontmatter,
)
from .checks import _incoming, _rewrite_wikilinks


class WriteMixin:
    # ── safe writes ─────────────────────────────────────────────────────────
    #
    # Ogni scrittura passa da qui: lock sul vault (piu' processi server sullo stesso vault non
    # si accavallano), recupero di un giornale lasciato da un crash, controllo di versione
    # (`if_version`), validazione completa PRIMA di toccare il disco, scrittura atomica
    # (file temporaneo + rename) e, se i file sono piu' di uno, transazione con giornale.

    def _target(self, path: str) -> tuple[str, Path]:
        """Un path dato dal client, reso relativo e tenuto dentro il vault."""
        rel = str(path).strip().lstrip("/").replace("\\", "/")
        if not rel or rel.startswith("../") or "/../" in f"/{rel}/" or Path(rel).is_absolute():
            raise ValueError(f"VALIDATION_ERROR: path {path!r} is outside the vault")
        target = (self.root / rel)
        try:
            target.resolve().relative_to(self.root.resolve())
        except ValueError:
            raise ValueError(f"VALIDATION_ERROR: path {path!r} is outside the vault") from None
        if any(part == ".mosaix" for part in Path(rel).parts):
            raise ValueError(f"VALIDATION_ERROR: {path!r} is inside the server's state folder")
        return rel, target

    def _begin_write(self) -> None:
        """Dentro il lock: annulla una scrittura a meta' lasciata da un altro processo."""
        restored = recover(self.root)
        for rel in restored:
            self._reload(rel)

    def _reload(self, rel: str, data: bytes | None = None) -> None:
        """Rilegge un file dal disco nell'indice (o lo toglie, se non c'e' piu')."""
        p = self.root / rel
        rel_parts = Path(rel).parts
        if not p.exists():
            self._notes.pop(rel, None)
            self._unindex_rel(rel)
            if self._all_stems.get(p.stem) == p:
                self._all_stems.pop(p.stem, None)
            return
        self._all_stems.setdefault(p.stem, p)
        if p.suffix != ".md" or any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
            return
        if data is None:
            data = p.read_bytes()
        fm, body = parse_frontmatter(data.decode("utf-8", errors="replace"))
        if fm is not None:
            fm = normalise(fm)
        is_meta = (p.stem.lower() in META_NAMES
                   or any(part.lower() in META_DIRS for part in rel_parts[:-1]))
        self._notes[rel] = {"path": p, "rel": rel, "stem": p.stem,
                            "fm": fm, "body": body, "is_meta": is_meta, "version": version_of(data)}
        self._index_rel(rel)
        self._all_stems[p.stem] = p

    @staticmethod
    def _check_version(target: Path, rel: str, if_version: str | None) -> None:
        """`if_version` check: the library's (`mosaix.vault_writes.check_version`)."""
        vault_writes.check_version(target, rel, if_version)

    def _graph_violations(self, rel: str, fm: dict, body: str, check_links: bool = True) -> list[str]:
        """The vault-level rules (E020, E006, E008, E009, E011), from the library
        (`mosaix.vault_writes.graph_violations`), over this index."""
        notes = [vault_writes.NoteRef(r, o["stem"], o["fm"] or {}) for r, o in self._notes.items()]
        return vault_writes.graph_violations(rel, fm, body, notes, check_links=check_links,
                                             extra_stems=self._all_stems)

    def delete_note(self, path: str, force: bool = False, if_version: str | None = None,
                    dry_run: bool = False) -> dict:
        """Rimuovi una nota dal vault, con guardia sui link entranti (MCP-TOOL-SURFACE).

        Se altre note la linkano il server rifiuta, a meno di `force: true`. La via
        preferibile resta comunque R7: marcare `status: superseded` invece di cancellare.
        Il file viene rimosso dal disco, quindi non e' recuperabile.
        """
        with self._lock:
            self._begin_write()
            rel, n = self._resolve(path)
            target = n["path"]
            if not target.exists():
                raise ValueError(f"Note not found on disk: {n['rel']!r}")
            self._check_version(target, rel, if_version)

            incoming = _incoming(self._notes, self._all_stems).get(n["stem"], 0)
            if dry_run:
                # what the call would do, nothing written (MCP-TOOL-SURFACE: confirmation step)
                return {"path": rel, "dry_run": True, "would_delete": not incoming or force,
                        "incoming_refs": incoming, "needs_force": bool(incoming),
                        "version": file_version(target)}
            if incoming and not force:
                raise ValueError(
                    f"PERMISSION_DENIED: {n['rel']!r} has {incoming} incoming link(s). "
                    f"Pass force: true to delete anyway, or prefer R7: mark it "
                    f"`status: superseded` and keep the history."
                )

            target.unlink()
            self._notes.pop(rel, None)
            if self._all_stems.get(n["stem"]) == target:
                self._all_stems.pop(n["stem"], None)
            self._unindex_rel(rel)
            return {"path": rel, "deleted": True, "incoming_refs": incoming}

    # le chiavi del frontmatter che nominano altre note per stem (con i loro alias)
    NOTE_REF_KEYS = ("links", "mcp_collegamenti", "fragments", "mcp_frammenti", "members", "membri",
                     "added", "aggiunte", "excluded", "esclusioni")

    @classmethod
    def _rewrite_links_key(cls, fm: dict, old_stem: str, new_stem: str) -> int:
        """Riscrive i riferimenti al vecchio stem nel frontmatter: `links`, `fragments`, le liste
        di un dossier (`members`, `added`, `excluded`) e le relazioni nota→nota `{target, type}`.
        Restituisce quanti riferimenti ha cambiato."""
        changed = 0
        for key in cls.NOTE_REF_KEYS:
            vals = fm.get(key)
            if isinstance(vals, list):
                new_vals = [new_stem if isinstance(t, str) and t.strip() == old_stem else t for t in vals]
                changed += sum(1 for x, y in zip(vals, new_vals) if x is not y)
                fm[key] = new_vals
        for key in ("relations", "mcp_relazioni"):
            for item in fm.get(key) or []:
                if isinstance(item, dict) and str(item.get("target", "")).strip() == old_stem:
                    item["target"] = new_stem
                    changed += 1
        return changed

    def move_note(self, src: str, dst: str, if_version: str | None = None,
                  dry_run: bool = False, _fail_after: int | None = None) -> dict:
        """Sposta o rinomina una nota riscrivendo i wikilink entranti (MCP-TOOL-SURFACE).

        La destinazione non deve esistere. I riferimenti `[[stem]]` nel body e le voci
        `links:` vengono aggiornati in tutte le note che puntavano al vecchio nome, insieme
        agli archi `superseded_by` scritti per stem o path.

        Tutto o niente: le modifiche si calcolano prima, leggendo ogni file dal disco (non
        dall'indice, che un altro processo puo' aver reso vecchio), e si applicano in una
        transazione con giornale. Se un passo fallisce, o il processo muore a meta', ogni file
        torna com'era.
        """
        with self._lock:
            self._begin_write()
            old_rel, n = self._resolve(src)
            old_stem = n["stem"]
            rel_dst, target = self._target(dst)
            if not rel_dst.endswith(".md"):
                rel_dst += ".md"
                target = self.root / rel_dst
            new_stem = Path(rel_dst).stem
            old_path = n["path"]
            self._check_version(old_path, old_rel, if_version)
            if target.exists():
                raise ValueError(f"{rel_dst!r} already exists")
            if rel_dst.lower() in self._by_rel:
                raise ValueError(f"PERMISSION_DENIED: {rel_dst!r} is already indexed")
            if new_stem != old_stem and new_stem in self._all_stems:
                raise ValueError(
                    f"VALIDATION_ERROR: another note is already named {new_stem!r} "
                    f"({self._all_stems[new_stem].relative_to(self.root).as_posix()}): "
                    f"links to it would become ambiguous")

            txn = Transaction(self.root)
            updated = 0
            touched: list[str] = []
            for p in sorted(self.root.rglob("*.md")):
                rel_parts = p.relative_to(self.root).parts
                if STATE_DIR_NAME in rel_parts[:-1]:
                    continue
                rel_p = "/".join(rel_parts)
                try:
                    text = p.read_text(encoding="utf-8")
                except OSError:
                    continue
                fm_raw, body = parse_frontmatter(text)
                prefix = text[: len(text) - len(body)]
                changes = 0
                fm_changed = False
                if rel_p in self._notes or p == old_path:
                    body, k = _rewrite_wikilinks(body, old_stem, new_stem)
                    changes += k
                    k_fm = self._rewrite_links_key(fm_raw, old_stem, new_stem) if fm_raw else 0
                    if k_fm:
                        changes += k_fm
                        fm_changed = True
                sb = (fm_raw or {}).get("superseded_by")
                if isinstance(sb, str) and sb.strip() and not ULID_RE.match(sb.strip()) \
                        and self._key_of(sb) == old_rel:
                    fm_raw["superseded_by"] = rel_dst if ("/" in sb or sb.endswith(".md")) else new_stem
                    changes += 1
                    fm_changed = True
                if fm_changed:
                    prefix = serialize_frontmatter(fm_raw)
                new_text = prefix + body
                if p == old_path:
                    txn.write(target, new_text)
                    txn.delete(old_path)
                    updated += changes
                elif changes:
                    txn.write(p, new_text)
                    touched.append(rel_p)
                    updated += changes

            if dry_run:
                # what the call would do, nothing written (MCP-TOOL-SURFACE: confirmation step)
                return {"from": old_rel, "to": rel_dst, "dry_run": True, "would_update_refs": updated,
                        "files_changed": touched, "version": file_version(old_path)}
            if old_path not in txn.changes:     # rglob non l'ha vista (non dovrebbe succedere)
                txn.write(target, old_path.read_bytes())
                txn.delete(old_path)
            txn.commit(_fail_after=_fail_after)

            self._notes.pop(old_rel, None)
            self._unindex_rel(old_rel)
            if self._all_stems.get(old_stem) == old_path:
                self._all_stems.pop(old_stem, None)
            self._reload(rel_dst)
            for rel_p in touched:
                self._reload(rel_p)
            return {"from": old_rel, "to": rel_dst, "updated_refs": updated,
                    "version": file_version(target)}

    def _key_of(self, target: str) -> str:
        """Risolve un riferimento a nota nella chiave d'indice (il rel): `id` ULID,
        stem, path o path senza .md.

        Gli archi R7 in circolazione usano entrambe le forme (`write_note` scrive il path
        relativo, i fixture della spec usano lo stem), quindi la risoluzione le accetta
        tutte. Se il riferimento non e' risolvibile torna la stringa grezza: l'arco resta
        nel grafo ma non entra nella catena, invece di puntare a una nota a caso.
        """
        t = target.strip()
        if ULID_RE.match(t):
            candidati = [rel for rel, x in self._notes.items()
                         if str((x["fm"] or {}).get("id", "")) == t]
            # una versione nuova e' una nota nuova e porta un id nuovo, ma se due note
            # condividono l'id (R7 copia il frontmatter verbatim) l'arco deve puntare
            # alla versione viva, non alla copia ritirata
            for rel in candidati:
                if not is_superseded(self._notes[rel].get("stem", ""), self._notes[rel]["fm"]):
                    return rel
            return candidati[0] if candidati else t
        try:
            rel = self._resolve_ref(t)
        except ValueError:
            return t          # stem ambiguo: non si sceglie a caso
        return rel if rel is not None else t

    def history(self, path: str) -> dict:
        """Catena delle versioni di una nota, percorrendo gli archi R7.

        Segue `superseded_by` in avanti e all'indietro (chi punta a questa nota), risolvendo
        ogni arco per stem o per `id`. Restituisce SOLO i metadati: id, updated, status,
        titolo. I corpi si leggono a parte, con `read_note`, se servono. E' il grafo di
        supersessione reso leggibile a costo di poche centinaia di byte.
        """
        start_rel, n = self._resolve(path)
        preds: dict[str, list[str]] = defaultdict(list)
        for s, x in self._notes.items():
            t = str((x["fm"] or {}).get("superseded_by", "")).strip()
            if t:
                preds[self._key_of(t)].append(s)

        seen = {start_rel}
        stack = [start_rel]
        while stack and len(seen) < 50:
            cur = stack.pop()
            nxt = list(preds.get(cur, []))
            t = str((self._notes[cur]["fm"] or {}).get("superseded_by", "")).strip()
            if t:
                k = self._key_of(t)
                if k in self._notes:
                    nxt.append(k)
            for x in nxt:
                if x not in seen:
                    seen.add(x)
                    stack.append(x)

        chain = []
        for s in seen:
            fm = self._notes[s]["fm"] or {}
            status = str(fm.get("status", "")).strip().lower()
            chain.append({"stem": self._notes[s]["stem"], "rel": self._notes[s]["rel"],
                          "id": str(fm.get("id", "")),
                          "title": str(fm.get("title", self._notes[s]["stem"])),
                          "updated": str(fm.get("updated", "")),
                          "status": status,
                          "superseded_by": str(fm.get("superseded_by", "")),
                          "current": status != "superseded"})
        chain.sort(key=lambda c: (c["updated"], c["stem"]))
        return {"path": self._notes[start_rel]["rel"], "chain_length": len(chain), "chain": chain}

    def write_note(self, path: str, frontmatter: dict, body: str,
                   supersede: bool = True, if_version: str | None = None,
                   allow_unresolved_links: bool = False,
                   _fail_after: int | None = None) -> dict:
        """Validate and write a note.

        Con `supersede=True` (default) la versione precedente viene conservata secondo R7;
        con `supersede=False` il file viene sovrascritto in place, senza copie: serve per le
        correzioni che non meritano una versione (refusi, formattazione).

        Prima di toccare il disco la nota si valida da sola (§10) e contro il vault: `id`
        unico (E020), `links`, wikilink e frammenti che esistono (E006, E008, E009, E011).
        `allow_unresolved_links=True` lascia passare i link a note non ancora scritte (una
        bozza a piu' passi); l'`id` duplicato si rifiuta sempre. `if_version` e' il `version`
        letto con read_note: se il file e' cambiato nel frattempo, CONFLICT e niente scritto.
        La nuova versione e la copia R7 si scrivono insieme o per niente.
        """
        with self._lock:
            self._begin_write()
            rel, target = self._target(path)
            frontmatter = dict(frontmatter)
            if not any(k in frontmatter for k in ("id",)) or not str(frontmatter.get("id") or "").strip():
                # 2.0: every note carries an id. A new note gets one; a new version keeps the id of the
                # note it replaces, so that links by id keep pointing at the current version.
                prev = self._notes.get(rel)
                prev_id = str(((prev or {}).get("fm") or {}).get("id") or "").strip()
                if not prev_id and target.exists():
                    disk_fm, _ = parse_frontmatter(target.read_text(encoding="utf-8", errors="replace"))
                    prev_id = str(normalise(disk_fm or {}).get("id") or "").strip()
                frontmatter = {**{k: v for k, v in frontmatter.items() if k == "title"},
                               "id": prev_id if ULID_RE.match(prev_id) else new_ulid(),
                               **{k: v for k, v in frontmatter.items() if k not in ("title", "id")}}
            violations = _validate_note(frontmatter)
            violations += self._graph_violations(rel, frontmatter, body,
                                                 check_links=not allow_unresolved_links)
            if violations:
                raise ValueError("VALIDATION_ERROR: validation failed, nothing written:\n"
                                 + "\n".join(f"  - {v}" for v in violations))

            self._check_version(target, rel, if_version)
            existed = target.exists()
            txn = Transaction(self.root)
            superseded_path: str | None = None
            if existed and supersede:
                # R7: rename old with _superseded suffix
                old_stem = target.stem
                candidate = target.with_name(f"{old_stem}_superseded.md")
                counter = 1
                while candidate.exists():
                    candidate = target.with_name(f"{old_stem}_superseded_{counter}.md")
                    counter += 1
                old_text = target.read_text(encoding="utf-8")
                old_fm, old_body = parse_frontmatter(old_text)
                old_fm = old_fm or {}
                old_fm["status"] = "superseded"
                # Forma canonica dell'arco: l'id ULID del successore, che sopravvive ai rename
                # per costruzione. Fallback allo stem se il successore non porta id.
                new_id = str(normalise(dict(frontmatter)).get("id", "")).strip()
                old_fm["superseded_by"] = new_id if ULID_RE.match(new_id) else target.stem
                txn.write(candidate, serialize_frontmatter(old_fm) + old_body)
                superseded_path = "/".join(candidate.relative_to(self.root).parts)
            new_text = serialize_frontmatter(frontmatter) + body
            txn.write(target, new_text)
            txn.commit(_fail_after=_fail_after)

            # il server ha appena creato questi file: l'indice deve saperlo, altrimenti
            # `history` non vede la versione precedente finche' non si chiama reindex
            if superseded_path:
                self._reload(superseded_path)
            self._reload(rel)
            return {"path": rel, "created": not existed, "superseded": superseded_path,
                    "overwritten": existed and superseded_path is None,
                    "version": version_of(new_text.encode("utf-8"))}
