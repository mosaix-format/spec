"""Anonymisation of the benchmark corpus.

Everything that names the company, its brands, its systems or its article codes is replaced
before a file leaves the private repository. The mapping is deterministic (HMAC with a secret
salt), so the same code gets the same pseudonym in every source: the two sources still join on
the same keys, which is what the benchmark measures. Physical values (weights, pressures,
sizes) and public standards (ISO, EN, API, DIN, NPT, BSP) are kept: they are not identifying
on their own and the contradictions live in them.

The salt never goes into the repository: pass it with MOSAIX_BENCH_SALT. Without the salt the
pseudonyms cannot be reversed; the mapping table is written only to the private output folder.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import string
from pathlib import Path

TOKEN_RE = re.compile(r"[A-Za-z0-9]+")

# Everything that names the company (brands, its systems, its document titles, short code
# suffixes) is in a PRIVATE config file, never in this repository: MOSAIX_BENCH_PRIVATE=<path>.
# Format: {"sources": [[regex, replacement], ...], "brands": {"original": "pseudonym", ...},
#          "extra_codes": ["..."], "leak_terms": ["regex", ...], "erp_source_key": "...",
#          "catalogue_source_key": "..."}
# Pseudonyms should have the same length as the originals: summaries keep their 120-240 chars.

# Public standards and generic size/unit tokens: never remapped even if they look like codes.
KEEP_RE = re.compile(
    r"^(dn\d+(x\d+)?|pn\d+|en\d*|iso\d*|api\d*|din\d*|sae\d*|npt\w*|bsp\w*|unf|jic|orfs|asa\d*|"
    r"\d+k|\d+(mm|bar|psi|in|m|kg|lb|ft)|fig\d*|r\d|r\d\d|1h|2a|2b|\d+(st|nd|rd|th)|"
    r"svk\w*|spk\w*|hdk\w*|fpk\w*|cl\d+|ul\d+|v\d|rev\d*|p\d{3}|"
    r"\d+(kn|s|mins|m)|m\d+x\d+|head\d|od\d+|[a-z]{1,2}\d{1,2}|100r\d+|en\d+|iso\d+|din\d+|fig\d+|bsp\d+)$", re.I)


def _case_like(src: str, dst: str) -> str:
    if src.isupper():
        return dst.upper()
    if src[:1].isupper() and src[1:].islower():
        return dst.capitalize()
    if src.islower():
        return dst.lower()
    return "".join(d.upper() if s.isupper() else d.lower() for s, d in zip(src, dst))


def load_private(path: str | None) -> dict:
    if not path:
        raise SystemExit("MOSAIX_BENCH_PRIVATE is not set (path of the private anonymisation config)")
    return json.loads(Path(path).read_text(encoding="utf-8"))


class Anonymizer:
    def __init__(self, salt: str, private: dict):
        if not salt or len(salt) < 12:
            raise SystemExit("MOSAIX_BENCH_SALT missing or too short (>= 12 characters)")
        self.key = salt.encode("utf-8")
        self.sources = [(re.compile(rx, re.I), repl) for rx, repl in private.get("sources", [])]
        self.brands = {k.lower(): v for k, v in private.get("brands", {}).items()}
        self.brand_re = (re.compile("|".join(sorted(map(re.escape, self.brands), key=len, reverse=True)), re.I)
                         if self.brands else None)
        self.extra_codes = {c.lower() for c in private.get("extra_codes", [])}
        self.leak_terms = list(self.brands) + list(private.get("leak_terms", []))
        self.codes: set[str] = set()          # lower-case tokens to remap
        self.mapping: dict[str, str] = {}     # lower-case original -> lower-case pseudonym
        self._used: set[str] = set()

    # -- collection ---------------------------------------------------------------------------
    def add_code(self, value: str) -> None:
        for tok in TOKEN_RE.findall(value or ""):
            t = tok.lower()
            if KEEP_RE.match(t):
                continue
            if any(c.isdigit() for c in t) and any(c.isalpha() for c in t):
                self.codes.add(t)
            elif t.isdigit() and len(t) >= 6:          # ERP item codes, product code suffixes
                self.codes.add(t)
            elif t in self.extra_codes:
                self.codes.add(t)

    def add_letter_code(self, value: str) -> None:
        """Article codes made of letters only (e.g. sleeves): only when the source says it is a code."""
        for tok in TOKEN_RE.findall(value or ""):
            t = tok.lower()
            if len(t) >= 5 and not KEEP_RE.match(t):
                self.codes.add(t)

    # -- mapping ------------------------------------------------------------------------------
    def _pseudo(self, t: str) -> str:
        if t in self.mapping:
            return self.mapping[t]
        counter = 0
        while True:
            digest = hmac.new(self.key, f"{t}:{counter}".encode(), hashlib.sha256).digest()
            out = []
            for i, c in enumerate(t):
                b = digest[i % len(digest)] ^ (i * 31 % 256)
                if c.isdigit():
                    # keep a leading digit non-zero so that "0123" style codes keep their length
                    out.append(string.digits[b % 10])
                elif c.isalpha():
                    out.append(string.ascii_lowercase[b % 26])
                else:
                    out.append(c)
            p = "".join(out)
            if p not in self._used and p not in self.codes:
                break
            counter += 1
        self._used.add(p)
        self.mapping[t] = p
        return p

    def text(self, s: str) -> str:
        for rx, repl in self.sources:
            s = rx.sub(lambda m, r=repl: _case_like(m.group(0), r), s)
        if self.brand_re:
            s = self.brand_re.sub(lambda m: _case_like(m.group(0), self.brands[m.group(0).lower()]), s)
        s = EMAIL_RE.sub("[email]", s)
        s = URL_RE.sub("[url]", s)
        s = PHONE_RE.sub("[phone]", s)

        def sub(m: re.Match) -> str:
            tok = m.group(0)
            t = tok.lower()
            if t in self.codes:
                return _case_like(tok, self._pseudo(t))
            return tok
        return TOKEN_RE.sub(sub, s)


class PassThrough:
    """The Anonymizer's interface for a corpus with nothing to hide (synthetic_corpus.py): text is
    kept as it is. `leak_terms` (regexes) still go to the leak report, so a synthetic corpus can be
    checked against a private list of names without that list entering the repository."""

    def __init__(self, leak_terms: list[str] | None = None):
        self.leak_terms = list(leak_terms or [])
        self.codes: set[str] = set()
        self.mapping: dict[str, str] = {}
        self._used: set[str] = set()

    def add_code(self, value: str) -> None:
        pass

    def add_letter_code(self, value: str) -> None:
        pass

    def text(self, s: str) -> str:
        return s


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.I)
PHONE_RE = re.compile(r"(?:\+|00)\d[\d\s().-]{7,}\d")


def leak_report(texts: dict[str, str], originals: set[str], leak_terms: list[str]) -> dict:
    """Look for anything that survived: brand names, original codes, contact data."""
    brand_hits: dict[str, int] = {}
    code_hits: dict[str, int] = {}
    contact_hits = 0
    for name, t in texts.items():
        for m in (re.finditer("|".join(leak_terms), t, re.I) if leak_terms else []):
            brand_hits[name] = brand_hits.get(name, 0) + 1
        toks = {x.lower() for x in TOKEN_RE.findall(t)}
        hit = toks & originals
        if hit:
            code_hits[name] = len(hit)
        contact_hits += len(EMAIL_RE.findall(t)) + len(URL_RE.findall(t))
    return {"brand_hits": brand_hits, "code_hits": code_hits, "contact_hits": contact_hits}
