"""Anonymise the questions of the retrieval test and check what is published for leaks.

Same anonymisation as the Mosaix vs RAG benchmark (bench/rag-vs-mosaix/anonymize.py): the same
private config (MOSAIX_BENCH_PRIVATE: brands, system names, leak terms) and the same secret salt
(MOSAIX_BENCH_SALT), so a code gets the same pseudonym here and in that corpus. Article codes are
collected from the fixed vault the way build_corpus.py collects them; public standards and
physical values are kept.

Two commands:

  anonymize  --run <private run folder> --vault <fixed vault>
             -> <run>/questions.anon.json (publishable only if the check passes)
                <run>/_private/mapping.json, <run>/_private/originals.json (never published)
             then checks questions.anon.json and exits 1 on any leak.

  check      --run <private run folder> FILE_OR_FOLDER ...
             scans every text file given (the files to publish) and exits 1 if one holds a brand
             or another term of the private config, an original article code, an e-mail or a URL.

Usage:
  MOSAIX_BENCH_SALT=... MOSAIX_BENCH_PRIVATE=<private config.json> \
    python anonymize_questions.py anonymize --run <run> --vault <vault>
  MOSAIX_BENCH_PRIVATE=<private config.json> python anonymize_questions.py check --run <run> bench/retrieval
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "rag-vs-mosaix"))
sys.path.insert(0, str(HERE.parent.parent))                       # repo root: mosaix_mcp

from anonymize import EMAIL_RE, URL_RE, Anonymizer, TOKEN_RE, load_private  # noqa: E402

TEXT_SUFFIXES = {".md", ".json", ".py", ".txt", ".html", ".csv"}


def collect_codes(anon: Anonymizer, vault: Path) -> None:
    """Every article code of the vault, as build_corpus.py collects them for the RAG benchmark."""
    from mosaix_mcp.vault import parse_frontmatter
    for p in sorted(vault.rglob("*.md")):
        text = p.read_text(encoding="utf-8")
        fm, _body = parse_frontmatter(text)
        anon.add_code(p.stem)
        for c in (fm or {}).get("codes") or []:
            anon.add_code(str(c))
        for m in re.finditer(r"^\| code \| (.+?) \|", text, re.M):         # ERP field table
            anon.add_letter_code(m.group(1))
        for ln in text.splitlines():
            if ln.split(":", 1)[0].strip() not in ("id", "rev", "content_hash"):
                anon.add_code(ln)


def leaks(texts: dict[str, str], originals: set[str], terms: list[str]) -> list[str]:
    """One line per leak found: brand or private term, original code, e-mail, URL."""
    found = []
    term_re = re.compile("|".join(terms), re.I) if terms else None
    for name, t in texts.items():
        if term_re:
            for m in term_re.finditer(t):
                found.append(f"{name}: private term")
        hit = {x.lower() for x in TOKEN_RE.findall(t)} & originals
        if hit:
            found.append(f"{name}: {len(hit)} original code(s)")
        if EMAIL_RE.search(t):
            found.append(f"{name}: e-mail")
        if URL_RE.search(t):
            found.append(f"{name}: URL")
    return found


def leak_terms(private: dict) -> list[str]:
    return [re.escape(b) for b in private.get("brands", {})] + list(private.get("leak_terms", []))


def cmd_anonymize(a) -> int:
    run, vault = Path(a.run), Path(a.vault)
    private = load_private(os.environ.get("MOSAIX_BENCH_PRIVATE"))
    anon = Anonymizer(os.environ.get("MOSAIX_BENCH_SALT", ""), private)
    collect_codes(anon, vault)
    originals = set(anon.codes)
    questions = json.loads((run / "questions.json").read_text(encoding="utf-8"))
    out = {qid: {"set": q["set"], "text_it": anon.text(q["text_it"]), "text_en": anon.text(q["text_en"])}
           for qid, q in questions.items()}
    priv = run / "_private"
    priv.mkdir(parents=True, exist_ok=True)
    (priv / "mapping.json").write_text(json.dumps(anon.mapping, indent=1, sort_keys=True), encoding="utf-8")
    (priv / "originals.json").write_text(json.dumps(sorted(originals)), encoding="utf-8")
    text = json.dumps(out, indent=1, ensure_ascii=False) + "\n"
    (run / "questions.anon.json").write_text(text, encoding="utf-8")
    changed = sum(out[q]["text_it"] != questions[q]["text_it"] or out[q]["text_en"] != questions[q]["text_en"]
                  for q in out)
    found = leaks({"questions.anon.json": text}, originals, leak_terms(private))
    print(f"{len(originals)} codes collected, {len(anon.mapping)} remapped in the questions, "
          f"{changed} of {len(out)} questions changed; leaks: {len(found)}")
    for f in found:
        print("  LEAK", f)
    return 1 if found else 0


def cmd_check(a) -> int:
    run = Path(a.run)
    private = load_private(os.environ.get("MOSAIX_BENCH_PRIVATE"))
    originals = set(json.loads((run / "_private" / "originals.json").read_text(encoding="utf-8")))
    texts = {}
    for item in a.paths:
        p = Path(item)
        files = [p] if p.is_file() else [f for f in sorted(p.rglob("*")) if f.is_file()
                                         and not any(x.startswith((".", "__")) for x in f.relative_to(p).parts[:-1])]
        for f in files:
            if f.suffix.lower() in TEXT_SUFFIXES:
                texts[str(f)] = f.read_text(encoding="utf-8", errors="replace")
    found = leaks(texts, originals, leak_terms(private))
    print(f"{len(texts)} files checked; leaks: {len(found)}")
    for f in found:
        print("  LEAK", f)
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("anonymize")
    an.add_argument("--run", required=True)
    an.add_argument("--vault", required=True)
    ch = sub.add_parser("check")
    ch.add_argument("--run", required=True)
    ch.add_argument("paths", nargs="+")
    a = ap.parse_args(argv)
    return cmd_anonymize(a) if a.cmd == "anonymize" else cmd_check(a)


if __name__ == "__main__":
    raise SystemExit(main())
