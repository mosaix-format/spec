"""`mosaix export --okf`: a one-way, lossy export of a vault as an Open Knowledge Format v0.3 bundle (#32).

Mosaix is not a layer on top of OKF: identity (`id` against the path), links (wikilinks against
Markdown links) and broken links (an error against "knowledge not yet written") differ on purpose.
This export writes a new bundle for OKF tools; it never changes the vault, and nothing reads the
bundle back.

What it does, note by note (the bundle keeps the vault's folders and file names):

- `type` (OKF's only required key) is the Mosaix `type`, `note` when absent;
- `title` and `tags` stay; `summary` becomes `description`;
- `status` is mapped: sourced → stable, to-confirm → draft, superseded → deprecated (an R7 copy is
  deprecated even without the key), anything else → draft; the original value is kept as
  `x-mosaix-status`. A deprecated note gets `superseded_by`, the bundle path of its successor, when
  it can be resolved;
- every other key is kept as `x-mosaix-<key>` (`id`, `entities`, `relations`, `keywords`, `links`,
  `updated`, …), except `rev`: it hashes the Mosaix body, which the export rewrites;
- in the body, `[[Note]]`, `[[Note|text]]`, `[[Note#Heading]]` and `![[Note]]` become Markdown links
  with a relative, percent-encoded path; an embedded file (`![[image.png]]`) becomes an image and is
  copied; a wikilink that resolves to nothing becomes its plain text. Code is left as is;
- a note named `index` or `log` (reserved in OKF) is written as `index-note.md` / `log-note.md`;
- every folder gets an `index.md` listing its concepts (with their description) and subfolders; the
  bundle root's has `okf_version: "0.3"`, a title and a description.

Frontmatter is written as YAML 1.2 with JSON-style values (quoted strings, flow lists and maps), so
every OKF consumer reads the same values. Standard library only.
"""
from __future__ import annotations

import json
import posixpath
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from .query.model import VaultData

OKF_VERSION = "0.3"
STATUS_MAP = {"sourced": "stable", "to-confirm": "draft", "superseded": "deprecated",
              # Italian values of pre-1.1 vaults
              "fonte": "stable", "verificato": "stable", "da-confermare": "draft", "da confermare": "draft",
              "superato": "deprecated", "sostituito": "deprecated"}
RESERVED = {"index", "log"}
DROPPED = {"rev"}
MAPPED = {"type", "title", "tags", "summary", "status", "superseded_by"}
_WIKILINK = re.compile(r"(!?)\[\[([^\]\n]+?)\]\]")
_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})")


@dataclass
class ExportReport:
    out: Path
    concepts: int = 0
    links: int = 0
    unresolved: list[tuple[str, str]] = field(default_factory=list)   # (note, wikilink target)
    assets: int = 0
    renamed: list[tuple[str, str]] = field(default_factory=list)      # reserved names
    indexes: int = 0


def _yaml_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z_][\w-]*", k) else json.dumps(k, ensure_ascii=False)


def _yaml_value(v) -> str:
    """JSON is valid YAML 1.2: quoted strings, flow lists and maps; dates as quoted strings."""
    return json.dumps(v, ensure_ascii=False, default=str)


def _frontmatter(fm: dict) -> str:
    return "---\n" + "".join(f"{_yaml_key(k)}: {_yaml_value(v)}\n" for k, v in fm.items()) + "---\n"


