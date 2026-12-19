"""`plan`: join the sources of a mapping and say what they agree and disagree on. Pure: it reads
the source files and writes nothing.

The rules are those of the owner's slim-synth reconciliation (`slim_synth/reconcile/core.py`
@ 9540ff2), measured there on real catalogues and restated here for tables:

- **Identity is the key, never the title.** Records are joined on the fields the mapping names,
  after the normalisation it names. Nothing is matched by similarity.
- **A source that shows a subset is not in conflict for what it does not show.** A record the
  other source does not print, or an attribute only one source reports, is counted and kept, not
  flagged. Only what two sources both report is compared.
- **A conflict is the same record, the same attribute, two values.** Both are kept with their
  source. Values are compared at the precision of the less precise one (`values.differs`).
- **An ambiguous join is never guessed.** A record that matches more than one row of a source
  takes no value from it; the candidates go to the problems. A row that matches no record, a row
  without its key and a record whose id is not unique are problems too.
- **One decision per group.** Conflicts are grouped by parent (the `entity.group` field),
  quantity (the attribute without its unit) and pair of sources: a family re-rated in one source
  is one question, not one per size.
- **Order-free.** Files and rows are sorted before the join; the same sources give the same plan.

One rule is new here: two columns whose values match the other source's when exchanged
(`swapped_columns`) are reported and left out, instead of being recorded as conflicts on every
row.

Standard library only.
"""
from __future__ import annotations

import difflib
import glob
import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .mapping import Mapping, MappingError, Source
from .tables import dig, markdown_tables, read_csv, read_json
from .values import differs, header_key, number, unit_of, unitless

EMPTY = {"", "-", "–", "—", "n/a", "na", "n.a."}
_UNSAFE = re.compile(r'[\\/:*?"<>|#^\[\]\r\n\t]+')


@dataclass
class Row:
    """One row of a source, as read."""
    source: str
    fields: dict[str, str]
    values: dict[str, str]             # attribute → value as written
    origin: str                        # where it was read, for a person
    table: str                         # the file or table it belongs to
    key: tuple[str, ...] = ()          # normalised join key


@dataclass
class Problem:
    """Something the join could not decide. Never resolved by the tool."""
    kind: str                          # ambiguous | orphan_row | duplicate_id | missing_key |
    #                                    missing_column | swapped_columns
    source: str
    key: str = ""
    detail: str = ""
    candidates: list[str] = field(default_factory=list)
    records: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in ("", [], None)}


@dataclass
class Record:
    """One record of the primary source with what every source says about it."""
    key_id: str                        # the id fields, joined: stable across runs
    fields: dict[str, str]
    title: str
    stem: str
    group: str
    origin: str
    ref: str
    key: tuple[str, ...]
    sources: dict[str, str] = field(default_factory=dict)      # source → origin of the row joined
    absent: dict[str, str] = field(default_factory=dict)       # source → why no row was joined
    values: dict[str, dict[str, str]] = field(default_factory=dict)   # attribute → {source: value}
    conflicts: list[str] = field(default_factory=list)
    precision_only: list[str] = field(default_factory=list)
    agreed: list[str] = field(default_factory=list)
    decided: dict = field(default_factory=dict)      # attribute → the decision that holds (decide.py)
    reopened: dict = field(default_factory=dict)     # attribute → a decision the sources no longer match

    @property
    def values_by_source(self) -> dict[str, dict[str, str]]:
        """The attributes the sources disagree on, each value under its source."""
        return {a: dict(self.values[a]) for a in self.conflicts}

    def to_dict(self) -> dict:
        return {"id": self.key_id, "title": self.title, "group": self.group, "origin": self.origin,
                "sources": self.sources, "absent": self.absent, "conflicts": self.values_by_source,
                "precision_only": {a: self.values[a] for a in self.precision_only}}


