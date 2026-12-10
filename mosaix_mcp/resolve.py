"""Search step 0 (#33): before ranking text, find the notes the question names.

A question that contains a note's title, its `id` or a product code (e.g. `AB-1234/5`) is about
that note. Text ranking finds it badly: on the benchmark corpus the right note was in the top 3
in 39% of cases with fusion ranking and in 100% when resolved by title, and the tokenizer splits
codes. So `search` resolves names first and ranks text after.

Three kinds of match, in this order:

- **id**: a ULID in the question equal to a note's `id`;
- **title**: the note's title (or file name) appears in the question as whole words; a longer
  title wins over a shorter one it contains ("Valve price 2026" before "Valve");
- **code**: a code-like token (letters and digits joined by `-`, `/`, `.` or `_`, with at least
  one digit) found as a whole token in a note's title, keywords, entity names, any other
  frontmatter value, then the body.

Standard library only.
"""
from __future__ import annotations

import re
import unicodedata

ULID_TOKEN = re.compile(r"\b[0-7][0-9A-HJKMNP-TV-Z]{25}\b", re.IGNORECASE)
CODE_TOKEN = re.compile(r"(?<![\w])[A-Za-z0-9]+(?:[-/._][A-Za-z0-9]+)+(?![\w])")
MIN_TITLE = 4          # shorter titles ("Q1", "Home"?) only count when they are the whole question


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def codes_in(query: str) -> list[str]:
    """Code-like tokens of the question: `AB-1234/5`, `PN.778-2`, never plain words or numbers."""
    out = []
    for tok in CODE_TOKEN.findall(query):
        tok = tok.strip("./-_")
        if any(c.isdigit() for c in tok) and any(c in "-/._" for c in tok) and tok not in out:
            out.append(tok)
    return out


def _has_token(text: str, code: str) -> bool:
    return re.search(r"(?<![\w/.-])" + re.escape(code) + r"(?![\w/-]|\.\w)", text, re.IGNORECASE) is not None


def _flat(value) -> str:
    if isinstance(value, dict):
        return " ".join(_flat(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_flat(v) for v in value)
    return str(value)


def resolve(notes: dict, query: str, include_superseded: bool, is_superseded) -> list[tuple[str, str]]:
    """[(rel, match)] for the notes the question names, best first; `match` is id, title or code."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(rel: str, how: str) -> None:
        if rel not in seen:
            seen.add(rel)
            found.append((rel, how))

    live = [(rel, n) for rel, n in notes.items()
            if include_superseded or not is_superseded(n["stem"], n["fm"])]

    ids = {t.upper() for t in ULID_TOKEN.findall(query)}
    if ids:
        for rel, n in live:
            if str((n["fm"] or {}).get("id", "")).upper() in ids:
                add(rel, "id")

    q = _norm(query)
    padded = f" {q} "
    titled = []
    for rel, n in live:
        names = {_norm((n["fm"] or {}).get("title", n["stem"])), _norm(n["stem"])}
        best = 0
        for name in names:
            if not name:
                continue
            if name == q or (len(name) >= MIN_TITLE and f" {name} " in padded):
                best = max(best, len(name) + (1000 if name == q else 0))
        if best:
            titled.append((best, rel))
    for _, rel in sorted(titled, key=lambda x: (-x[0], x[1])):
        add(rel, "title")

    for code in codes_in(query):
        meta_hits, body_hits = [], []
        for rel, n in live:
            fm = n["fm"] or {}
            if _has_token(_flat(fm) + " " + n["stem"], code):
                meta_hits.append(rel)
            elif _has_token(n["body"], code):
                body_hits.append(rel)
        for rel in sorted(meta_hits) + sorted(body_hits):
            add(rel, "code")
    return found