def _slug(heading: str) -> str:
    """GitHub-style heading anchor."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def _href(from_rel: str, to_rel: str) -> str:
    rel = posixpath.relpath(to_rel, posixpath.dirname(from_rel) or ".")
    return quote(rel, safe="/-._~")


def _out_rel(rel: str) -> str:
    folder, name = posixpath.split(rel)
    stem = name[:-3] if name.endswith(".md") else name
    if stem.lower() in RESERVED:
        name = f"{stem}-note.md"
    return posixpath.join(folder, name) if folder else name


def _okf_status(raw: str | None, superseded: bool, values: list) -> str | None:
    if superseded:
        return "deprecated"
    if not raw:
        return None                       # absent means stable in OKF
    low = raw.strip().lower()
    if values:                            # the vault's own reliability values: [sourced, to-confirm, superseded]
        declared = [str(x).strip().lower() for x in values]
        for i, okf in enumerate(("stable", "draft", "deprecated")):
            if i < len(declared) and low == declared[i]:
                return okf
    return STATUS_MAP.get(low, "draft")


def _successor(data: VaultData, rel: str) -> str | None:
    r = data.records[rel]
    ref = r.frontmatter.get("superseded_by")
    if isinstance(ref, list):
        ref = ref[0] if ref else None
    if ref:
        hit = data.resolve(str(ref).strip())
        if hit and hit != rel:
            return hit
    stem = re.sub(r"_superseded.*$", "", r.stem, flags=re.IGNORECASE)
    if stem != r.stem:
        hit = data.resolve(stem)
        if hit and hit != rel:
            return hit
    return None


def _rewrite_body(body: str, src_rel: str, data: VaultData, vault: Path, rep: ExportReport,
                  assets: dict[str, Path]) -> str:
    out_src = _out_rel(src_rel)

    def link(m: re.Match) -> str:
        embed, inner = m.group(1) == "!", m.group(2)
        target, _, text = inner.partition("|")
        target, _, heading = target.partition("#")
        target, text = target.strip(), text.strip()
        label = text or (f"{target} › {heading}" if heading and target else heading or target)
        if not target and heading:                          # [[#Heading]] in the same note
            rep.links += 1
            return f"[{label}](#{_slug(heading)})"
        hit = data.resolve(target)
        if hit:
            rep.links += 1
            frag = f"#{_slug(heading)}" if heading else ""
            return f"[{label}]({_href(out_src, _out_rel(hit))}{frag})"
        if embed:                                           # an attachment: copy it, link it as an image
            found = _find_asset(vault, src_rel, target)
            if found is not None:
                arel = found.relative_to(vault).as_posix()
                assets[arel] = found
                return f"![{text or found.name}]({_href(out_src, arel)})"
        rep.unresolved.append((src_rel, target))
        return label

    lines, out, fence = body.split("\n"), [], None
    for line in lines:
        m = _FENCE.match(line)
        if fence:
            out.append(line)
            if m and m.group(2)[0] == fence[0] and len(m.group(2)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(2)
            out.append(line)
            continue
        parts = re.split(r"(`+[^`]*`+)", line)              # leave inline code alone
        out.append("".join(p if p.startswith("`") else _WIKILINK.sub(link, p) for p in parts))
    return "\n".join(out)


def _find_asset(vault: Path, src_rel: str, target: str) -> Path | None:
    if target.lower().endswith(".md"):
        return None
    for cand in (vault / posixpath.dirname(src_rel) / target, vault / target):
        if cand.is_file():
            return cand
    name = posixpath.basename(target)
    hits = [p for p in vault.rglob(name) if p.is_file() and not any(x.startswith(".") for x in p.relative_to(vault).parts)]
    return hits[0] if len(hits) == 1 else None


def export_okf(vault: Path | str, out: Path | str, *, include_superseded: bool = True) -> ExportReport:
    """Write the OKF bundle of `vault` into `out` (a new or empty directory). The vault is only read."""
    vault, out = Path(vault).resolve(), Path(out).resolve()
    if out == vault or vault in out.parents:
        raise ValueError("the bundle must be written outside the vault")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty: the export writes a new bundle")
    data = VaultData(vault)
    rel_values = data.meta.get("reliability") if isinstance(data.meta.get("reliability"), dict) else {}
    values = rel_values.get("values") if isinstance(rel_values.get("values"), list) else []
    rep = ExportReport(out=out)
    assets: dict[str, Path] = {}
    listed: dict[str, list[tuple[str, str, str]]] = {}      # folder -> [(file name, title, description)]

    for rel in sorted(data.records):
        r = data.records[rel]
        if not r.has_frontmatter:
            continue
        if r.superseded and not include_superseded:
            continue
        fm = r.frontmatter
        okf: dict = {"type": str(fm.get("type") or "note"), "title": r.title}
        if r.summary:
            okf["description"] = r.summary
        if r.tags:
            okf["tags"] = list(r.tags)
        status = _okf_status(r.status, r.superseded, values)
        if status:
            okf["status"] = status
        if r.status:
            okf["x-mosaix-status"] = r.status
        if status == "deprecated":
            succ = _successor(data, rel)
            if succ:
                okf["superseded_by"] = "/" + quote(_out_rel(succ), safe="/-._~")
        for k, v in fm.items():
            if k in MAPPED or k in DROPPED or k.startswith("x-"):
                continue
            okf[f"x-mosaix-{k}"] = v
        out_rel = _out_rel(rel)
        if out_rel != rel:
            rep.renamed.append((rel, out_rel))
            okf["x-mosaix-path"] = rel
        body = _rewrite_body(r.body, rel, data, vault, rep, assets)
        dest = out / out_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        text = _frontmatter(okf) + ("\n" + body.lstrip("\n") if body.strip() else "")
        dest.write_text(text, encoding="utf-8", newline="\n")
        rep.concepts += 1
        folder, name = posixpath.split(out_rel)
        listed.setdefault(folder, []).append((name, r.title, r.summary or ""))

    for arel, src in sorted(assets.items()):
        dest = out / arel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        rep.assets += 1

    _write_indexes(out, listed, data, vault)
    rep.indexes = len({f for f in listed} | {""} | _ancestors(listed))
    return rep


def _ancestors(listed: dict) -> set[str]:
    out = set()
    for folder in listed:
        while folder:
            folder = posixpath.dirname(folder)
            out.add(folder)
    return out


def _moc(data: VaultData):
    """The vault's map of content: `type: moc` at the root first, then Home / 00-Index."""
    recs = sorted(data.records.values(), key=lambda r: (r.path.count("/"), r.path))
    for r in recs:
        if r.type == "moc" and not r.superseded:
            return r
    for r in recs:
        if r.stem.lower() in {"home", "00-index", "index"} and not r.superseded:
            return r
    return None


