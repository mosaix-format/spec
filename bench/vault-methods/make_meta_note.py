"""The conformant meta note of the Mosaix vault (PROTOCOL.md, level A3): the vault's own
_meta/Conventions.md with the two declarations the spec asks for (§3.3, §5.4) and the built
vault lacks:

  family     its allowed values: the family codes, each with the family's name, read from the
             vault (every item's `family` and its `belongs to` relation);
  cataloghi  declared: the catalogues that print the item, absent when only the ERP API gives it.

It is derived from the vault, never written by hand, and the vault itself is not changed: a
local run with --access schema --meta-note <this file> gives it to the model in place of the
vault's note.

Usage:
  python make_meta_note.py --vault vaults-synth/MX --out meta/MX-Conventions-conformant.md
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def family_codes(vault: Path) -> dict[str, str]:
    sys.path.insert(0, str(HERE.parent.parent / "mosaix-py" / "src"))
    from mosaix.query import Vault
    out: dict[str, set] = {}
    for r in Vault(vault).records({"types": ["item"]}):
        code = r.get("family")
        names = {rel.to for rel in r.relations if rel.type == "belongs to"}
        if code:
            out.setdefault(code, set()).update(names)
    bad = {c: n for c, n in out.items() if len(n) != 1}
    if bad:
        raise SystemExit(f"family codes without one name: {bad}")
    return {c: next(iter(n)) for c, n in sorted(out.items())}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    text = (a.vault / "_meta" / "Conventions.md").read_text(encoding="utf-8")
    codes = family_codes(a.vault)
    values = "; ".join(f"{c} = {n}" for c, n in codes.items())
    family = f'family: "string, the family code, one of: {values}"'
    new, n = re.subn(r"family: string(?=[,}])", family, text, count=1)
    if n != 1:
        raise SystemExit("no `family: string` in domain_keys")
    new, n = re.subn(r"(domain_keys: \{)", r'\1cataloghi: "list, the catalogues that print the item '
                                            r'(catalogue 2022); absent when only the ERP API gives it", ',
                     new, count=1)
    if n != 1:
        raise SystemExit("no domain_keys")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(new, encoding="utf-8", newline="\n")
    print(f"{a.out}: {len(codes)} family codes, {len(new)} chars "
          f"(was {len(text)}), sha256 {hashlib.sha256(new.encode()).hexdigest()[:16]}")


if __name__ == "__main__":
    main()
