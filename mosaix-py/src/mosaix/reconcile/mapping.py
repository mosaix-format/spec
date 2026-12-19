"""The mapping file of `mosaix reconcile`: which sources, how their rows are joined, which columns
are the same attribute, and the rule that says when two values differ.

A JSON file (the library is standard library only; a `.yaml` mapping is read when PyYAML is
installed). Paths are relative to the mapping file.

    {
      "entity":  {"type": "product", "folder": "notes/product", "id": ["sku"],
                  "title": "{name}", "file": "{sku}", "group": "category"},
      "sources": [
        {"name": "supplier list", "primary": true, "path": "supplier.csv",
         "fields": {"sku": "SKU", "name": "Description", "category": "Category"},
         "key": ["sku"]},
        {"name": "shop export", "path": "shop.csv",
         "fields": {"sku": "Article"}, "key": ["sku"],
         "columns": {"Price EUR": "Unit price (EUR)", "Pack": "Pack size"}}
      ],
      "normalise": {"sku": ["upper", "alnum"]},
      "precision": "least-precise"
    }

- `entity`: what one record of the primary source becomes. `id` names the fields that identify
  it for ever (the note id is derived from them, so a rerun gives the same notes); `title` and
  `file` are templates over the fields; `group` is the field decisions are grouped by.
- `sources`: the first with `"primary": true` (or the first) gives one note per record. Each has
  a `name`, a `path` (a glob), a `format` (`csv`, `json`, `markdown`; guessed from the suffix),
  `fields` (name → column, or dotted path in JSON), `key` (the fields joined on) and the
  attributes: `columns` (column → attribute name) or, for JSON, `attributes` (path of an object
  attribute → value). Without `columns`, every column that is not a field is an attribute under
  its own name. Markdown sources read every table; `_heading` is the heading above the table,
  and `section_values` (attribute → regular expression with one group) reads a value written
  once in the text of the section for all its rows.
- `lookups`: named tables that translate a key from one source's words to the other's (a family
  code to its name), read from a file: `{"path", "from", "to"}`.
- `normalise`: field → steps applied before joining: `lower`, `upper`, `strip`, `collapse`
  (inner spaces), `alnum` (letters and digits only), `number` (`038` = `38`),
  `regex:PATTERN` (the first group, or the match), `lookup:NAME`.
- `precision`: `least-precise` (default) or `exact`; `tolerance`: a relative difference that is
  never a conflict (default 0).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .values import PRECISION_RULES

FORMATS = {".csv": "csv", ".tsv": "csv", ".json": "json", ".jsonl": "json", ".md": "markdown",
           ".markdown": "markdown"}
STEPS = ("lower", "upper", "strip", "collapse", "alnum", "number")


class MappingError(ValueError):
    """A mapping file that cannot be used. The message says which key is wrong."""


@dataclass
class Source:
    name: str
    path: str
    format: str
    primary: bool = False
    fields: dict[str, str] = field(default_factory=dict)
    key: list[str] = field(default_factory=list)
    columns: dict[str, str] | None = None
    attributes: str | None = None
    section_values: dict[str, str] = field(default_factory=dict)
    normalise: dict[str, list[str]] = field(default_factory=dict)
    ref: str | None = None


@dataclass
class Entity:
    type: str = "item"
    folder: str = "notes"
    id: list[str] = field(default_factory=list)
    title: str = ""
    file: str = ""
    group: str = ""
    tags: list[str] = field(default_factory=list)
    description: str = ""
    namespace: str = ""


@dataclass
class Mapping:
    entity: Entity
    sources: list[Source]
    lookups: dict[str, dict] = field(default_factory=dict)
    normalise: dict[str, list[str]] = field(default_factory=dict)
    precision: str = "least-precise"
    tolerance: float = 0.0
    base: Path = field(default_factory=Path.cwd)
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def primary(self) -> Source:
        return next((s for s in self.sources if s.primary), self.sources[0])

    @property
    def secondary(self) -> list[Source]:
        p = self.primary
        return [s for s in self.sources if s is not p]


def _steps(v, where: str) -> list[str]:
    steps = [v] if isinstance(v, str) else list(v or [])
    for s in steps:
        if not (s in STEPS or str(s).startswith(("regex:", "lookup:"))):
            raise MappingError(f"{where}: unknown normaliser {s!r}; allowed: {', '.join(STEPS)}, "
                               "regex:PATTERN, lookup:NAME")
        if str(s).startswith("regex:"):
            try:
                re.compile(s[6:])
            except re.error as exc:
                raise MappingError(f"{where}: bad regular expression {s[6:]!r}: {exc}") from None
    return [str(s) for s in steps]


def _norm_map(v, where: str) -> dict[str, list[str]]:
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise MappingError(f"{where} must be a map of field → steps")
    return {str(k): _steps(x, f"{where}.{k}") for k, x in v.items()}


def parse_mapping(data: dict, base: Path | str = ".") -> Mapping:
    """A mapping from its parsed content. Raises `MappingError` with the key that is wrong."""
    if not isinstance(data, dict):
        raise MappingError("the mapping must be an object")
    raw_sources = data.get("sources")
    if not isinstance(raw_sources, list) or len(raw_sources) < 2:
        raise MappingError("`sources` must list at least two sources")
    sources = []
    for i, s in enumerate(raw_sources):
        where = f"sources[{i}]"
        if not isinstance(s, dict) or not s.get("name") or not s.get("path"):
            raise MappingError(f"{where} needs `name` and `path`")
        fmt = s.get("format") or FORMATS.get(Path(str(s["path"])).suffix.lower())
        if fmt not in ("csv", "json", "markdown"):
            raise MappingError(f"{where}: `format` must be csv, json or markdown")
        key = [str(k) for k in (s.get("key") or [])]
        if not key:
            raise MappingError(f"{where} needs `key`: the fields its rows are joined on")
        fields = {str(k): str(v) for k, v in (s.get("fields") or {}).items()}
        for k in key:
            fields.setdefault(k, k)       # a key not listed in `fields` is a column of that name
        cols = s.get("columns")
        if cols is not None and not isinstance(cols, dict):
            raise MappingError(f"{where}.columns must be a map of column → attribute")
        sv = s.get("section_values") or {}
        for attr, pattern in sv.items():
            try:
                if re.compile(pattern).groups < 1:
                    raise MappingError(f"{where}.section_values[{attr!r}] needs one group")
            except re.error as exc:
                raise MappingError(f"{where}.section_values[{attr!r}]: {exc}") from None
        sources.append(Source(name=str(s["name"]), path=str(s["path"]), format=fmt,
                              primary=bool(s.get("primary")), fields=fields, key=key,
                              columns=None if cols is None else {str(k): str(v) for k, v in cols.items()},
                              attributes=s.get("attributes"), section_values=dict(sv),
                              normalise=_norm_map(s.get("normalise"), f"{where}.normalise"),
                              ref=s.get("ref")))
    names = [s.name for s in sources]
    if len(set(names)) != len(names):
        raise MappingError("two sources have the same `name`")
    if sum(1 for s in sources if s.primary) > 1:
        raise MappingError("only one source can be `primary`")
    n = len(sources[0].key)
    primary = next((s for s in sources if s.primary), sources[0])
    for s in sources:
        if len(s.key) != len(primary.key):
            raise MappingError(f"source {s.name!r}: `key` has {len(s.key)} field(s), the primary "
                               f"source has {len(primary.key)}; they are joined position by position")
    del n
    e = data.get("entity") or {}
    if not isinstance(e, dict):
        raise MappingError("`entity` must be an object")
    ent = Entity(type=str(e.get("type") or "item"), folder=str(e.get("folder") or "notes").strip("/"),
                 id=[str(x) for x in (e.get("id") or primary.key)], title=str(e.get("title") or ""),
                 file=str(e.get("file") or ""), group=str(e.get("group") or ""),
                 tags=[str(t) for t in (e.get("tags") or [])], description=str(e.get("description") or ""),
                 namespace=str(e.get("namespace") or ""))
    for f in ent.id:
        if f not in primary.fields:
            raise MappingError(f"entity.id names {f!r}, which is not a field of the primary source "
                               f"{primary.name!r}")
    precision = str(data.get("precision") or "least-precise")
    if precision not in PRECISION_RULES:
        raise MappingError(f"`precision` must be one of {', '.join(PRECISION_RULES)}")
    try:
        tolerance = float(data.get("tolerance") or 0)
    except (TypeError, ValueError):
        raise MappingError("`tolerance` must be a number") from None
    lookups = data.get("lookups") or {}
    for name, lk in lookups.items():
        if not isinstance(lk, dict) or not all(lk.get(k) for k in ("path", "from", "to")):
            raise MappingError(f"lookups.{name} needs `path`, `from` and `to`")
    norm = _norm_map(data.get("normalise"), "normalise")
    for where, nm in [("normalise", norm)] + [(f"source {s.name!r}", s.normalise) for s in sources]:
        for steps in nm.values():
            for st in steps:
                if st.startswith("lookup:") and st[7:] not in lookups:
                    raise MappingError(f"{where}: lookup {st[7:]!r} is not declared in `lookups`")
    return Mapping(entity=ent, sources=sources, lookups=dict(lookups), normalise=norm,
                   precision=precision, tolerance=tolerance, base=Path(base), raw=data)


def load_mapping(path: Path | str, base: Path | str | None = None) -> Mapping:
    """Read a mapping file. Source paths are relative to its folder, or to `base` when given
    (one mapping for several copies of the same sources)."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError:
            raise MappingError(f"{p.name}: a YAML mapping needs PyYAML (pip install pyyaml); "
                               "a JSON mapping needs nothing") from None
        data = yaml.safe_load(text)
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise MappingError(f"{p.name}: not valid JSON: {exc}") from None
    return parse_mapping(data, Path(base).resolve() if base is not None else p.resolve().parent)
