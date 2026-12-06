"""The query data model (RFC 0002 §2): a vault read as records, entities, relations and links.

The files are the only source of truth. This module reads them with the reference checker's
parser (`_audit`), so a query sees exactly what the checker sees: same aliases, same meta note,
same excluded folders.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import _audit

SUPERSEDED_SUFFIX = "_superseded"


def _as_list(v: Any) -> list:
    if v is None or v == "":
        return []
    return v if isinstance(v, list) else [v]


def _str(v: Any) -> str | None:
    if v is None or v == "" or v == []:
        return None
    return str(v).strip()


def norm_name(s: Any) -> str:
    """Entity identity (RFC 0002 §2): case-insensitive, trimmed, inner spaces collapsed."""
    return " ".join(str(s).split()).casefold()


def expand_tag(tag: str) -> list[str]:
    """`dossier/cliente` → [`dossier/cliente`, `dossier`]."""
    t = str(tag).strip().lstrip("#")
    if not t:
        return []
    parts = t.split("/")
    return ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]


@dataclass
class Entity:
    name: str
    type: str


@dataclass
class Relation:
    from_: str
    type: str
    to: str
    from_type: str | None = None
    to_type: str | None = None
    note_level: bool = False       # written as {target, type}: from = this note


@dataclass
class Record:
    """One note, as the `notes` relation of RFC 0002 §2 sees it."""
    path: str                      # vault-relative, '/'-separated
    stem: str
    title: str
    id: str | None
    type: str | None
    status: str | None
    updated: str | None
    as_of: str | None
    origin: str | None
    question: str | None
    summary: str | None
    keywords: list[str]
    tags: list[str]                # as written
    tag_set: set[str]              # expanded with prefixes, for matching
    rev: str | None
    rev_ok: bool | None            # None when the note has no `rev`
    superseded: bool
    is_meta: bool
    is_dossier: bool
    entities: list[Entity]
    relations: list[Relation]
    link_refs: list[str]           # `links`, `fragments`, `members` and body wikilinks, as written
    links: list[str] = field(default_factory=list)   # resolved targets (paths), filled by the vault
    frontmatter: dict = field(default_factory=dict, repr=False)
    body: str = field(default="", repr=False)
    has_frontmatter: bool = True

    @property
    def folder(self) -> str:
        return self.path.rsplit("/", 1)[0] + "/" if "/" in self.path else ""

    def get(self, key: str) -> Any:
        """A column for `where` / projection: record attribute first, then the raw frontmatter."""
        if key in _COLUMNS:
            return getattr(self, key)
        return self.frontmatter.get(key)

    def row(self, fields: list[str] | None = None) -> dict:
        out = {"path": self.path, "title": self.title}
        for f in fields or []:
            if f in ("path", "title"):
                continue
            v = self.get(f)
            if f == "entities":
                v = [{"name": e.name, "type": e.type} for e in self.entities]
            elif f == "relations":
                v = [{"from": r.from_, "type": r.type, "to": r.to} for r in self.relations]
            elif f == "tags":
                v = list(self.tags)
            out[f] = v
        return out


_COLUMNS = {"path", "stem", "title", "id", "type", "status", "updated", "as_of", "origin", "question",
            "summary", "keywords", "tags", "rev", "rev_ok", "superseded", "is_meta", "is_dossier",
            "folder", "links", "body"}


def _record(p: Path, rel: str, fm: dict | None, body: str, is_meta: bool) -> Record:
    has_fm = fm is not None
    fm = fm or {}
    ents = []
    for e in _as_list(fm.get("entities")):
        if isinstance(e, dict) and _str(e.get("name")):
            ents.append(Entity(name=str(e["name"]).strip(), type=str(e.get("type") or "").strip().lower()))
    etype = {norm_name(e.name): e.type for e in ents}
    title = str(fm.get("title") or p.stem)
    rels = []
    for r in _as_list(fm.get("relations")):
        if not isinstance(r, dict):
            continue
        # note-to-note form (RFC 0002 Q5): `{target, type}` — `from` is the note itself,
        # `target` is the other note; also `{to, type}` without `from`
        t = _str(r.get("to")) or _str(r.get("target"))
        f = _str(r.get("from"))
        note_level = f is None
        if note_level:
            f = title
        if not t:
            continue
        rels.append(Relation(from_=f, type=str(r.get("type") or "").strip().lower(), to=t,
                             from_type="note" if note_level else etype.get(norm_name(f)),
                             to_type=("note" if note_level and norm_name(t) not in etype else etype.get(norm_name(t))),
                             note_level=note_level))
    tags = [str(t).strip().lstrip("#") for t in _as_list(fm.get("tags")) if str(t).strip()]
    tag_set: set[str] = set()
    for t in tags:
        tag_set.update(x.casefold() for x in expand_tag(t))
    rev = _str(fm.get("rev"))
    rev_ok = None
    if rev:
        rev_ok = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12] == rev
    origin = _str(fm.get("origin"))
    if origin:
        origin = _audit.NOTE_ORIGIN_ALIASES.get(origin.lower(), origin.lower())
    refs: list[str] = []
    for key in ("links", "fragments", "members", "added"):
        refs += [str(x).strip() for x in _as_list(fm.get(key)) if str(x).strip()]
    refs += [x.to for x in rels if x.note_level]
    refs += [t.strip() for t in _audit.WIKILINK.findall(body)]
    stem = p.stem
    status = _str(fm.get("status"))
    return Record(
        path=rel, stem=stem, title=title, id=_str(fm.get("id")),
        type=(_str(fm.get("type")) or None) and str(fm.get("type")).lower(),
        status=status and status.lower(), updated=_str(fm.get("updated")), as_of=_str(fm.get("as_of")),
        origin=origin, question=_str(fm.get("question")), summary=_str(fm.get("summary")),
        keywords=[str(k) for k in _as_list(fm.get("keywords"))], tags=tags, tag_set=tag_set,
        rev=rev, rev_ok=rev_ok,
        superseded=(status or "").lower() == "superseded" or SUPERSEDED_SUFFIX in stem.lower(),
        is_meta=is_meta, is_dossier=isinstance(fm.get("dossier"), dict),
        entities=ents, relations=rels, link_refs=list(dict.fromkeys(refs)),
        frontmatter=fm, body=body, has_frontmatter=has_fm,
    )


def note_files(root: Path) -> list[tuple[Path, str, bool]]:
    """The note files of a vault: (path, rel, is_meta), outside the excluded folders."""
    out = []
    for p in sorted(root.rglob("*.md")):
        parts = p.relative_to(root).parts
        if any(part in _audit.EXCLUDED_DIRS for part in parts[:-1]):
            continue
        is_meta = p.stem.lower() in _audit.META_NAMES or any(x.lower() in _audit.META_DIRS for x in parts[:-1])
        out.append((p, "/".join(parts), is_meta))
    return out


def read_file(p: Path) -> tuple[dict | None, str] | None:
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _audit.parse_frontmatter(text)


def read_raw(root: Path) -> dict[str, tuple]:
    raw = {}
    for p, rel, is_meta in note_files(root):
        parsed = read_file(p)
        if parsed is not None:
            raw[rel] = (parsed[0], parsed[1], is_meta)
    return raw


class VaultData:
    """Every note of a vault loaded as records, with the meta note's declarations."""

    def __init__(self, root: Path | str, raw: dict[str, tuple] | None = None) -> None:
        """`raw` (rel → (frontmatter as parsed, body, is_meta)) lets a cache skip reading and
        parsing the files; without it the vault is read from disk."""
        self.root = Path(root)
        self.records: dict[str, Record] = {}
        self.meta: dict = {}
        self._by_id: dict[str, str] = {}
        self._by_stem: dict[str, list[str]] = {}
        self._by_path: dict[str, str] = {}
        self._build(raw if raw is not None else read_raw(self.root))

    # ── loading ────────────────────────────────────────────────────────────
    def _build(self, raw: dict[str, tuple]) -> None:
        for rel in sorted(raw):
            fm, _body, is_meta = raw[rel]
            if is_meta and fm and "mosaix" in fm:
                self.meta = fm
                break
        aliases = self.meta.get("aliases") if isinstance(self.meta.get("aliases"), dict) else {}
        payload = tuple(str(x) for x in _as_list(self.meta.get("payload")))
        for rel in sorted(raw):
            fm, body, is_meta = raw[rel]
            if payload and rel.startswith(payload):
                continue
            if fm is not None:
                fm = _audit.normalise(dict(fm), aliases)
            self.records[rel] = _record(self.root / rel, rel, fm, body, is_meta)
        # indexes; a superseded copy may share its id with the current note: the current one wins
        for rel, r in sorted(self.records.items(), key=lambda kv: kv[1].superseded):
            if r.id and r.id not in self._by_id:
                self._by_id[r.id] = rel
            self._by_stem.setdefault(r.stem.casefold(), []).append(rel)
            self._by_path[rel.casefold()] = rel
            self._by_path[rel.casefold().removesuffix(".md")] = rel
        for r in self.records.values():
            r.links = [t for t in dict.fromkeys(self.resolve(x) for x in r.link_refs) if t]

    # ── resolution ─────────────────────────────────────────────────────────
    def resolve(self, ref: str) -> str | None:
        """id first (§3.1), then path, then note name; None when missing or ambiguous."""
        ref = str(ref).strip()
        if ref in self._by_id:
            return self._by_id[ref]
        key = ref.replace("\\", "/").casefold()
        if key in self._by_path:
            return self._by_path[key]
        cands = self._by_stem.get(key.rsplit("/", 1)[-1].removesuffix(".md"), [])
        if len(cands) == 1:
            return cands[0]
        live = [c for c in cands if not self.records[c].superseded]
        return live[0] if len(live) == 1 else None

    # ── schema (the meta note) ─────────────────────────────────────────────
    @property
    def domain_keys(self) -> dict:
        d = self.meta.get("domain_keys")
        return d if isinstance(d, dict) else {}

    @property
    def declared(self) -> str | None:
        return _str(self.meta.get("mosaix"))

    def __len__(self) -> int:
        return len(self.records)

    def __iter__(self):
        return iter(self.records.values())
