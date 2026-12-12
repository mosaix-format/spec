"""Generate the public synthetic source vault for the Mosaix vs RAG benchmark (issue #39).

The private corpus of the counted runs comes from a real company vault and cannot be published:
even with every name pseudonymised, the ERP values are the company's own data and the physical
values of a catalogue can be matched back to it. This script builds, from a seed, an invented
product range with the SAME SHAPE as that vault, so anyone can rerun every arm:

  - an ERP API export (items, families, chapters, norms, applications, one catalog record), one
    note per record, with the same tables (`campo`, `attributo`) and sections (`Collegati`,
    `Unione API / catalogo`) the real import writes;
  - a 2022 PDF catalogue already converted to Markdown, one note per section, where hose families
    print a size table (family + dash size, never the item name) and fittings print a code table;
  - the reconciliation Mosaix does at import time: catalogue rows matched to ERP items by family +
    dash size (hoses) or by code (fittings), every value the two sources print differently kept
    in `values_by_source`, the note marked `to-confirm`;
  - `_truth/injected.jsonl`: the disagreements the generator injected, written BEFORE and apart
    from the reconciliation, so the gold set can be checked against an independent reference.

Every name is invented (syllable generator); standards (ISO, EN, SAE, API) are public and kept,
as in the private corpus. Same seed, same bytes: `EXPECTED.json` holds the hashes.

The output is the INPUT of `build_corpus.py`, exactly like the private vault_fisso run:
  python corpus-public/generate.py --out _synth/source
  MOSAIX_BENCH_PRIVATE=corpus-public/config.json python build_corpus.py --vault _synth/source --out _synth/corpus
(`build_public.py` does both, freezes the questions and checks the hashes.)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

SEED = 20261208
ERP = "ERPlink"                                   # source key, as in the private corpus
CATALOGUE = "catalogo PDF industrie 09-2022"      # source key, as in the private corpus
CATALOGUE_FILE = "catalogue-industrial-09-2022.pdf"
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

# dash size -> (ID mm nominal, ID in)
DASH = [(4, 6.4, '1/4"'), (5, 7.9, '5/16"'), (6, 9.5, '3/8"'), (8, 12.7, '1/2"'), (10, 15.9, '5/8"'),
        (12, 19.0, '3/4"'), (16, 25.4, '1"'), (20, 31.8, '1 1/4"'), (24, 38.1, '1 1/2"'),
        (32, 50.8, '2"'), (40, 63.5, '2 1/2"'), (48, 76.2, '3"'), (64, 101.6, '4"'),
        (80, 127.0, '5"'), (96, 152.4, '6"')]

HOSE_CHAPTERS = [
    # chapter, section, reinforcement options, WP bar options, standards, application
    ("Hydraulic Hose", "HYDRAULIC HOSE", ["two high tensile steel braids", "four high tensile steel spirals",
                                          "six high tensile steel spirals", "one textile braid"],
     [35, 140, 210, 280, 350, 420], ["ISO 18752", "SAE 100 R12", "EN 853 2SN", "EN 856 4SH", "SAE 100 R13"],
     "high pressure hydraulic lines, oil, lubricants, antifreeze solution, air and water"),
    ("Steam Hose", "STEAM HOSE", ["two high tensile steel braids"], [10, 18], ["EN ISO 6134", "ISO 6134 2A"],
     "saturated steam up to the rated pressure, hot water"),
    ("Fuel-Oil Hose", "FUEL-OIL HOSE", ["synthetic textile plies with helix steel wire", "synthetic textile plies"],
     [10, 15, 16, 20], ["EN 1761", "EN 12115", "BS 3492"], "petroleum products with up to 50% aromatic content"),
    ("Water Hose", "WATER HOSE", ["synthetic textile plies with helix steel wire", "synthetic textile plies"],
     [10, 15, 20], ["EN 12115"], "potable water, service water"),
    ("Chemical Hose", "CHEMICAL HOSE", ["synthetic textile plies with helix steel wire"], [10, 16],
     ["EN 12115", "FDA CFR 177.1520"], "acids and chemicals, see the chemical resistance chart"),
    ("Drilling Hose", "DRILLING HOSE", ["four high tensile steel spirals", "six high tensile steel spirals"],
     [345, 517, 690, 1034], ["API 7K", "API 16C"], "rotary drilling, vibrator and cementing lines"),
    ("Marine Hose", "MARINE HOSE", ["synthetic textile plies with helix steel wire"], [15, 21, 25],
     ["EN 1765", "OCIMF GMPHOM"], "ship to shore transfer of petroleum products"),
    ("Bulk Material Hose", "BULK MATERIAL HOSE", ["synthetic textile plies with helix steel wire"], [6, 10],
     ["EN 12115"], "cement, barite, sand and other abrasive bulk materials"),
]

FITTING_CHAPTERS = [
    # chapter, section, item word, materials, thread types
    ("Cam and Groove Couplings", "CAM AND GROOVE", "cam coupling", ["Aluminium", "Brass", "Stainless Steel", "PP"],
     ["BSPP", "NPT"]),
    ("Hammer Unions", "HAMMER UNIONS", "hammer union", ["Plated Steel", "Carbon Steel"], ["Fig. 602", "Fig. 1502"]),
    ("Flanged Fittings", "FLANGED FITTINGS", "flange", ["Plated Steel", "Stainless Steel"], ["PN16", "PN40", "ASA 150"]),
    ("Hydraulic Fitting", "HYDRAULIC FITTINGS", "hose fitting", ["Plated Steel", "Stainless Steel"],
     ["BSPT", "NPTF", "API", "JIC", "ORFS"]),
    ("Combination Nipples", "COMBINATION NIPPLES", "nipple", ["Plated Steel", "Stainless Steel"], ["BSPT", "NPT"]),
    ("Ground Joint Seals", "GROUND JOINT SEALS", "ground joint", ["Malleable Iron", "Plated Steel"], ["BSPP", "NPT"]),
    ("Dust Caps and Plugs", "DUST CAPS", "dust cap", ["Aluminium", "Brass", "Stainless Steel", "PP"], ["BSPP", "NPT"]),
    ("Safety Clamps", "CLAMPS", "safety clamp", ["Plated Steel", "Stainless Steel"], ["two-bolt", "single-bolt"]),
    ("Swivel Joints", "SWIVEL JOINTS", "swivel joint", ["Stainless Steel", "Plated Steel"], ["BSPP", "NPT", "Fig. 1502"]),
    ("Dry-Disconnect Couplings", "DRY-DISCONNECT", "dry coupling", ["Aluminium", "Stainless Steel"], ["BSPP", "NPT"]),
    ("Ferrules", "FERRULES", "ferrule", ["Plated Steel"], ["skive", "no-skive", "interlock"]),
]

NORMS = ["ISO 18752", "SAE 100 R12", "SAE 100 R13", "EN 853 2SN", "EN 856 4SH", "EN ISO 6134", "ISO 6134 2A",
         "EN 1761", "EN 12115", "BS 3492", "FDA CFR 177.1520", "API 7K", "API 16C", "EN 1765", "OCIMF GMPHOM",
         "EN 14420-7", "DIN 2817", "ISO 228-1", "ASME B1.20.1", "API Spec 16D"]
APPLICATIONS = ["Drilling", "Offshore Supply", "Refinery and Terminal"]

SYL = ["ar", "bel", "cor", "dan", "el", "fen", "gar", "hal", "il", "jor", "kel", "lin", "mor", "nel", "or",
       "pra", "quin", "ros", "sal", "tor", "ul", "vel", "wen", "xan", "yor", "zel", "tra", "flo", "ste", "gri"]
VARIANT_WORDS = ["Alpha", "Beta", "Gamma", "Delta", "Sigma", "Omega", "Nova", "Zeta"]
COMPANY_PAGES = [
    ("Example Co Office List", "Invented offices of the invented maker of this synthetic catalogue."),
    ("Example Co Contact Page", "Invented address and opening hours."),
    ("Example Co Presence Map", "Invented sales offices."),
    ("Example Co Warranty Page", "Invented warranty terms."),
    ("Example Co Product Range", "Invented list of divisions."),
    ("Example Co Supplier Profile", "Who the invented maker is."),
]


class Gen:
    def __init__(self, seed: int, scale: float):
        self.r = random.Random(seed)
        self.scale = scale
        self.used_names: set[str] = set()
        self.used_codes: set[str] = set()
        self.ulids: set[str] = set()
        self.erp_ids = iter(range(10000, 10 ** 6, 7))

    # -- identifiers -------------------------------------------------------------------------
    def ulid(self) -> str:
        while True:
            u = self.r.choice("01234567") + "".join(self.r.choice(CROCKFORD) for _ in range(25))
            if u not in self.ulids:
                self.ulids.add(u)
                return u

    def word(self, n: int | None = None) -> str:
        while True:
            w = "".join(self.r.choice(SYL) for _ in range(n or self.r.choice((2, 3)))).capitalize()
            if w not in self.used_names and len(w) >= 5:
                self.used_names.add(w)
                return w

    def code(self, fmt: str) -> str:
        """fmt: L = letter, D = digit, anything else literal."""
        while True:
            c = "".join(self.r.choice("abcdefghkmnprstuvwxz") if ch == "L" else
                        self.r.choice("0123456789") if ch == "D" else ch for ch in fmt)
            if c not in self.used_codes:
                self.used_codes.add(c)
                return c

    def erp_code(self) -> str:
        return self.code("1DDDDDD")

    def date(self, y0: int, y1: int) -> str:
        return f"{self.r.randint(y0, y1)}-{self.r.randint(1, 12):02d}-{self.r.randint(1, 28):02d}"


def fmt_erp(v: float, d: int) -> str:
    s = f"{v:.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def fmt_cat(v: float, d: int) -> str:
    return f"{v:.{d}f}".replace(".", ",")


def q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def flow(items) -> str:
    return "[" + ", ".join(q(x) for x in items) + "]"


def table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def kv_table(first: str, d: dict) -> str:
    return table([first, "valore"], [[k, str(v)] for k, v in d.items()])


def links_section(title: str, targets: list[str]) -> str:
    return f"## {title}\n" + "\n".join(f"- [[{t}]]" for t in targets) if targets else ""


PAD_KEYWORDS = ["industrial", "technical data", "product data", "synthetic corpus", "hose and fittings",
                "benchmark data", "catalogue 2022", "erp record"]
PAD_SUMMARY = " Synthetic record of the public Mosaix benchmark corpus; every name and value is invented."


def _fit(fm: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Keep the conformance bounds of the format: 6-8 keywords, a summary of 120-240 characters."""
    out = []
    for k, v in fm:
        if k == "keywords":
            kws = list(dict.fromkeys(json.loads(v)))
            kws += [w for w in PAD_KEYWORDS if w not in kws][:max(0, 6 - len(kws))]
            v = flow(kws[:8])
        elif k == "summary":
            t = json.loads(v)
            if len(t) < 120:
                t = (t.rstrip(".") + "." + PAD_SUMMARY)
            if len(t) > 240:
                t = t[:237].rsplit(" ", 1)[0].rstrip(",;") + "..."
            v = q(t)
        out.append((k, v))
    return out


