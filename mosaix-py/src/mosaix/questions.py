"""Open questions, listed and grouped (#33): what is still undecided in a vault, as a short list.

Two sources:

- the **ledger** (§5.3, `_meta/Open questions.md` or its aliases, or any `type: ledger` note):
  each `##` heading is one entry; its versions are the `- ` lines, a source is the text after
  `source:` on a version line, and `status:` gives its state (open unless closed, resolved,
  decided or done);
- the notes whose reliability value is **to-confirm** (§3.2), one item each.

`group()` puts the items about the same entity, or resting on the same pair of sources, together,
so a large set of conflicts becomes a few decisions. Output only (R6, R8): nothing is resolved or
written, and the ledger format does not change.

Standard library only.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import _audit
from .query.model import VaultData

CLOSED = {"closed", "resolved", "decided", "done", "chiusa", "chiuso", "risolta", "risolto", "decisa"}
TO_CONFIRM = {"to-confirm", "to confirm", "da-confermare", "da confermare"}
_WIKILINK = re.compile(r"!?\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_SOURCE = re.compile(r"\bsources?\s*:\s*([^.;\n]+(?:\.[^\s.;\n][^.;\n]*)*)", re.IGNORECASE)
_STATUS = re.compile(r"\bstatus\s*:\s*([\w-]+)", re.IGNORECASE)
_OWNER = re.compile(r"\bowner\s*:\s*([^·\n]+)", re.IGNORECASE)


@dataclass
class Item:
    kind: str                 # "ledger" (an entry of the ledger) or "to-confirm" (a note)
    path: str                 # the note the item lives in
    ref: str                  # the entry heading, or the note title
    status: str = "open"
    about: list[str] = field(default_factory=list)     # entities and notes the item is about
    sources: list[str] = field(default_factory=list)   # the competing sources (ledger versions)
    owner: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _is_ledger(r) -> bool:
    return r.stem.casefold() in _audit.LEDGER_NAMES or str(r.type or "").casefold() == "ledger"


def _entries(body: str) -> list[tuple[str, str]]:
    """(heading, text) for each `##` section of a ledger body."""
    out, head, lines = [], None, []
    for line in body.splitlines():
        if line.startswith("## "):
            if head is not None:
                out.append((head, "\n".join(lines)))
            head, lines = line[3:].strip(), []
        elif head is not None:
            if line.startswith("# "):
                out.append((head, "\n".join(lines)))
                head, lines = None, []
            else:
                lines.append(line)
    if head is not None:
        out.append((head, "\n".join(lines)))
    return out


def _clean_heading(h: str) -> str:
    return re.sub(r"^#?\d+\s*[·.:)\-–—]\s*", "", h).strip()


def _mentions(text: str, names: dict[str, str]) -> list[str]:
    low = f" {text.casefold()} "
    return [orig for key, orig in names.items() if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", low)]


def collect(vault: Path | str, include_closed: bool = False) -> list[Item]:
    """The open items of a vault: ledger entries, then to-confirm notes."""
    data = VaultData(Path(vault))
    entity_names: dict[str, str] = {}
    for r in data.records.values():
        for e in r.entities:
            if e.name and len(e.name) > 2:
                entity_names.setdefault(e.name.casefold(), e.name)
    meta_rel = data.meta.get("reliability") if isinstance(data.meta.get("reliability"), dict) else {}
    values = meta_rel.get("values") if isinstance(meta_rel.get("values"), list) else []
    to_confirm = set(TO_CONFIRM) | ({str(values[1]).casefold()} if len(values) > 1 else set())

    items: list[Item] = []
    for rel, r in sorted(data.records.items()):
        if r.superseded or not _is_ledger(r):
            continue
        for head, text in _entries(r.body):
            if "{{" in head:          # a template's placeholder entry, not a question
                continue
            status = (_STATUS.findall(text) or ["open"])[-1].casefold()
            if status in CLOSED and not include_closed:
                continue
            about = []
            for target in _WIKILINK.findall(head + "\n" + text):
                hit = data.resolve(target.strip())
                about.append(data.records[hit].title if hit else target.strip())
            about += _mentions(head + "\n" + text, entity_names)
            sources = []
            for line in text.splitlines():
                if line.lstrip().startswith(("- ", "* ")):
                    sources += [s.strip().rstrip(".") for s in _SOURCE.findall(line)]
            owner = _OWNER.search(text)
            items.append(Item("ledger", rel, _clean_heading(head), status,
                              list(dict.fromkeys(a for a in about if a)), list(dict.fromkeys(sources)),
                              _WIKILINK.sub(lambda m: m.group(1), owner.group(1)).strip() if owner else None))
    for rel, r in sorted(data.records.items()):
        if r.superseded or r.is_meta or _is_ledger(r):
            continue
        if str(r.status or "").casefold() in to_confirm:
            items.append(Item("to-confirm", rel, r.title, "to-confirm",
                              list(dict.fromkeys(e.name for e in r.entities if e.name))))
    return items


def group(items: list[Item], by: str = "entity") -> list[dict]:
    """Groups of items, largest first. `by="entity"`: one group per entity or note the items are
    about (an item about two entities is in both); `by="sources"`: one group per set of competing
    sources. Items with nothing to group on are gathered under `null`."""
    if by not in ("entity", "sources"):
        raise ValueError(f"unknown grouping {by!r}: use entity or sources")
    groups: dict[str | None, list[Item]] = {}
    for it in items:
        if by == "entity":
            keys = it.about or [None]
        else:
            keys = [" + ".join(sorted(it.sources))] if it.sources else [None]
        for k in keys:
            groups.setdefault(k, []).append(it)
    out = [{"key": k, "count": len(v), "items": [{"kind": i.kind, "path": i.path, "ref": i.ref} for i in v]}
           for k, v in groups.items()]
    out.sort(key=lambda g: (g["key"] is None, -g["count"], str(g["key"]).casefold()))
    return out