@dataclass
class Group:
    """One decision: the conflicts of one parent on one quantity between the same sources."""
    id: str
    parent: str
    quantity: str
    sources: list[str]
    values: list[dict] = field(default_factory=list)   # {record, title, attribute, values}

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Plan:
    mapping: Mapping
    records: list[Record] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    unmapped: dict[str, list[str]] = field(default_factory=dict)   # source → columns not used

    def groups(self) -> list[Group]:
        by: dict[str, Group] = {}
        for r in self.records:
            for attr in r.conflicts:
                srcs = sorted(r.values[attr])
                quantity = unitless(attr)
                raw = f"{r.group}|{header_key(quantity)}|{'|'.join(srcs)}"
                gid = "g-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
                g = by.setdefault(gid, Group(gid, r.group, quantity, srcs))
                g.values.append({"record": r.key_id, "title": r.title, "attribute": attr,
                                 "values": dict(r.values[attr])})
        return sorted(by.values(), key=lambda g: (-len(g.values), g.parent, g.quantity))

    def report(self) -> dict:
        """Counts and lists for `reconcile-report.json`."""
        m = self.mapping
        return {
            "entity": m.entity.type, "primary": m.primary.name,
            "sources": [s.name for s in m.sources], "precision": m.precision, "tolerance": m.tolerance,
            "counts": dict(sorted(self.stats.items())),
            "problems": [p.to_dict() for p in self.problems],
            "groups": [g.to_dict() for g in self.groups()],
            "conflicts": [{"id": r.key_id, "title": r.title, "attribute": a, "values": r.values[a]}
                          for r in self.records for a in r.conflicts],
            "unmapped_columns": self.unmapped,
        }

    def summary(self) -> str:
        """A few lines for a terminal."""
        s, m = self.stats, self.mapping
        lines = [f"{s['records']} record(s) from {m.primary.name}"]
        for src in m.secondary:
            lines.append(f"  {src.name}: {s[f'joined:{src.name}']} joined, "
                         f"{s[f'not_in_source:{src.name}']} not in this source, "
                         f"{s[f'ambiguous:{src.name}']} ambiguous, "
                         f"{s[f'orphan_rows:{src.name}']} row(s) matching no record")
        lines.append(f"  values compared: {s['values_compared']}; agreed {s['agreed']}, "
                     f"precision only {s['precision_only']}, conflicts {s['conflicts']} "
                     f"on {s['conflict_records']} record(s), {s['groups']} decision(s)")
        kinds = Counter(p.kind for p in self.problems)
        if kinds:
            lines.append("  problems: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
        return "\n".join(lines)


# ── reading ─────────────────────────────────────────────────────────────────

def _files(mapping: Mapping, pattern: str) -> list[Path]:
    p = Path(pattern)
    full = str(p if p.is_absolute() else mapping.base / p)
    out = sorted(Path(x) for x in glob.glob(full, recursive=True) if Path(x).is_file())
    if not out:
        raise MappingError(f"no file matches {pattern!r} (looked in {mapping.base})")
    return out


def _clean(v) -> str:
    return "" if v is None else str(v).strip()


def _column(raw: dict, name: str):
    """The value of a column: its exact name, else the same name without case and punctuation."""
    if name in raw:
        return raw[name]
    k = header_key(name)
    return next((v for c, v in raw.items() if header_key(c) == k and k), None)


def _has_column(header, name: str) -> bool:
    return name in header or bool(header_key(name)) and any(header_key(c) == header_key(name) for c in header)


def _row_values(src: Source, raw: dict, header: list[str]) -> dict[str, str]:
    used = set(src.fields.values())
    if src.columns is None:
        pairs = [(c, c) for c in header if c not in used and not c.startswith("_")]
    else:
        pairs = [(c, a) for c, a in src.columns.items()]
    out = {}
    for col, attr in pairs:
        v = _clean(_column(raw, col))
        if v.casefold() not in EMPTY:
            out.setdefault(attr, v)
    return out


def read_source(mapping: Mapping, src: Source, plan: Plan | None = None) -> list[Row]:
    """The rows of one source, in file and row order."""
    rows: list[Row] = []
    unmapped: set[str] = set()
    for path in _files(mapping, src.path):
        name = path.name
        if src.format == "csv":
            data = read_csv(path)
            header = list(data[0]) if data else []
            _check_columns(src, header, name, plan)
            unmapped.update(_unused(src, header))
            for i, raw in enumerate(data, 2):                 # line 1 is the header
                rows.append(Row(src.name, {f: _clean(_column(raw, c)) for f, c in src.fields.items()},
                                _row_values(src, raw, header), f"{name} line {i}", name))
        elif src.format == "markdown":
            for t in markdown_tables(path.read_text(encoding="utf-8-sig")):
                table_id = f"{name} table {t.index + 1}" + (f" ({t.heading})" if t.heading else "")
                extra = {"_heading": t.heading, "_headings": " › ".join(t.headings),
                         "_document": path.stem, "_table": str(t.index + 1)}
                if not all(_has_column(t.header, c) or c.startswith("_") for c in src.fields.values()):
                    continue                                  # not a table of this source (no key column)
                _check_columns(src, t.header, table_id, plan)
                unmapped.update(_unused(src, t.header))
                section = {}
                for attr, pattern in src.section_values.items():
                    m = re.search(pattern, t.section)
                    if m and _clean(m.group(1)):
                        section[attr] = _clean(m.group(1)).lstrip("+")
                for i, cells in enumerate(t.rows, 1):
                    raw = {**dict(zip(t.header, cells)), **extra, "_row": str(i)}
                    values = _row_values(src, raw, t.header)
                    for attr, v in section.items():
                        values.setdefault(attr, v)
                    rows.append(Row(src.name, {f: _clean(_column(raw, c)) for f, c in src.fields.items()},
                                    values, f"{table_id} row {i}", table_id))
        else:
            for i, rec in enumerate(read_json(path), 1):
                values: dict[str, str] = {}
                if src.attributes:
                    block = dig(rec, src.attributes)
                    if isinstance(block, dict):
                        for a, v in block.items():
                            if not isinstance(v, (dict, list)) and _clean(v).casefold() not in EMPTY:
                                values[str(a)] = _clean(v)
                for col, attr in (src.columns or {}).items():
                    v = dig(rec, col)
                    if not isinstance(v, (dict, list)) and _clean(v).casefold() not in EMPTY:
                        values.setdefault(attr, _clean(v))
                origin = name if i == 1 else f"{name} record {i}"
                fields = {f: _clean(dig(rec, c)) for f, c in src.fields.items()}
                if src.ref:
                    fields["_ref"] = _clean(dig(rec, src.ref))
                rows.append(Row(src.name, fields, values, origin, name))
    if plan is not None and unmapped:
        plan.unmapped[src.name] = sorted(unmapped)
    return rows


def _unused(src: Source, header: list[str]) -> list[str]:
    if src.columns is None:
        return []
    used = {header_key(c) for c in list(src.columns) + list(src.fields.values())}
    return [c for c in header if header_key(c) not in used]


def _check_columns(src: Source, header: list[str], where: str, plan: Plan | None) -> None:
    if plan is None or src.columns is None:
        return
    missing = [c for c in src.columns if not _has_column(header, c)]
    if missing and src.format == "csv":
        plan.problems.append(Problem("missing_column", src.name, key=where,
                                     detail=f"{where} has no column {', '.join(repr(c) for c in missing)}",
                                     candidates=[c for c in header]))


def _lookups(mapping: Mapping) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for name, lk in mapping.lookups.items():
        table: dict[str, str] = {}
        for path in _files(mapping, lk["path"]):
            recs = read_csv(path) if path.suffix.lower() in (".csv", ".tsv") else read_json(path)
            for rec in recs:
                a, b = _clean(dig(rec, lk["from"])), _clean(dig(rec, lk["to"]))
                if a and b:
                    table.setdefault(a.casefold(), b)
        out[name] = table
    return out


def normalise(value: str, steps: list[str], lookups: dict[str, dict[str, str]]) -> str:
    """A key value after the named steps. Always trimmed, with inner spaces collapsed."""
    v = " ".join(str(value or "").split())
    for st in steps:
        if st == "lower":
            v = v.casefold()
        elif st == "upper":
            v = v.upper()
        elif st == "alnum":
            v = re.sub(r"[^0-9A-Za-z]", "", v)
        elif st == "number":
            n = number(v)
            v = v if n is None else (str(int(n)) if n == int(n) else repr(n))
        elif st.startswith("regex:"):
            m = re.search(st[6:], v)
            if m:
                v = (m.group(1) if m.groups() and m.group(1) is not None else m.group(0)).strip()
        elif st.startswith("lookup:"):
            v = lookups.get(st[7:], {}).get(v.casefold(), v)
    return v


def _keys(mapping: Mapping, src: Source, rows: list[Row], lookups) -> None:
    primary = mapping.primary
    for r in rows:
        parts = []
        for pos, f in enumerate(src.key):
            canonical = primary.key[pos]              # steps are named by the primary's field
            steps = src.normalise.get(f) or src.normalise.get(canonical) \
                or mapping.normalise.get(f) or mapping.normalise.get(canonical) or []
            parts.append(normalise(r.fields.get(f, ""), steps, lookups))
        r.key = tuple(parts)


def _template(tpl: str, fields: dict[str, str], fallback: str) -> str:
    if not tpl:
        return fallback
    try:
        out = tpl.format_map(defaultdict(str, fields)).strip()
    except (ValueError, IndexError):
        raise MappingError(f"bad template {tpl!r}") from None
    return out or fallback


def safe_stem(s: str) -> str:
    """A file name without the characters a file system or a wikilink cannot hold."""
    return _UNSAFE.sub("-", s).strip(" .-") or "note"


# ── the join ────────────────────────────────────────────────────────────────

def _show_key(key: tuple[str, ...]) -> str:
    return " | ".join(key)


def _canonical(attr: str, known: dict[str, str]) -> str | None:
    """The attribute of `known` (header key → name) that `attr` is: same name without case and
    punctuation, or the same name when one of the two carries no unit. None: a new attribute."""
    k = header_key(attr)
    if k in known:
        return known[k]
    for name in known.values():
        if header_key(unitless(name)) == header_key(unitless(attr)) and not (unit_of(name) and unit_of(attr)):
            return name
    return None


def plan(mapping: Mapping) -> Plan:
    """Join the sources and compare what they both report. Reads files, writes nothing."""
    out = Plan(mapping)
    lookups = _lookups(mapping)
    primary = mapping.primary
    prows = read_source(mapping, primary, out)
    _keys(mapping, primary, prows, lookups)
    for r in prows:                               # a field that is not a key can be normalised too
        for f, steps in primary.normalise.items():
            if f in r.fields and f not in primary.key:
                r.fields[f] = normalise(r.fields[f], steps, lookups)

    # records: one per primary row, identified by the id fields
    ids = Counter("|".join(r.fields.get(f, "") for f in mapping.entity.id) for r in prows)
    seen_stems: Counter = Counter()
    for r in prows:
        key_id = "|".join(r.fields.get(f, "") for f in mapping.entity.id)
        if not key_id.replace("|", ""):
            out.problems.append(Problem("missing_key", primary.name, detail=f"{r.origin}: no value in "
                                        f"{', '.join(mapping.entity.id)}"))
            continue
        if ids[key_id] > 1:
            continue
        title = _template(mapping.entity.title, r.fields, key_id)
        stem = safe_stem(_template(mapping.entity.file, r.fields, key_id))
        seen_stems[stem.casefold()] += 1
        rec = Record(key_id=key_id, fields=dict(r.fields), title=title, stem=stem,
                     group=r.fields.get(mapping.entity.group, "") if mapping.entity.group else "",
                     origin=r.origin, ref=r.fields.get("_ref", ""), key=r.key)
        rec.sources[primary.name] = r.origin
        for attr, v in r.values.items():
            rec.values[attr] = {primary.name: v}
        out.records.append(rec)
    for key_id, n in sorted(ids.items()):
        if n > 1 and key_id.replace("|", ""):
            out.problems.append(Problem("duplicate_id", primary.name, key=key_id,
                                        detail=f"{n} records of {primary.name} have the id {key_id!r}: "
                                               "none was written",
                                        candidates=[r.origin for r in prows if "|".join(
                                            r.fields.get(f, "") for f in mapping.entity.id) == key_id]))
    for rec in out.records:                       # two ids, one file name: the id makes it unique
        if seen_stems[rec.stem.casefold()] > 1:
            rec.stem = safe_stem(f"{rec.stem} {rec.key_id}")
    out.records.sort(key=lambda r: r.key_id)
    out.stats["records"] = len(out.records)

    for src in mapping.secondary:
        rows = read_source(mapping, src, out)
        _keys(mapping, src, rows, lookups)
        index: dict[tuple, list[Row]] = defaultdict(list)
        for r in rows:
            if not all(r.key):
                out.problems.append(Problem("missing_key", src.name, detail=f"{r.origin}: no value in "
                                            + ", ".join(f for f, k in zip(src.key, r.key) if not k)))
                continue
            index[r.key].append(r)
        prefixes = [{k[:n] for k in index} for n in range(len(src.key) + 1)]
        matched: set[tuple] = set()
        joined: list[tuple[Record, Row]] = []
        for rec in out.records:
            hits = index.get(rec.key, [])
            if len(hits) == 1:
                matched.add(rec.key)
                rec.sources[src.name] = hits[0].origin
                joined.append((rec, hits[0]))
                out.stats[f"joined:{src.name}"] += 1
            elif len(hits) > 1:
                matched.add(rec.key)
                rec.absent[src.name] = f"ambiguous: {len(hits)} rows have the key {_show_key(rec.key)}"
                out.stats[f"ambiguous:{src.name}"] += 1
            else:
                depth = max(n for n in range(len(src.key) + 1) if rec.key[:n] in prefixes[n])
                what = (f"{primary.key[depth]} {rec.key[depth]!r} not in {src.name}"
                        if depth < len(src.key) else "not found")
                rec.absent[src.name] = what
                out.stats[f"not_in_source:{src.name}"] += 1
                out.stats[f"not_in_source:{src.name}:{primary.key[depth] if depth < len(src.key) else '?'}"] += 1
        for key in sorted(k for k, hits in index.items() if len(hits) > 1):
            recs = [r.key_id for r in out.records if r.key == key]
            out.problems.append(Problem(
                "ambiguous", src.name, key=_show_key(key), records=recs,
                detail=f"{len(index[key])} rows of {src.name} have the key {_show_key(key)}"
                       + (f"; {len(recs)} record(s) took no value from it" if recs else "; no record has it"),
                candidates=[r.origin for r in index[key]]))
        pkeys = sorted({_show_key(r.key) for r in out.records})
        for key in sorted(k for k in index if k not in matched):
            out.stats[f"orphan_rows:{src.name}"] += len(index[key])
            out.problems.append(Problem(
                "orphan_row", src.name, key=_show_key(key),
                detail=f"{index[key][0].origin}: no record of {primary.name} has the key {_show_key(key)}",
                candidates=difflib.get_close_matches(_show_key(key), pkeys, n=3, cutoff=0.75)))
        _take_values(out, src, joined)

    _classify(out)
    return out


def _nearer(value: str, other: str, own: str) -> bool:
    """True when `value` is strictly nearer to `other` than to `own` (numbers by distance, texts
    by equality)."""
    v, o, w = number(value), number(other), number(own)
    if v is None or o is None or w is None:
        fold = lambda s: str(s).strip().casefold()
        return fold(value) == fold(other) != fold(own)
    return abs(v - o) < abs(v - w)


def _take_values(out: Plan, src: Source, joined: list[tuple[Record, Row]]) -> None:
    """Put the joined rows' values on their records, under the record's attribute names. Columns
    that look exchanged in one table are reported and left out."""
    mapping = out.mapping
    primary = mapping.primary.name
    per: list[tuple[Record, Row, dict[str, str]]] = []
    for rec, row in joined:
        known = {header_key(a): a for a in rec.values}
        vals: dict[str, str] = {}
        for attr, v in row.values.items():
            name = _canonical(attr, known) or attr
            cu, au = unit_of(v) if number(v) is not None else "", unit_of(name)
            if cu and au and header_key(cu) != header_key(au):
                out.stats["other_unit"] += 1     # "2,2 lb/ft" under "Weight (kg/m)": not comparable
                continue
            vals.setdefault(name, v)
        per.append((rec, row, vals))
    by_table: dict[str, list[tuple[Record, dict[str, str]]]] = defaultdict(list)
    for rec, row, vals in per:
        by_table[row.table].append((rec, vals))
    dropped: dict[str, set[str]] = defaultdict(set)
    for table, items in sorted(by_table.items()):
        attrs = sorted({a for _, vals in items for a in vals})
        for i, a in enumerate(attrs):
            for b in attrs[i + 1:]:
                both = [(rec, vals) for rec, vals in items if a in vals and b in vals
                        and primary in rec.values.get(a, {}) and primary in rec.values.get(b, {})]
                if len(both) < 2:
                    continue
                diff = lambda x, y: differs(x, y, mapping.precision, mapping.tolerance)
                # every value must be nearer to the other column's than to its own, in both
                # directions, and one direction must agree outright on at least half the rows:
                # a table whose other column was also revised is still recognised
                if not all(_nearer(vals[a], rec.values[b][primary], rec.values[a][primary]) and
                           _nearer(vals[b], rec.values[a][primary], rec.values[b][primary])
                           for rec, vals in both):
                    continue
                same_ab = sum(not diff(vals[a], rec.values[b][primary]) for rec, vals in both)
                same_ba = sum(not diff(vals[b], rec.values[a][primary]) for rec, vals in both)
                if 2 * max(same_ab, same_ba) < len(both):
                    continue
                dropped[table].update((a, b))
                out.problems.append(Problem(
                    "swapped_columns", src.name, key=table, records=[rec.key_id for rec, _ in both],
                    detail=f"{table}: the values under {a!r} and {b!r} match {primary}'s when "
                           f"exchanged, on the {len(both)} joined row(s); neither column was compared",
                    candidates=[a, b]))
    for rec, row, vals in per:
        for attr, v in vals.items():
            if attr in dropped.get(row.table, ()):
                continue
            rec.values.setdefault(attr, {})[src.name] = v


def _classify(out: Plan) -> None:
    m = out.mapping
    for rec in out.records:
        for attr, by in rec.values.items():
            if len(by) < 2:
                out.stats["single_source"] += 1
                continue
            out.stats["values_compared"] += 1
            vals = list(by.values())
            pairs = [(a, b) for i, a in enumerate(vals) for b in vals[i + 1:]]
            if any(differs(a, b, m.precision, m.tolerance) for a, b in pairs):
                rec.conflicts.append(attr)
                out.stats["conflicts"] += 1
            elif any(str(a).strip().casefold() != str(b).strip().casefold() and
                     not (number(a) is not None and number(a) == number(b)) for a, b in pairs):
                rec.precision_only.append(attr)
                out.stats["precision_only"] += 1
            else:
                rec.agreed.append(attr)
                out.stats["agreed"] += 1
        if rec.conflicts:
            out.stats["conflict_records"] += 1
    out.stats["groups"] = len(out.groups())
    out.stats["problems"] = len(out.problems)