def note(fm: list[tuple[str, str]], body: str) -> str:
    fm = _fit(fm)
    rev = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]
    lines = ["---"] + [f"{k}: {v}" for k, v in fm if v is not None] + [f"rev: {q(rev)}", "---"]
    return "\n".join(lines) + "\n" + body.rstrip() + "\n"


# ---------------------------------------------------------------------------------------------
def build(seed: int, scale: float) -> dict[str, str]:
    g = Gen(seed, scale)
    r = g.r
    files: dict[str, str] = {}
    injected: list[dict] = []
    families: list[dict] = []
    chapters: list[dict] = []

    def n(k: float) -> int:
        return max(1, round(k * scale))

    # 1. the world: chapters, families, items ---------------------------------------------------
    for ch, section, reinf, wps, stds, appl in HOSE_CHAPTERS:
        chap = {"title": ch, "kind": "hose", "families": [], "section": section}
        chapters.append(chap)
        for _ in range(n(17)):
            brand = g.word()
            variant = r.choice(VARIANT_WORDS + [""])
            wp = r.choice(wps)
            spirals = reinf.index(r.choice(reinf))
            short = g.code("LDL")
            start = r.randint(0, 7)
            sizes = DASH[start:start + r.randint(2, 7)]
            fam = {
                "kind": "hose", "chapter": ch, "section": section,
                "title": f"{brand.lower()} {wp * 10 if wp < 100 else wp} - {variant.lower() or 'standard'}",
                "page": f"{brand} {variant + ' ' if variant else ''}{ch}".strip(),
                "code": f"{short}-{g.code('LLD')}", "shortcode": short.upper(),
                "techname": f"HS_{g.code('DLL').upper()}", "reinforcement": reinf[spirals],
                "spirals": spirals, "wp": wp, "standards": r.sample(stds, min(len(stds), r.choice((1, 2)))),
                "application": appl, "sizes": sizes, "erp_id": next(g.erp_ids), "items": [],
                "updated": g.date(2019, 2023),
                "in_catalogue": r.random() < 0.72,
                "temp": r.choice(["-40 °C +100 °C", "-40 °C +121 °C", "-30 °C +80 °C", "-20 °C +150 °C"]),
            }
            suffixes = ["ag"] + (["ind"] if r.random() < 0.6 else []) + (["hn"] if r.random() < 0.15 else [])
            for dash, idmm, idin in sizes:
                wall = (2.5 + spirals * 1.6 + wp / 120) * (1 + idmm / 160)
                od = idmm + 2 * wall
                br = idmm * (5 + spirals * 1.2) + r.randint(-5, 5)
                kgm = (od ** 2 - idmm ** 2) * 0.00105 * (1.0 + 0.45 * spirals) + r.uniform(-0.02, 0.02)
                kgm = max(kgm, 0.08)
                row = {"dash": dash, "idmm": idmm, "idin": idin, "od": round(od, 1), "br": round(br),
                       "kgm": round(kgm, 3), "wp": wp}
                for suf in suffixes:
                    name = f"hs-{short}-{spirals + 1}s {brand.lower()} {variant.lower() or 'std'} -{dash} dn{round(idmm):03d} {suf}"
                    item = {"name": name, "row": row, "family": fam, "erp_id": next(g.erp_ids),
                            "codes": [g.erp_code(), (short + g.code("LLDDDDDLDLD")).upper()],
                            "updated": g.date(2020, 2024), "channel": "010" if suf != "hn" else "020"}
                    fam["items"].append(item)
            families.append(fam)
            chap["families"].append(fam)

    for ch, section, word, mats, threads in FITTING_CHAPTERS:
        chap = {"title": ch, "kind": "fitting", "families": [], "section": section}
        chapters.append(chap)
        for _ in range(n(12)):
            mat = r.choice(mats)
            thread = r.choice(threads)
            code = g.code("LDLDDDDD")
            fam = {
                "kind": "fitting", "chapter": ch, "section": section,
                "title": f"{word} {mat.lower()} {thread.lower()} {code}",
                "page": f"{mat} {thread} {word.title()} {code.upper()}",
                "code": code, "shortcode": code[:3].upper(), "techname": f"FT_{g.code('DLL').upper()}",
                "material": mat, "thread": thread, "erp_id": next(g.erp_ids), "items": [],
                "updated": g.date(2019, 2023), "in_catalogue": r.random() < 0.7,
                "standards": [r.choice(["ISO 228-1", "ASME B1.20.1", "EN 14420-7", "DIN 2817"])],
            }
            start = r.randint(0, 6)
            for dash, idmm, idin in DASH[start:start + r.randint(3, 9)]:
                for gender in r.sample(["m", "f"], r.choice((1, 2))):
                    lmm = round(idmm * 1.6 + 30 + r.randint(0, 20))
                    ch_mm = round(idmm * 1.25 + 12)
                    w = round((idmm / 25.4) ** 2 * (0.35 if mat in ("Aluminium", "PP") else 0.9) + 0.05, 3)
                    icode = (code + f"{dash:02d}" + ("m" if gender == "m" else "f") + g.code("DLD")).upper()
                    name = f"{code[:3]}- {word.split()[0][:4]} {gender} {idin.replace(chr(34), '').replace('/', '-').replace(' ', '')} {thread.lower()} -{dash:02d} {mat[:2].lower()}"
                    if name in g.used_names:
                        name += f" {g.code('DLD')}"
                    g.used_names.add(name)
                    item = {"name": name, "family": fam, "erp_id": next(g.erp_ids), "code_cat": icode,
                            "codes": [g.erp_code(), icode], "updated": g.date(2020, 2024), "channel": "010",
                            "attrs": {"Material": mat, "Thread Type": thread, "Conn. 1": f"{thread} {gender.upper()}",
                                      "Thread (in)": idin, "Head DN (mm)": str(round(idmm)),
                                      "L (mm)": str(lmm), "CH (mm)": str(ch_mm), "Weight (kg)": fmt_erp(w, 3)}}
                    fam["items"].append(item)
            families.append(fam)
            chap["families"].append(fam)

    # a few items share a name with another item (other channel): the questions skip them
    all_items = [it for f in families for it in f["items"]]
    for it in r.sample(all_items, max(1, len(all_items) // 60)):
        twin = dict(it, erp_id=next(g.erp_ids), codes=[g.erp_code(), it["codes"][1] + "B"],
                    channel="030", twin=True)
        it["family"]["items"].append(twin)

    # 2. the catalogue as printed: values, and the disagreements injected ---------------------------
    for fam in families:
        if not fam["in_catalogue"]:
            continue
        if fam["kind"] == "hose":
            fam["cat_rows"] = []
            for dash, idmm, idin in fam["sizes"]:
                row = next(it["row"] for it in fam["items"] if it["row"]["dash"] == dash)
                kg_cat, br_cat, kg_d = row["kgm"], row["br"], 3
                what = r.random()
                truth = {"family": fam["title"], "dash": dash}
                if what < 0.14:                       # the catalogue prints another weight
                    kg_cat = round(row["kgm"] * r.choice([1, -1]) * r.uniform(0.02, 0.16) + row["kgm"], 3)
                    # the same precision rule as the gold set: compare at the less precise of the two
                    e_lb = fmt_erp(row["kgm"] * 0.67197, 2)
                    d = len(e_lb.split(".")[1]) if "." in e_lb else 0
                    lb_same = round(float(e_lb), d) == round(round(kg_cat * 0.67197, 2), d)
                    injected.append({**truth, "attributes": ["Weight (kg/m)"] + ([] if lb_same else ["Weight (lb/ft)"]),
                                     "kind": "value"})
                elif what < 0.15:                     # ... another bend radius
                    br_cat = row["br"] + r.choice([-1, 1]) * r.randint(10, 40)
                    injected.append({**truth, "attributes": ["BR (mm)", "BR (in)"], "kind": "value"})
                elif what < 0.19:                     # ... the same weight at a lower precision
                    kg_d = 2
                    injected.append({**truth, "attributes": ["Weight (kg/m)"], "kind": "rounding"})
                fam["cat_rows"].append({"dash": dash, "idmm": idmm, "idin": idin, "od": row["od"],
                                        "wp": row["wp"], "br": br_cat, "kgm": kg_cat, "kg_d": kg_d})
        else:
            fam["cat_codes"] = [it["code_cat"] for it in fam["items"] if not it.get("twin")]

    # 3. ERP records as values the API returns -----------------------------------------------------
    def erp_attrs(it: dict) -> dict:
        if it["family"]["kind"] == "fitting":
            return dict(it["attrs"])
        row = it["row"]
        lbft = row["kgm"] * 0.67197
        return {"ID (mm)": fmt_erp(row["idmm"], 0 if row["idmm"] == round(row["idmm"]) else 1),
                "ID (in)": row["idin"], "ID (Dash)": str(row["dash"]),
                "OD (mm)": fmt_erp(row["od"], 1), "OD (in)": fmt_erp(row["od"] / 25.4, 2),
                "WP (bar)": str(row["wp"]), "BP (bar)": str(row["wp"] * 4), "BP (Mpa)": fmt_erp(row["wp"] * 0.4, 1),
                "BR (mm)": str(row["br"]), "BR (in)": fmt_erp(row["br"] / 25.4, 2),
                "Weight (kg/m)": fmt_erp(row["kgm"], 3), "Weight (lb/ft)": fmt_erp(lbft, 2)}

    def cat_values(fam: dict, row: dict) -> dict:
        lb = row["kgm"] * 0.67197
        return {"ID (Dash)": str(row["dash"]), "ID (mm)": fmt_cat(row["idmm"], 1), "ID (in)": row["idin"],
                "OD (mm)": fmt_cat(row["od"], 1), "OD (in)": fmt_cat(row["od"] / 25.4, 2),
                "WP (Mpa)": fmt_cat(row["wp"] / 10, 1), "WP (psi)": str(round(row["wp"] * 14.5038 / 5) * 5),
                "BP (Mpa)": fmt_cat(row["wp"] * 0.4, 1), "BP (psi)": str(round(row["wp"] * 4 * 14.5038 / 5) * 5),
                "BR (mm)": str(row["br"]), "BR (in)": fmt_cat(row["br"] / 25.4, 2),
                "Weight (kg/m)": fmt_cat(row["kgm"], row["kg_d"]), "Weight (lb/ft)": fmt_cat(lb, 2)}

    # 4. reconciliation (what the Mosaix import does) ---------------------------------------------
    def reconcile(it: dict) -> tuple[list[str], dict]:
        fam = it["family"]
        if not fam["in_catalogue"]:
            return [], {}
        if fam["kind"] == "fitting":
            return ([fam["page"]], {}) if it["code_cat"] in fam["cat_codes"] else ([], {})
        row = next((x for x in fam["cat_rows"] if x["dash"] == it["row"]["dash"]), None)
        if row is None:
            return [], {}
        cat = cat_values(fam, row)
        erp = erp_attrs(it)
        vbs = {}
        for a in ("OD (mm)", "BR (mm)", "BR (in)", "Weight (kg/m)", "Weight (lb/ft)"):
            ev, cv = erp[a], cat[a]
            if float(ev) != float(cv.replace(",", ".")):
                vbs[a] = {ERP: ev, CATALOGUE: cv}
        return [fam["page"]], vbs

    # 5. write the notes -------------------------------------------------------------------------
    by_kind: dict[str, list[str]] = {}

    def add(rel: str, text: str, kind: str | None = None, title: str | None = None):
        assert rel not in files, rel
        files[rel] = text
        if kind:
            by_kind.setdefault(kind, []).append(title)

    norm_links: dict[str, list[str]] = {nm: [] for nm in NORMS}
    for fam in families:
        for s in fam["standards"]:
            norm_links.setdefault(s, []).append(fam["title"])

    for fam in families:
        items = fam["items"]
        for it in items:
            pages, vbs = ([], {}) if it.get("twin") else reconcile(it)
            attrs = erp_attrs(it)
            erp_w = attrs.get("Weight (kg/m)") or attrs.get("Weight (kg)")
            fields = {"channel": it["channel"], "code": it["codes"][1].lower(), "name": it["name"]}
            if fam["kind"] == "hose":
                fields["phantom_code"] = it["codes"][1].lower()[:10]
            fields.update({"unitofmeasure": "MTR" if fam["kind"] == "hose" else "PCE", "weight": erp_w,
                           "weight_unitofmeasure": "KGM"})
            body = f"# {it['name']}\n\n{kv_table('campo', fields)}\n\n{links_section('Collegati', [fam['title']])}\n\n"
            body += f"## Attributi ({ERP})\n\n{kv_table('attributo', attrs)}\n"
            if pages:
                body += "\n" + links_section("Unione API / catalogo", pages) + "\n"
            fm = [("title", q(it["name"])), ("id", q(g.ulid())), ("updated", q(it["updated"])),
                  ("source_ref", q(f"erplink:item:{it['erp_id']}")), ("tags", flow(["erplink", "item"])),
                  ("summary", q(f"{fam['title']}, scheda importata da {ERP} nel vault di conoscenza con i dati "
                                f"del record. Ogni modifica in {ERP} aggiorna questa nota alla sincronizzazione successiva.")),
                  ("keywords", flow([it["name"], it["codes"][1].lower(), "articolo",
                                     "mtr" if fam["kind"] == "hose" else "pce", "kgm", it["channel"]])),
                  ("entities", f"\n  - {{name: {q(it['name'])}, type: \"product\"}}"),
                  ("links", flow(sorted([fam["title"], "dossier_erplink_item"] + pages))),
                  ("origin", q("observed")), ("status", q("to-confirm" if vbs else "sourced"))]
            if pages:
                fm.append(("cataloghi", flow([CATALOGUE, "synthetic range v1"])))
            fm.append(("codes", flow(it["codes"])))
            if vbs:
                fm.append(("values_by_source", "{" + ", ".join(
                    f"{q(a)}: {{{q(ERP)}: {v[ERP]}, {q(CATALOGUE)}: {q(v[CATALOGUE])}}}" for a, v in vbs.items()) + "}"))
            stem = it["name"] + (f" {it['codes'][1].lower()}" if it.get("twin") else "")
            add(f"notes/item/{stem}.md", note(fm, body), "item", stem)

        item_titles = sorted({it["name"] for it in items})
        pages = [fam["page"]] if fam["in_catalogue"] else []
        related = sorted([fam["chapter"]] + fam["standards"]) + item_titles
        fields = {"code": fam["code"], "name": fam["title"], "shortcode": fam["shortcode"], "techname": fam["techname"]}
        body = f"# {fam['title']}\n\n{kv_table('campo', fields)}\n\n{links_section('Collegati', related)}\n"
        if pages:
            body += "\n" + links_section("Unione API / catalogo", pages) + "\n"
        what = (f"is for {fam['application']}" if fam["kind"] == "hose"
                else f"is a {fam['material'].lower()} {fam['thread']} fitting")
        fm = [("title", q(fam["title"])), ("id", q(g.ulid())), ("updated", q(fam["updated"])),
              ("source_ref", q(f"erplink:family:{fam['erp_id']}")), ("tags", flow(["erplink", "family"])),
              ("summary", q(f"{fam['title'].capitalize()} {what} and meets {', '.join(fam['standards'])}.")),
              ("keywords", flow([fam["title"], fam["chapter"].lower(), fam["code"]] + fam["standards"])),
              ("entities", f"\n  - {{name: {q(fam['title'])}, type: \"product\"}}" + "".join(
                  f"\n  - {{name: {q(s)}, type: \"standard\"}}" for s in fam["standards"])),
              ("links", flow(sorted(set(related + pages + ["dossier_erplink_family"])))),
              ("origin", q("observed")), ("status", q("sourced"))]
        add(f"notes/family/{fam['title']}.md", note(fm, body), "family", fam["title"])

    top = {"hose": "Industrial Hose", "fitting": "Couplings and Fittings"}
    for i, chap in enumerate(chapters):
        fam_t = [f["title"] for f in chap["families"]]
        fields = {"depth_name": "focus", "name": chap["title"]}
        body = f"# {chap['title']}\n\n{kv_table('campo', fields)}\n\n{links_section('Collegati', [top[chap['kind']]] + fam_t)}\n"
        fm = [("title", q(chap["title"])), ("type", q("moc")), ("id", q(g.ulid())), ("updated", q(g.date(2019, 2022))),
              ("source_ref", q(f"erplink:chapter:{700 + i}")), ("tags", flow(["erplink", "chapter"])),
              ("summary", q(f"Capitolo {chap['title']} del catalogo: {len(fam_t)} famiglie. Scheda importata da "
                            f"{ERP} nel vault di conoscenza con i dati del record.")),
              ("keywords", flow([chap["title"].lower(), "capitolo del catalogo"])),
              ("entities", f"\n  - {{name: {q(chap['title'])}, type: \"product\"}}"),
              ("links", flow(sorted(["dossier_erplink_chapter", top[chap["kind"]]] + fam_t))),
              ("origin", q("observed")), ("status", q("sourced"))]
        add(f"notes/chapter/{chap['title']}.md", note(fm, body), "chapter", chap["title"])
    for i, (k, t) in enumerate(top.items()):
        subs = [c["title"] for c in chapters if c["kind"] == k]
        body = f"# {t}\n\n{kv_table('campo', {'depth_name': 'division', 'name': t})}\n\n{links_section('Collegati', subs)}\n"
        fm = [("title", q(t)), ("type", q("moc")), ("id", q(g.ulid())), ("updated", q("2021-06-01")),
              ("source_ref", q(f"erplink:chapter:{690 + i}")), ("tags", flow(["erplink", "chapter"])),
              ("summary", q(f"Divisione {t}: {len(subs)} capitoli del catalogo.")),
              ("keywords", flow([t.lower(), "divisione"])), ("entities", f"\n  - {{name: {q(t)}, type: \"product\"}}"),
              ("links", flow(sorted(["dossier_erplink_chapter"] + subs))), ("origin", q("observed")),
              ("status", q("sourced"))]
        add(f"notes/chapter/{t}.md", note(fm, body), "chapter", t)

    for i, nm in enumerate(NORMS):
        fams = sorted(norm_links.get(nm, []))
        body = f"# {nm}\n\nPublic standard referenced by the families listed below.\n\n" \
               f"{kv_table('campo', {'name': nm})}\n\n{links_section('Collegati', fams)}\n"
        fm = [("title", q(nm)), ("id", q(g.ulid())), ("updated", q(g.date(2019, 2022))),
              ("source_ref", q(f"erplink:norm:{300 + i}")), ("tags", flow(["erplink", "norm"])),
              ("summary", q(f"{nm}: public standard cited by {len(fams)} families of the range.")),
              ("keywords", flow([nm.lower(), "standard", "norm"])), ("entities", f"\n  - {{name: {q(nm)}, type: \"standard\"}}"),
              ("links", flow(sorted(["dossier_erplink_norm"] + fams))), ("origin", q("observed")), ("status", q("sourced"))]
        add(f"notes/norm/{nm}.md", note(fm, body), "norm", nm)

    for i, ap in enumerate(APPLICATIONS):
        chs = sorted(r.sample([c["title"] for c in chapters], 4))
        body = f"# {ap}\n\n{kv_table('campo', {'name': ap})}\n\n{links_section('Collegati', chs)}\n"
        fm = [("title", q(ap)), ("id", q(g.ulid())), ("updated", q("2021-03-01")),
              ("source_ref", q(f"erplink:application:{50 + i}")), ("tags", flow(["erplink", "application"])),
              ("summary", q(f"Applicazione {ap}: capitoli del catalogo che la servono.")),
              ("keywords", flow([ap.lower(), "applicazione"])), ("entities", f"\n  - {{name: {q(ap)}, type: \"concept\"}}"),
              ("links", flow(sorted(["dossier_erplink_application"] + chs))), ("origin", q("observed")),
              ("status", q("sourced"))]
        add(f"notes/application/{ap}.md", note(fm, body), "application", ap)
    body = "# synthetic range v1\n\n" + kv_table("campo", {"name": "synthetic range v1", "year": "2022"}) + "\n"
    fm = [("title", q("synthetic range v1")), ("id", q(g.ulid())), ("updated", q("2022-09-01")),
          ("source_ref", q("erplink:catalog:1")), ("tags", flow(["erplink", "catalog"])),
          ("summary", q("Catalogo synthetic range v1: edizione del catalogo a cui appartengono gli articoli.")),
          ("keywords", flow(["synthetic range v1", "catalogo"])), ("entities", "\n  - {name: \"synthetic range v1\", type: \"document\"}"),
          ("links", flow(["Home"])), ("origin", q("observed")), ("status", q("sourced"))]
    add("notes/catalog/synthetic range v1.md", note(fm, body), "catalog", "synthetic range v1")

    # catalogue sections, in page order: company pages first, then chapter by chapter
    page_order: list[str] = []
    pg = 2

    def cat_note(title: str, section: str, body: str, links: list[str], summary: str, entities: list[tuple[str, str]],
                 keywords: list[str]):
        nonlocal pg
        pg += r.choice((1, 1, 2))
        full = f"{body.rstrip()}\n\n{pg}\n\n\n\n<!-- page {pg + 1} -->\nED.1\n\n// {section}\n\n" \
               f"Synthetic catalogue for the Mosaix benchmark: every value is invented\n"
        if links:
            full += "\n" + links_section("Unione API / catalogo", links) + "\n"
        fm = [("title", q(title)), ("tags", flow(["industrial hose" if section.endswith("HOSE") else "fittings",
                                                   "source/catalogue-industrial-09-2022",
                                                   "section/" + section.lower().replace(" ", "-")])),
              ("summary", q(summary)), ("keywords", flow(keywords)),
              ("entities", "".join(f"\n  - {{name: {q(e)}, type: {q(t)}}}" for e, t in entities)),
              ("updated", q("2026-09-29")), ("source_ref", q(CATALOGUE_FILE)),
              ("links", flow(sorted(links + ["dossier_catalogo_pdf_industrie_2022"]))),
              ("sources", flow([CATALOGUE_FILE])), ("section", q(section)), ("id", q(g.ulid())),
              ("origin", q("distilled")), ("status", q("sourced"))]
        add(f"catalogo_pdf/{title}.md", note(fm, full))
        page_order.append(title)

    for title, text in COMPANY_PAGES[:3]:
        cat_note(title, "COMPANY", f"# // {title.upper()}\n\n{text}\n\nContact: sales@example.com, www.example.com",
                 [], text, [(title, "document")], [title.lower()])
    for chap in chapters:
        fams = [f for f in chap["families"] if f["in_catalogue"]]
        idx = table(["Product", "Page"], [[f["page"], str(pg + 2 + 2 * i)] for i, f in enumerate(fams)])
        cat_note(f"{chap['title']} Product Index", chap["section"], f"# // {chap['section']}\n\n{idx}",
                 [], f"Index of the {chap['title'].lower()} in the 2022 catalogue.", [(chap["title"], "concept")],
                 [chap["title"].lower(), "product index"])
        for fam in fams:
            name_up = fam["page"].upper()
            stds = " - ".join(fam["standards"])
            if fam["kind"] == "hose":
                hdr = ["ID (Dash)", "ID (mm)", "ID (in)", "OD (mm)", "OD (in)", "WP (Mpa)", "WP (psi)", "BP (Mpa)",
                       "BP (psi)", "BR (mm)", "BR (in)", "Weight (kg/m)", "Weight (lb/ft)"]
                rows = [[cat_values(fam, row)[h] for h in hdr] for row in fam["cat_rows"]]
                body = (f"# // {name_up}\n\n# {stds}\n\nTube: synthetic rubber resistant to the conveyed fluid.\n\n"
                        f"Reinforcement: {fam['reinforcement']}.\n\nCover: abrasion, ozone and weather resistant "
                        f"synthetic rubber.\n\nApplication: {fam['application']}.\n\nTemperature: {fam['temp']}\n\n"
                        f"Length: {r.choice((20, 40, 61))} m max\n\n{table(hdr, rows)}")
                summary = (f"{fam['page']} is a hose with {fam['reinforcement']} for {fam['application']}; "
                           f"the note details its materials, temperature range, standards and sizes.")
            else:
                hdr = ["Code", "Thread (in)", "Head DN (mm)", "L (mm)", "CH (mm)", "Weight (kg)"]
                rows = [[it["code_cat"], it["attrs"]["Thread (in)"], it["attrs"]["Head DN (mm)"], it["attrs"]["L (mm)"],
                         it["attrs"]["CH (mm)"], it["attrs"]["Weight (kg)"].replace(".", ",")]
                        for it in fam["items"] if not it.get("twin")]
                body = (f"# // {name_up}\n\n# {stds}\n\nMaterial: {fam['material'].lower()}.\n\n"
                        f"Connection: {fam['thread']}.\n\n{table(hdr, rows)}")
                summary = (f"{fam['page']} is a {fam['material'].lower()} {fam['thread']} fitting; the note lists "
                           f"codes, threads and dimensions.")
            cat_note(fam["page"], fam["section"], body, [fam["title"]], summary,
                     [(name_up, "product")] + [(s, "standard") for s in fam["standards"]],
                     [fam["page"].lower(), fam["chapter"].lower()] + [s for s in fam["standards"]])
    for title, text in COMPANY_PAGES[3:]:
        cat_note(title, "COMPANY", f"# // {title.upper()}\n\n{text}", [], text, [(title, "document")], [title.lower()])

    # 6. dossiers, home, meta ---------------------------------------------------------------------
    def dossier(rel: str, title: str, summary: str, members: list[str]):
        fm = [("title", q(title)), ("id", q(g.ulid())), ("type", q("document")), ("tags", flow(["dossier"])),
              ("summary", q(summary)), ("keywords", flow([title.lower(), "dossier"])),
              ("entities", f"\n  - {{name: {q(title)}, type: \"document\"}}"),
              ("fragments", flow(members)), ("links", flow(members)), ("origin", q("distilled")),
              ("status", q("sourced")), ("updated", q("2026-09-30"))]
        add(rel, note(fm, f"# {title}\n"))

    dossier("_dossier/dossier_catalogo_pdf_industrie_2022.md", "Catalogo PDF industrie 09-2022",
            "Note tratte dal catalogo PDF del settembre 2022, una per sezione, collegate alle famiglie e agli "
            "articoli dell'ERP che descrivono.", page_order)
    for kind in ("item", "family", "chapter", "norm", "application"):
        dossier(f"_dossier/dossier_erplink_{kind}.md", f"dossier_erplink_{kind}",
                f"Tutti i record {kind} importati da {ERP}.", sorted(by_kind.get(kind, [])))
    home_links = ["Conventions", "Open questions"] + [f"dossier_erplink_{k}" for k in
                                                      ("application", "chapter", "family", "item", "norm")] + \
                 ["dossier_catalogo_pdf_industrie_2022", "synthetic range v1"]
    fm = [("title", q("Home")), ("type", q("moc")), ("id", q(g.ulid())), ("updated", q("2026-09-30")),
          ("tags", flow(["moc"])), ("summary", q("Mappa del vault sintetico: porta ai dossier di ogni tipo di record "
                                                 "importato via API, alla nota meta e al registro delle domande aperte.")),
          ("keywords", flow(["mappa", "indice", "dossier", "punto di ingresso", "home"])),
          ("entities", f"\n  - {{name: {q(ERP)}, type: \"document\"}}"), ("links", flow(home_links)),
          ("status", q("sourced"))]
    add("Home.md", note(fm, "# Home\n" + "\n".join(f"- [[{x}]]" for x in home_links[2:]) + "\n"))
    to_confirm = sorted(rel[len("notes/item/"):-3] for rel, t in files.items()
                        if rel.startswith("notes/item/") and 'status: "to-confirm"' in t)
    conv = ("Convenzioni del vault: una nota per record ERP e una per sezione del catalogo; i valori in "
            "disaccordo restano in values_by_source con lo stato to-confirm.")
    fm = [("title", q("Conventions")), ("mosaix", q("2.1")), ("type", q("meta")), ("id", q(g.ulid())), ("updated", q("2026-09-30")),
          ("tags", flow(["meta"])), ("summary", q(conv)),
          ("keywords", flow(["convenzioni", "tassonomia", "chiavi di dominio", "affidabilità", "erplink", "api"])),
          ("entity_types", flow(["standard", "concept"])),
          ("domain_keys", "{source_ref: 'sorgente, tipo e ID esterno del record', cataloghi: 'cataloghi in cui "
                          "l''articolo compare', codes: 'codici ERP; il secondo è quello stampato nel catalogo', "
                          "values_by_source: 'valori diversi fra le fonti, per attributo: nessuno sovrascritto', "
                          "sources: file di origine, section: sezione del catalogo}"),
          ("links", flow(["Home", "Open questions"])), ("status", q("sourced"))]
    add("_meta/Conventions.md", note(fm, f"# Conventions\n\n{conv}\n"))
    oq = ("Registro delle domande aperte del vault sintetico: articoli con valori in disaccordo fra l'ERP e il "
          "catalogo, in attesa di una decisione.")
    fm = [("title", q("Open questions")), ("type", q("ledger")), ("id", q(g.ulid())), ("updated", q("2026-09-30")),
          ("tags", flow(["ledger"])), ("summary", q(oq)),
          ("keywords", flow(["domande aperte", "conflitti", "da confermare", "decisioni", "registro", "erplink"])),
          ("links", flow(["Home"] + to_confirm)), ("status", q("sourced"))]
    add("_meta/Open questions.md", note(fm, "# Open questions\n\n" + "\n".join(f"- [[{t}]]: valori in disaccordo fra "
                                                                                 f"le fonti" for t in to_confirm) + "\n"))

    files["_truth/injected.jsonl"] = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in injected)
    files["_truth/README.txt"] = ("What the generator injected into the catalogue, written apart from the "
                                 "reconciliation. `kind: value` = a real disagreement (gold conflicts); "
                                 "`kind: rounding` = same value at a lower precision (not a contradiction).\n")
    return files


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--scale", type=float, default=1.0, help="1.0 = the published corpus; smaller for tests")
    a = ap.parse_args()
    if a.out.exists() and any(a.out.iterdir()):
        raise SystemExit(f"{a.out} is not empty")
    files = build(a.seed, a.scale)
    for rel, text in files.items():
        p = a.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    digest = hashlib.sha256("".join(k + "\0" + files[k] for k in sorted(files)).encode()).hexdigest()
    kinds: dict[str, int] = {}
    for k in files:
        top = k.split("/")[0] if not k.startswith("notes/") else "/".join(k.split("/")[:2])
        kinds[top] = kinds.get(top, 0) + 1
    print(json.dumps({"files": len(files), "by_folder": dict(sorted(kinds.items())), "sha256": digest}, indent=1))


if __name__ == "__main__":
    main()
