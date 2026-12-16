"""validate_note(note) and validate_vault(path) → Report.

validate_vault runs the reference checker (`_audit.py`, generated from the repository's
`audit_reference.py` by scripts/sync_checker.py and guarded by tests/test_audit_sync.py), so the library and the
checker always give the same verdict: same codes, same version handling (a vault declaring
1.x is checked with the 1.x rules), dossiers included.

validate_note checks one note on its own: the rules that do not need the rest of the vault.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import _audit


@dataclass
class Issue:
    code: str
    message: str
    path: str | None = None


@dataclass
class Report:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    info: list[Issue] = field(default_factory=list)
    target: str = "2.0"                 # "2.0", or "1.x" for a vault that declares 1.x
    declared: str | None = None         # the `mosaix:` value of the meta note
    would_fail_2_0: int | None = None   # 1.x mode: findings that are errors under 2.0
    profile: str = "full"               # "lite": errors outside the lite set reported as warnings
    demoted: int = 0                    # lite: how many errors became warnings

    @property
    def conformant(self) -> bool:
        return not self.errors

    @property
    def is_conformant(self) -> bool:
        return not self.errors

    def _add(self, severity: str, f: "_audit.Finding") -> None:
        issue = Issue(code=f.code, message=str(f), path=f.rel)
        {"error": self.errors, "warning": self.warnings, "info": self.info}[severity].append(issue)


def validate_vault(path: Path | str, *, check_rev: bool = False, exclude: tuple[str, ...] = (),
                   target: str | None = None, profile: str = "full") -> Report:
    """Validate an entire vault with the reference checker. `target` ("1.3", "2.0") overrides
    the version the vault declares in its meta note. `profile="lite"` keeps as errors only a
    missing frontmatter, a missing, invalid or duplicate `id` and unresolved links (#33)."""
    r = _audit.audit(Path(path), check_rev=check_rev, exclude=exclude, target=target, profile=profile)
    report = Report(target=r["target"], declared=r["mosaix"], would_fail_2_0=r["would_fail_2_0"],
                    profile=profile, demoted=r.get("demoted", 0))
    for f in r["findings"]:
        sev = f["severity"]
        issue = Issue(code=f["code"] or "", message=f["message"], path=f["path"])
        {"error": report.errors, "warning": report.warnings, "info": report.info}[sev].append(issue)
    return report


def validate_note(note, *, entity_types: set[str] | None = None, target: str = "2.0") -> Report:
    """Validate a single Note: CORE keys, `id`, the optional keys and the dossier map.
    Vault-level checks (links, orphans, duplicate ids, taxonomy) need validate_vault."""
    report = Report(target="1.x" if str(target).startswith("1") else "2.0")
    v2 = report.target == "2.0"
    rel = str(note.path)
    et = entity_types or _audit.ENTITY_TYPES

    if note.frontmatter_raw is None:
        report._add("error", _audit._e("E001", rel=rel))
        return report
    raw = note.frontmatter_raw
    if note.path and Path(note.path).is_file():
        # the checker's parser reads nested maps (the `dossier` block); the library's light one does not
        raw = _audit.parse_frontmatter(Path(note.path).read_text(encoding="utf-8", errors="replace"))[0] or raw
    fm = _audit.normalise(raw)  # same aliases as the checker, dossier map included

    for k in _audit.CORE_KEYS:
        if k != "title" and (k not in fm or fm[k] in ("", [], None)):
            report._add("error", _audit._e("E002", rel=rel, key=k))
    s = str(fm.get("summary", ""))
    if s and not (120 <= len(s) <= 240):
        report._add("error", _audit._e("E003", rel=rel, len=len(s)))
    kw = fm.get("keywords", [])
    if isinstance(kw, list) and kw and not (6 <= len(kw) <= 8):
        report._add("error", _audit._e("E004", rel=rel, count=len(kw)))
    for e in fm.get("entities", []) or []:
        if isinstance(e, dict):
            t = e.get("type", "")
            if not t or not isinstance(t, str):
                report._add("error", _audit._e("E005", rel=rel, type=t))
            elif t.lower() not in et:
                report._add("warning", _audit._w("W009", rel=rel, type=t))

    nid = fm.get("id")
    if not nid:
        report._add(*(("error", _audit._e("E018", rel=rel)) if v2 else ("warning", _audit._w("W003", rel=rel))))
    elif not _audit.ULID_RE.match(str(nid)):
        report._add(*(("error", _audit._e("E019", rel=rel, value=nid)) if v2
                      else ("warning", _audit._w("W004", rel=rel, value=nid))))

    if v2:
        q = fm.get("question")
        if isinstance(q, str) and q.strip() and not q.strip().endswith("?"):
            report._add("error", _audit._e("E021", rel=rel))
        o = fm.get("origin")
        if isinstance(o, str) and o.strip():
            ov = _audit.NOTE_ORIGIN_ALIASES.get(o.strip().lower(), o.strip().lower())
            if ov not in _audit.NOTE_ORIGINS:
                report._add("error", _audit._e("E022", rel=rel, value=o))
        a = fm.get("as_of")
        if a not in (None, "", []) and not _audit.DATE_RE.match(str(a).strip()):
            report._add("error", _audit._e("E023", rel=rel, value=a))
        u = fm.get("updated")
        if u not in (None, "", []) and not _audit.DATE_RE.match(str(u).strip()):
            report._add("warning", _audit._w("W014", rel=rel, value=u))

    dos = fm.get("dossier")
    if isinstance(dos, dict):
        crit = dos.get("criterion") if isinstance(dos.get("criterion"), dict) else {}
        if not str(dos.get("kind") or "").strip():
            report._add("error", _audit._e("E016", rel=rel, key="dossier.kind"))
        if not str(crit.get("description") or "").strip():
            report._add("error", _audit._e("E016", rel=rel, key="dossier.criterion.description"))
        basis = str(dos.get("basis") or "").strip()
        if basis and basis not in _audit.DOSSIER_BASES:
            report._add("warning", _audit._w("W011", rel=rel, value=basis))
        if v2 and dos.get("_deprecated_origin"):
            report._add("warning", _audit._w("W012", rel=rel))

        def names(k):
            v = fm.get(k) or []
            return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
        excluded = set(names("excluded"))
        for x in sorted(excluded & (set(names("fragments")) | set(names("links")))):
            report._add("error", _audit._e("E017", rel=rel, note=x))
    return report
