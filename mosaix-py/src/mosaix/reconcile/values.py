"""Values as sources write them: numbers, decimals, units, column names, and the rule that says
when two of them differ.

Ported from the owner's slim-synth (`slim_synth/reconcile/tables.py` @ 9540ff2), where the rules
were measured on real catalogues, and from this repository's `bench/rag-vs-mosaix/build_corpus.py`
(`decimals`, `num`, `differs`), which now imports them from here:

- a column and an attribute are the same when their names are equal without case, spaces and
  punctuation (`ID (mm)` = `I.D. mm`), see `header_key`;
- a name without a unit is the same quantity as the name with one (`Weight` = `Weight (kg/m)`),
  but two different units are never compared (`Weight (lb/ft)` is not `Weight (kg/m)`);
- two numbers are compared at the precision of the less precise one: a catalogue printing 0.82
  for 0.818 rounded it and does not contradict it.

Standard library only.
"""
from __future__ import annotations

import re

_NUMBER = re.compile(r"[-+]?\d+([.,]\d+)?")
#: a number followed by its unit, as a person writes it in a table ("1,02 kg/m", "250 bar"): the
#: unit has no digit, so a code ("EDH-2SN-10"), a range ("6-8") or a size ("6 x 2") stay texts
_WITH_UNIT = re.compile(r"([-+]?\d+(?:[.,]\d+)?)\s*([^\d\s.,+\-][^\d]*)")

PRECISION_RULES = ("least-precise", "exact")


def header_key(s) -> str:
    """A column or attribute name for comparisons: lowercase letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _numeric(s) -> str | None:
    t = str(s).strip().replace(" ", "").replace("\u202f", "")
    if _NUMBER.fullmatch(t):
        return t
    m = _WITH_UNIT.fullmatch(str(s).strip().replace("\u202f", " "))
    return m.group(1) if m else None


def number(s) -> float | None:
    """A number as written ("1,876", "2.445", "12"), also with its unit after it ("1,02 kg/m"),
    or None (a range, a text, a code)."""
    t = _numeric(s)
    return float(t.replace(",", ".")) if t is not None else None


def decimals(v) -> int:
    """The decimals a value is written with: "0.818" → 3, "12" → 0, "1,02 kg/m" → 2."""
    t = _numeric(v) or str(v).strip()
    m = re.search(r"[.,](\d+)$", t)
    return len(m.group(1)) if m else 0


def num(v) -> float | None:
    """A plain number ("3.78", "3,78"), or None. Stricter than `number`: no unit after it."""
    try:
        return float(str(v).strip().replace(",", "."))
    except ValueError:
        return None


def unit_of(s) -> str:
    """The unit of a name ("Weight (kg/m)" → "kg/m") or of a cell ("1,02 kg/m" → "kg/m")."""
    t = str(s or "").strip()
    m = re.search(r"\(([^)]*)\)\s*$", t)
    if m:
        return m.group(1).strip()
    m = _WITH_UNIT.fullmatch(t.replace("\u202f", " "))
    return m.group(2).strip() if m else ""


def unitless(s) -> str:
    """A column or attribute name without its unit in brackets: "Weight (kg/m)" → "Weight"."""
    return re.sub(r"\s*\([^)]*\)\s*", " ", str(s or "")).strip() or str(s or "")


def differs(a, b, rule: str = "least-precise", tolerance: float = 0.0) -> bool:
    """True when two values contradict each other.

    `least-precise` (default): numbers are rounded to the decimals of the less precise one, then
    compared; texts are compared without case and outer spaces. `exact`: numbers must be equal as
    numbers (3.50 = 3.5), nothing is rounded. `tolerance` is a relative difference under which two
    numbers never differ (0.005 = half a percent); 0 turns it off."""
    x, y = number(a), number(b)
    if x is None or y is None:
        return str(a).strip().casefold() != str(b).strip().casefold()
    if tolerance and abs(x - y) <= tolerance * max(abs(x), abs(y)):
        return False
    if rule == "exact":
        return x != y
    d = min(decimals(a), decimals(b))
    return round(x, d) != round(y, d)


def precision_only(a, b) -> bool:
    """Two numbers written differently that do not differ once rounded: 0.818 and 0.82."""
    x, y = number(a), number(b)
    return x is not None and y is not None and x != y and not differs(a, b)