def _write_indexes(out: Path, listed: dict, data: VaultData, vault: Path) -> None:
    folders = set(listed) | {""} | _ancestors(listed)
    children: dict[str, list[str]] = {f: [] for f in folders}
    for f in folders:
        if f:
            children[posixpath.dirname(f)].append(f)
    for f in sorted(folders):
        lines = []
        if f == "":
            moc = _moc(data)
            lines.append(_frontmatter({
                "okf_version": OKF_VERSION,
                "title": moc.title if moc else vault.name,
                "description": (moc.summary if moc and moc.summary else
                                f"Mosaix vault exported as an OKF bundle ({len(data.records)} notes)."),
                "x-mosaix-version": str(data.declared or ""),
                "x-mosaix-export": "one-way and lossy; the Mosaix vault is the source of truth",
            }))
        entries = sorted(listed.get(f, []), key=lambda e: e[1].casefold())
        if entries:
            lines.append("# Concepts\n")
            for name, title, desc in entries:
                lines.append(f"* [{title}]({quote(name, safe='-._~')})" + (f" - {desc}" if desc else ""))
            lines.append("")
        subs = sorted(children.get(f, []), key=str.casefold)
        if subs:
            lines.append("# Folders\n")
            for s in subs:
                n = sum(len(v) for k, v in listed.items() if k == s or k.startswith(s + "/"))
                name = posixpath.basename(s)
                lines.append(f"* [{name}]({quote(name, safe='-._~')}/) - {n} concept(s)")
            lines.append("")
        (out / f).mkdir(parents=True, exist_ok=True)
        (out / f / "index.md").write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
