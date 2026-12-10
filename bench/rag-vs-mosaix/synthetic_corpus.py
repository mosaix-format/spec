"""Synthetic benchmark corpus: the public one. Same shape as the private corpus, invented names,
gold answers known by construction.

The private corpus (PROTOCOL.md, Data) is an industrial hose range known from two sources: ERP API
records and a 2022 catalogue converted to Markdown, reconciled by the Mosaix import. It stays
private. This script invents a range with the same structure and writes it through the same code
that builds the private corpus (build_corpus.build), so the layout, the vault, the gold extraction
and the precision rule are the ones the benchmark already uses:

  raw/erp_api/<kind>/<n>.json   ERP API records: item, family, norm, chapter, application
  raw/catalogue-2022.md         the catalogue: printed by family and size, never by item name
  vault/                        the same knowledge as a Mosaix vault (values_by_source, to-confirm)
  gold/conflicts.jsonl          values the two sources disagree on (planted, then re-extracted)
  gold/agreements.jsonl         values both sources print the same way (controls)
  corpus.json                   counts, hashes, leak report, and a `synthetic` block (seed, sizes)

What is invented and what is real:
- invented: brand roots, family names, item names, ERP codes, page numbers, company pages;
- real and public: hose standards (EN 853, EN 856, EN 857, SAE J517, EN ISO 6134, ...) and the
  physical values they imply (sizes, pressures, bend radii, temperatures), with a per-brand spread.
No text comes from the private corpus: every string is built here from the lists below.

The disagreements are planted on a known set of catalogue rows and families:
- re-rated families: the ERP has the current pressure rating (working, psi, burst) or maximum
  temperature, the 2022 catalogue the old one, for every row of the family;
- single rows: one to three printed values differ (outer diameter, bend radius, weight, pressure);
- a value in disagreement is a plausible one that does not occur among the numbers a retriever
  would put next to it (same hose type, same size, technical pages): the exposure check of
  score.py is a substring match, and a coincidence would count as exposure;
- precision rows: the ERP holds one more decimal than the catalogue prints (0.818 vs 0.82). By the
  reconciliation's precision rule these are NOT contradictions: they are in values_by_source but in
  neither gold file.
The build re-extracts the gold from the vault; this script fails if it differs from what it planted.

Default size (seed 20261210): 80 families (60 in the catalogue), 858 ERP records (735 items),
74 catalogue pages (the build drops the 2 company pages, 72 stay), 180 contradictions on 114 item notes
(109 item names), 2,602 controls. About a quarter of the private corpus: enough for the frozen
60 + 40 questions, and the per-question cost does not depend on the corpus size.

Usage:
  python synthetic_corpus.py --out corpus-synth                      # default size, seed 20261210
  python synthetic_corpus.py --out small --families 14 --conflict-rows 14 --rerated-pressure 1
  python synthetic_corpus.py --out corpus-synth --leak-terms-from <private config.json>
      (optional, owner only: also checks the output against the private names list)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from anonymize import PassThrough  # noqa: E402
from build_corpus import COMPANY_PAGE, build, differs, leaked  # noqa: E402

GENERATOR_VERSION = "1"
SEED = 20261210
ERP_KEY = "ERP API"
CAT_KEY = "catalogue 2022"
UPDATED = "2026-09-30"

# --------------------------------------------------------------------------------------------
# Vocabulary. Brand roots are invented words; everything else is generic or a public standard.
ROOTS = [
    ("Arvelo", "AV"), ("Corvane", "CV"), ("Delmora", "DM"), ("Estrion", "ES"), ("Fendril", "FN"),
    ("Galvory", "GV"), ("Hesperan", "HP"), ("Kantrel", "KT"), ("Lumivar", "LV"), ("Morvex", "MX"),
    ("Nalvic", "NV"), ("Pellion", "PL"), ("Quarnis", "QN"), ("Rovanta", "RV"), ("Telvar", "TV"),
    ("Ulmeric", "UM"), ("Vandrel", "VD"), ("Zentaro", "ZT"), ("Brennic", "BR"), ("Osmira", "OM"),
    ("Sabrevo", "SB"), ("Ilvaro", "IL"), ("Jorvane", "JV"), ("Wendaro", "WD"),
]

CHAPTERS = [
    ("Braided hydraulic hoses", "Steel wire braided hoses for medium and high pressure hydraulic lines."),
    ("Spiral hydraulic hoses", "Multi-spiral hoses for very high pressure and severe impulse service."),
    ("Thermoplastic and low pressure hoses", "Thermoplastic hoses and low pressure suction and return hoses."),
    ("Air and water hoses", "General purpose hoses for compressed air and water delivery."),
    ("Food hoses", "Hoses for the transfer of food liquids and beverages."),
    ("Chemical hoses", "Hoses for the suction and delivery of chemicals and solvents."),
    ("Steam hoses", "Hoses for saturated steam and hot water in cleaning and process plants."),
    ("Oil and fuel hoses", "Hoses for the suction and delivery of oil products and fuel dispensing."),
]

# stem (no dots or slashes: it is a file name) -> title
NORMS = {
    "EN 853 1SN": "EN 853 1SN", "EN 853 2SN": "EN 853 2SN", "EN 857 2SC": "EN 857 2SC",
    "EN 856 4SP": "EN 856 4SP", "EN 856 4SH": "EN 856 4SH", "SAE J517 100R1AT": "SAE J517 100R1AT",
    "SAE J517 100R2AT": "SAE J517 100R2AT", "SAE J517 100R12": "SAE J517 100R12",
    "SAE J517 100R13": "SAE J517 100R13", "SAE J517 100R7": "SAE J517 100R7",
    "SAE J517 100R4": "SAE J517 100R4", "ISO 18752": "ISO 18752", "EN ISO 2398": "EN ISO 2398",
    "EN 12115": "EN 12115", "EN ISO 6134": "EN ISO 6134", "EN 1765": "EN 1765", "EN 1360": "EN 1360",
    "FDA 21 CFR 177-2600": "FDA 21 CFR 177.2600", "EC 1935-2004": "EC 1935/2004",
}
NORM_TEXT = {
    "EN 853 1SN": "European standard for one steel wire braid reinforced rubber hydraulic hoses.",
    "EN 853 2SN": "European standard for two steel wire braid reinforced rubber hydraulic hoses.",
    "EN 857 2SC": "European standard for compact two wire braid hydraulic hoses with reduced bend radius.",
    "EN 856 4SP": "European standard for four spiral steel wire hydraulic hoses, medium sizes.",
    "EN 856 4SH": "European standard for four spiral steel wire hydraulic hoses, large sizes and high pressure.",
    "SAE J517 100R1AT": "SAE hydraulic hose type with one wire braid and a thin cover.",
    "SAE J517 100R2AT": "SAE hydraulic hose type with two wire braids and a thin cover.",
    "SAE J517 100R12": "SAE hydraulic hose type with four spirals at constant working pressure.",
    "SAE J517 100R13": "SAE hydraulic hose type with multiple spirals for 345 bar service.",
    "SAE J517 100R7": "SAE thermoplastic hydraulic hose type with synthetic fibre reinforcement.",
    "SAE J517 100R4": "SAE hose type for hydraulic suction and return lines with a helical wire.",
    "ISO 18752": "International standard classifying hydraulic hoses by pressure class and impulse grade.",
    "EN ISO 2398": "International standard for rubber hoses for compressed air up to 25 bar.",
    "EN 12115": "European standard for rubber and thermoplastic hoses for liquid or gaseous chemicals.",
    "EN ISO 6134": "International standard for rubber hoses for saturated steam.",
    "EN 1765": "European standard for rubber hose assemblies for oil suction and discharge.",
    "EN 1360": "European standard for rubber hoses for measured fuel dispensing.",
    "FDA 21 CFR 177-2600": "United States regulation on rubber articles intended for repeated food contact.",
    "EC 1935-2004": "European regulation on materials and articles intended to come into contact with food.",
}

APPLICATIONS = [
    "Mobile hydraulics", "Construction machinery", "Agricultural machinery", "Mining equipment",
    "Machine tools", "Hydraulic return lines", "Hydraulic presses", "Forestry equipment",
    "Compressed air lines", "Water delivery", "Food and beverage transfer", "Dairy processing",
    "Chemical transfer", "Steam cleaning", "Tank truck loading", "Fuel dispensing",
]

DASH = {  # dash size -> (inch, inner diameter mm, DN)
    "-03": ("3/16", 4.8, 5), "-04": ("1/4", 6.4, 6), "-05": ("5/16", 7.9, 8), "-06": ("3/8", 9.5, 10),
    "-08": ("1/2", 12.7, 12), "-10": ("5/8", 15.9, 16), "-12": ("3/4", 19.0, 19), "-16": ("1", 25.4, 25),
    "-20": ("1 1/4", 31.8, 31), "-24": ("1 1/2", 38.1, 38), "-32": ("2", 50.8, 51),
}
IND = {  # inch label -> inner diameter mm
    "1/2": 13, "5/8": 16, "3/4": 19, "1": 25, "1 1/4": 32, "1 1/2": 38, "2": 51, "2 1/2": 63, "3": 76, "4": 102,
}
R_BRAID = {"-03": 90, "-04": 100, "-05": 115, "-06": 130, "-08": 180, "-10": 200, "-12": 240, "-16": 300,
           "-20": 420, "-24": 500, "-32": 630}

ID, OD, WP, PSI, BP, BEND, WEIGHT, VAC, TMIN, TMAX = (
    "Inner diameter (mm)", "Outer diameter (mm)", "Working pressure (bar)", "Working pressure (psi)",
    "Burst pressure (bar)", "Min bend radius (mm)", "Weight (kg/m)", "Vacuum (bar)",
    "Min temperature (°C)", "Max temperature (°C)")
HEADER = {ID: "I.D. (mm)", OD: "O.D. (mm)", WP: "W.P. (bar)", PSI: "W.P. (psi)", BP: "B.P. (bar)",
          BEND: "Bend radius (mm)", WEIGHT: "Weight (kg/m)", VAC: "Vacuum (bar)"}

BRAID = ("oil resistant synthetic rubber", "abrasion and weather resistant synthetic rubber")
TYPES = {
    "1SN": dict(label="1SN", hyd=True, chapter=0, norms=["EN 853 1SN", "SAE J517 100R1AT"],
                wp={"-03": 250, "-04": 225, "-05": 215, "-06": 180, "-08": 160, "-10": 130, "-12": 105,
                    "-16": 88, "-20": 63, "-24": 50, "-32": 40}, bend=R_BRAID, wall=(3.4, 0.05), k=0.00140,
                temps=(-40, 100), reinf="one high tensile steel wire braid", tube=BRAID,
                what="One wire braid hydraulic hose for medium pressure lines and return lines.",
                apps=["Mobile hydraulics", "Agricultural machinery", "Hydraulic return lines"]),
    "2SN": dict(label="2SN", hyd=True, chapter=0, norms=["EN 853 2SN", "SAE J517 100R2AT"],
                wp={"-03": 415, "-04": 400, "-05": 350, "-06": 330, "-08": 275, "-10": 250, "-12": 215,
                    "-16": 165, "-20": 125, "-24": 90, "-32": 80}, bend=R_BRAID, wall=(4.2, 0.08), k=0.00163,
                temps=(-40, 100), reinf="two high tensile steel wire braids", tube=BRAID,
                what="Two wire braid hydraulic hose for high pressure lines.",
                apps=["Mobile hydraulics", "Construction machinery", "Machine tools"]),
    "2SC": dict(label="2SC", hyd=True, chapter=0, norms=["EN 857 2SC"],
                wp={"-04": 400, "-05": 350, "-06": 330, "-08": 275, "-10": 250, "-12": 215, "-16": 165,
                    "-20": 125},
                bend={"-04": 50, "-05": 60, "-06": 65, "-08": 90, "-10": 100, "-12": 120, "-16": 150, "-20": 210},
                wall=(3.8, 0.06), k=0.00150, temps=(-40, 100), reinf="two high tensile steel wire braids",
                tube=BRAID, what="Compact two wire braid hydraulic hose with half the standard bend radius.",
                apps=["Construction machinery", "Forestry equipment", "Mobile hydraulics"]),
    "4SP": dict(label="4SP", hyd=True, chapter=1, norms=["EN 856 4SP", "ISO 18752"],
                wp={"-06": 445, "-08": 415, "-10": 350, "-12": 350, "-16": 280, "-20": 210, "-24": 185,
                    "-32": 165},
                bend={"-06": 150, "-08": 180, "-10": 200, "-12": 240, "-16": 300, "-20": 420, "-24": 500,
                      "-32": 640}, wall=(6.0, 0.10), k=0.00200, temps=(-40, 100),
                reinf="four high tensile steel wire spirals", tube=BRAID,
                what="Four spiral hydraulic hose for very high pressure and heavy impulse service.",
                apps=["Mining equipment", "Hydraulic presses", "Construction machinery"]),
    "4SH": dict(label="4SH", hyd=True, chapter=1, norms=["EN 856 4SH", "ISO 18752"],
                wp={"-12": 420, "-16": 380, "-20": 325, "-24": 290, "-32": 250},
                bend={"-12": 280, "-16": 340, "-20": 460, "-24": 560, "-32": 700}, wall=(7.0, 0.12),
                k=0.00210, temps=(-40, 100), reinf="four high tensile steel wire spirals", tube=BRAID,
                what="Four spiral hydraulic hose for large sizes at very high pressure.",
                apps=["Mining equipment", "Hydraulic presses"]),
    "R12": dict(label="R12", hyd=True, chapter=1, norms=["SAE J517 100R12"],
                wp={"-06": 280, "-08": 280, "-10": 280, "-12": 280, "-16": 280, "-20": 210, "-24": 175,
                    "-32": 175},
                bend={"-06": 125, "-08": 180, "-10": 205, "-12": 240, "-16": 300, "-20": 420, "-24": 500,
                      "-32": 650}, wall=(6.0, 0.09), k=0.00190, temps=(-40, 121),
                reinf="four high tensile steel wire spirals", tube=BRAID,
                what="Four spiral hydraulic hose rated at constant pressure across the medium sizes.",
                apps=["Construction machinery", "Mining equipment", "Forestry equipment"]),
    "R13": dict(label="R13", hyd=True, chapter=1, norms=["SAE J517 100R13", "ISO 18752"],
                wp={"-12": 345, "-16": 345, "-20": 345, "-24": 345, "-32": 345},
                bend={"-12": 240, "-16": 300, "-20": 420, "-24": 500, "-32": 640}, wall=(7.5, 0.11),
                k=0.00215, temps=(-40, 121), reinf="four or six high tensile steel wire spirals", tube=BRAID,
                what="Multi spiral hydraulic hose for 345 bar service in all sizes.",
                apps=["Mining equipment", "Hydraulic presses"]),
    "R7": dict(label="R7", hyd=True, chapter=2, norms=["SAE J517 100R7"],
               wp={"-03": 207, "-04": 190, "-05": 172, "-06": 155, "-08": 138, "-10": 121, "-12": 103,
                   "-16": 86},
               bend={"-03": 50, "-04": 50, "-05": 65, "-06": 75, "-08": 100, "-10": 125, "-12": 150, "-16": 200},
               wall=(2.4, 0.05), k=0.00080, temps=(-40, 93), reinf="one or two synthetic fibre braids",
               tube=("polyester elastomer", "polyurethane"),
               what="Thermoplastic hydraulic hose, light and non conductive.",
               apps=["Machine tools", "Agricultural machinery"]),
    "R4": dict(label="R4", hyd=True, chapter=2, norms=["SAE J517 100R4"], vac=0.8,
               wp={"-12": 21, "-16": 17, "-20": 14, "-24": 10, "-32": 7},
               bend={"-12": 125, "-16": 150, "-20": 200, "-24": 250, "-32": 300}, wall=(6.0, 0.10), k=0.00140,
               temps=(-40, 100), reinf="textile plies with a helical steel wire", tube=BRAID,
               what="Suction and return hose for hydraulic oil at low pressure.",
               apps=["Hydraulic return lines", "Agricultural machinery"]),
    "AW20": dict(label="Air-Water 20", hyd=False, chapter=3, norms=["EN ISO 2398"], wp=20, bp=60, bendx=7.5,
                 sizes=["1/2", "5/8", "3/4", "1", "1 1/4", "1 1/2", "2", "2 1/2", "3"], wall=(3.5, 0.05),
                 k=0.00120, temps=(-30, 70), reinf="high tensile synthetic textile plies",
                 tube=("black synthetic rubber", "abrasion resistant synthetic rubber"),
                 what="General purpose hose for compressed air and water.",
                 apps=["Compressed air lines", "Water delivery", "Construction machinery"]),
    "FD10": dict(label="Food 10", hyd=False, chapter=4, norms=["FDA 21 CFR 177-2600", "EC 1935-2004"],
                 wp=10, bp=30, vac=0.9, bendx=4.5,
                 sizes=["3/4", "1", "1 1/4", "1 1/2", "2", "2 1/2", "3", "4"], wall=(5.0, 0.06), k=0.00130,
                 temps=(-30, 100), reinf="synthetic textile plies with a helical steel wire",
                 tube=("white food grade synthetic rubber", "blue abrasion resistant synthetic rubber"),
                 what="Suction and delivery hose for food liquids, wine, milk and beverages.",
                 apps=["Food and beverage transfer", "Dairy processing", "Tank truck loading"]),
    "CH16": dict(label="Chem 16", hyd=False, chapter=5, norms=["EN 12115"], wp=16, bp=64, vac=0.9, bendx=5.0,
                 sizes=["3/4", "1", "1 1/4", "1 1/2", "2", "2 1/2", "3", "4"], wall=(6.0, 0.07), k=0.00140,
                 temps=(-40, 100), reinf="synthetic textile plies with a helical steel wire",
                 tube=("UHMWPE film", "abrasion and chemical resistant synthetic rubber"),
                 what="Suction and delivery hose for acids, solvents and most chemicals.",
                 apps=["Chemical transfer", "Tank truck loading"]),
    "ST18": dict(label="Steam 18", hyd=False, chapter=6, norms=["EN ISO 6134"], wp=18, bp=180, bendx=8.0,
                 sizes=["1/2", "3/4", "1", "1 1/4", "1 1/2", "2"], wall=(6.5, 0.06), k=0.00150,
                 temps=(-40, 210), reinf="two high tensile steel wire braids",
                 tube=("EPDM rubber", "heat and abrasion resistant EPDM rubber"),
                 what="Hose for saturated steam and superheated water.",
                 apps=["Steam cleaning", "Dairy processing"]),
    "OS10": dict(label="Oil SD 10", hyd=False, chapter=7, norms=["EN 1765"], wp=10, bp=40, vac=0.9, bendx=5.5,
                 sizes=["1", "1 1/4", "1 1/2", "2", "2 1/2", "3", "4"], wall=(6.0, 0.07), k=0.00135,
                 temps=(-30, 80), reinf="synthetic textile plies with a helical steel wire",
                 tube=("nitrile rubber", "oil and weather resistant synthetic rubber"),
                 what="Suction and delivery hose for petroleum products with up to 50 percent aromatics.",
                 apps=["Tank truck loading", "Fuel dispensing"]),
    "FU16": dict(label="Fuel 16", hyd=False, chapter=7, norms=["EN 1360"], wp=16, bp=64, bendx=6.0,
                 sizes=["5/8", "3/4", "1"], wall=(4.5, 0.05), k=0.00125, temps=(-30, 55),
                 reinf="two high tensile synthetic textile braids",
                 tube=("nitrile rubber", "fuel and weather resistant synthetic rubber"),
                 what="Hose for measured fuel dispensing at service stations.",
                 apps=["Fuel dispensing"]),
}
TYPE_WEIGHTS = {"1SN": 5, "2SN": 7, "2SC": 4, "4SP": 4, "4SH": 2, "R12": 3, "R13": 2, "R7": 3, "R4": 2,
                "AW20": 4, "FD10": 3, "CH16": 3, "ST18": 2, "OS10": 2, "FU16": 1}

FEATURES_HYD = [
    "Safety factor {sf}:1 between burst and working pressure.",
    "Impulse tested to 200,000 cycles at 133 percent of the working pressure (ISO 6803).",
    "Impulse tested to 400,000 cycles at 125 percent of the working pressure (ISO 6803).",
    "Crimp fittings of the same series, no skive needed.",
    "Ozone and weather resistant cover for outdoor service.",
    "Suitable for petroleum and synthetic hydraulic fluids, glycol and water emulsions.",
    "Abrasion resistant cover available on request.",
    "Lay line printed every 500 mm with family, size and pressure.",
]
FEATURES_IND = [
    "Safety factor {sf}:1 between burst and working pressure.",
    "Smooth bore for low pressure drop and easy cleaning.",
    "Electrically conductive through the embedded wire.",
    "Ozone and weather resistant cover for outdoor service.",
    "Couplings of the same series, crimped or with safety clamps.",
    "Supplied in coils of 40 m or cut to length.",
    "Lay line printed every 1000 mm with family, size and pressure.",
]


def TECHNICAL_PAGES() -> list[tuple[str, str]]:
    """Generic pages of a hose catalogue: numbers that look like the product tables (distractors)."""
    size = table(["Dash", "Inch", "DN", "mm"], [[d, i, f"{dn:02d}", f"{mm:.1f}"] for d, (i, mm, dn) in DASH.items()])
    press = table(["bar", "psi", "MPa"], [[str(b), str(int(round(b * 14.5038, -1))), f"{b / 10:.1f}"]
                                          for b in (10, 16, 20, 40, 63, 80, 105, 160, 215, 250, 280, 345, 420)])
    derate = table(["Fluid temperature (°C)", "Share of the working pressure"],
                   [["up to 100", "100 percent"], ["110", "90 percent"], ["121", "80 percent"],
                    ["135", "70 percent"]])
    return [
        ("Technical information - sizes", "# Technical information - sizes\n\nHose sizes are given as dash size "
         "(sixteenths of an inch), nominal diameter DN and inner diameter in millimetres.\n\n" + size + "\n"),
        ("Technical information - pressure units", "# Technical information - pressure units\n\nWorking pressure "
         "is the highest pressure in service, burst pressure the minimum the hose withstands in a test.\n\n"
         + press + "\n"),
        ("Technical information - temperature", "# Technical information - temperature\n\nAbove 100 °C the "
         "working pressure of a rubber hydraulic hose is reduced as follows.\n\n" + derate + "\n"),
        ("Technical information - installation", "# Technical information - installation\n\nDo not bend a hose "
         "below its minimum bend radius, do not twist it, and leave a straight length of at least twice the "
         "outer diameter after each fitting. Hose assemblies are tested at twice the working pressure.\n"),
    ]


CODE_LETTERS = "ABCDEFGHJKLMNPQRSTVWXYZ"
CONVENTIONS_TAGS = ["moc", "meta", "ledger", "item", "family", "norm", "chapter", "application",
                    "catalogue", "dossier", "hydraulic", "industrial"]
RELATION_TYPES = ["belongs to", "complies with", "used in", "printed in", "part of"]


# --------------------------------------------------------------------------------------------
@dataclass
class Row:
    family: "Family"
    size: str                  # dash size or inch label
    erp: dict                  # attribute -> value as the ERP holds it
    cat: dict                  # attribute -> value as the catalogue prints it
    printed: bool = True       # the row is in the catalogue
    discontinued: bool = False  # printed in 2022, no ERP item any more
    items: list = field(default_factory=list)


@dataclass
class Family:
    name: str
    code: str
    tkey: str
    t: dict
    in_catalogue: bool
    rows: list = field(default_factory=list)
    temps_erp: tuple = (0, 0)
    temps_cat: tuple = (0, 0)
    page: str = ""             # catalogue page stem
    erp_code: str = ""


@dataclass
class Item:
    name: str
    code: str
    row: Row
    packaging: str


def fmt(attr: str, v: float, hyd: bool) -> str:
    if attr == ID:
        return f"{v:.1f}" if hyd else f"{int(round(v))}"
    if attr in (OD,):
        return f"{v:.1f}"
    if attr in (WEIGHT,):
        return f"{v:.2f}"
    if attr == VAC:
        return f"{v:.1f}"
    return str(int(round(v)))


def ulid(rnd: random.Random) -> str:
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    return "01" + "".join(rnd.choice(alphabet) for _ in range(24))


def q(s) -> str:
    """A YAML scalar for the Mosaix subset: quoted when it could be read as something else."""
    s = str(s)
    assert '"' not in s and "\n" not in s, s
    if not s or re.search(r"[:#{}\[\],'&*!|>%@`]", s) or s[0] in "-?" or s != s.strip():
        return f'"{s}"'
    return s


def flow(items) -> str:
    return "[" + ", ".join(q(x) for x in items) + "]"


def fit_summary(s: str, pad: str) -> str:
    """120-240 characters (§3.1): pad with a generic sentence, cut at a word if long."""
    s = s.strip()
    while len(s) < 120:
        s = f"{s} {pad}".strip()
    if len(s) > 240:
        s = s[:236].rsplit(" ", 1)[0].rstrip(",;") + "."
    assert 120 <= len(s) <= 240 and '"' not in s, s
    return s


def fit_keywords(kws: list[str], extra: list[str]) -> list[str]:
    out = []
    for k in kws + extra:
        k = str(k).strip().lower().replace(",", "")
        if k and k not in out:
            out.append(k)
        if len(out) == 8:
            break
    assert len(out) >= 6, out
    return out


def note(fm: list[tuple[str, str]], body: str) -> str:
    lines = ["---"] + [f"{k}: {v}" if not v.startswith("\n") else f"{k}:{v}" for k, v in fm] + ["---", ""]
    text = "\n".join(lines) + body.rstrip() + "\n"
    rev = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:12]
    return text.replace("rev: REV", f'rev: "{rev}"', 1)


def entities_block(ents: list[tuple[str, str]]) -> str:
    return "".join(f"\n  - {{name: {n}, type: {t}}}" for n, t in ents)


def relations_block(rels: list[tuple[str, str, str]]) -> str:
    if not rels:
        return "[]"
    return "".join(f"\n  - {{from: {a}, type: {t}, to: {b}}}" for a, t, b in rels)


def table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def link(stem: str, title: str | None = None) -> str:
    return f"[[{stem}|{title}]]" if title and title != stem else f"[[{stem}]]"


# --------------------------------------------------------------------------------------------
class Generator:
    def __init__(self, seed: int, families: int, conflict_rows: int, rerated_pressure: int,
                 rerated_temp: int, precision_rows: int, erp_only_share: float):
        self.seed = seed
        self.rnd = random.Random(seed)
        self.n_families = families
        self.n_conflict_rows = conflict_rows
        self.n_rerated_pressure = rerated_pressure
        self.n_rerated_temp = rerated_temp
        self.n_precision_rows = precision_rows
        self.erp_only_share = erp_only_share
        self.families: list[Family] = []
        self.items: list[Item] = []
        self.planted: dict[tuple[str, str], tuple[str, str]] = {}   # (item code, attr) -> (erp, cat)
        self.precision: dict[tuple[str, str], tuple[str, str]] = {}
        self._codes: set[str] = set()
        self._nb: dict[tuple[str, str], str] = {}
        self._planted_text = ""

    # -- the range ---------------------------------------------------------------------------
    def code(self) -> str:
        """An invented ERP code: letters and single digits alternating (K7T2M9Q). No run of two digits,
        so a code never contains a number of the tables (the exposure check is a substring match)."""
        while True:
            c = "".join(self.rnd.choice(CODE_LETTERS if i % 2 == 0 else "123456789") for i in range(7))
            if c not in self._codes:
                self._codes.add(c)
                return c

    def make_families(self) -> None:
        rnd = self.rnd
        keys = list(TYPES)
        pairs = [(r, t) for r in range(len(ROOTS)) for t in keys]
        weights = [TYPE_WEIGHTS[t] for _, t in pairs]
        chosen: list[tuple[int, str]] = []
        # every type at least once, then weighted draws without repeating a (root, type) pair
        for t in keys:
            r = rnd.randrange(len(ROOTS))
            while (r, t) in chosen:
                r = rnd.randrange(len(ROOTS))
            chosen.append((r, t))
        while len(chosen) < self.n_families:
            pick = rnd.choices(pairs, weights)[0]
            if pick not in chosen:
                chosen.append(pick)
        chosen = chosen[:self.n_families]
        n_out = round(self.erp_only_share * len(chosen))
        erp_only = set(rnd.sample(range(len(chosen)), n_out))
        for i, (r, tkey) in enumerate(chosen):
            t = TYPES[tkey]
            root, rc = ROOTS[r]
            fam = Family(name=f"{root} {t['label']}", code=f"{rc}{tkey}", tkey=tkey, t=t,
                         in_catalogue=i not in erp_only, erp_code=self.code())
            all_sizes = list(t["wp"]) if t["hyd"] else list(t["sizes"])
            lo = rnd.randint(0, max(0, len(all_sizes) - 4) // 2)
            hi = len(all_sizes) - rnd.randint(0, max(0, len(all_sizes) - 4 - lo) // 2)
            sizes = all_sizes[lo:hi]
            outside = [s for s in all_sizes if s not in sizes]
            spread = (rnd.uniform(0.97, 1.04), rnd.uniform(0.95, 1.06))
            tmin, tmax = t["temps"]
            if t["hyd"] and tmax == 100 and rnd.random() < 0.2:
                tmax = 121                                     # high temperature tube variant
            fam.temps_erp = fam.temps_cat = (tmin, tmax)
            for s in sizes:
                fam.rows.append(Row(fam, s, self.values(t, s, spread), {}))
            if fam.in_catalogue and outside:
                if rnd.random() < 0.15:                        # new size, after the 2022 catalogue
                    s = outside.pop(rnd.randrange(len(outside)))
                    fam.rows.append(Row(fam, s, self.values(t, s, spread), {}, printed=False))
                if outside and rnd.random() < 0.10:            # discontinued: printed, no ERP item
                    s = outside.pop(rnd.randrange(len(outside)))
                    fam.rows.append(Row(fam, s, self.values(t, s, spread), {}, discontinued=True))
            order = {s: j for j, s in enumerate(all_sizes)}
            fam.rows.sort(key=lambda row: order[row.size])
            for row in fam.rows:
                row.printed = row.printed and fam.in_catalogue
                row.cat = dict(row.erp) if row.printed else {}
            self.families.append(fam)

    @staticmethod
    def values(t: dict, size: str, spread: tuple[float, float]) -> dict:
        hyd = t["hyd"]
        if hyd:
            idm = DASH[size][1]
            wp = t["wp"][size]
            bend = t["bend"][size]
            bp = 4 * wp
        else:
            idm = IND[size]
            wp, bp = t["wp"], t["bp"]
            bend = round(idm * t["bendx"] / 5) * 5
        a, b = t["wall"]
        od = round(idm + 2 * (a + b * idm) * spread[0], 1)
        weight = round(t["k"] * (od * od - idm * idm) * spread[1], 2)
        v = {ID: fmt(ID, idm, hyd), OD: fmt(OD, od, hyd), WP: fmt(WP, wp, hyd)}
        if hyd:
            v[PSI] = str(int(round(wp * 14.5038, -1)))
        v[BP] = fmt(BP, bp, hyd)
        if t.get("vac"):
            v[VAC] = fmt(VAC, t["vac"], hyd)
        v[BEND] = fmt(BEND, bend, hyd)
        v[WEIGHT] = fmt(WEIGHT, max(weight, 0.05), hyd)
        return v

    def make_items(self) -> None:
        rnd = self.rnd
        for fam in self.families:
            for row in fam.rows:
                if row.discontinued:
                    continue
                if fam.t["hyd"]:
                    base = f"{fam.code}-{row.size.lstrip('-')}"
                    unit, reel = "reel 50 m", "R50"
                else:
                    base = f"{fam.code}-{IND[row.size]:03d}"
                    unit, reel = "coil 40 m", "C40"
                row.items.append(Item(base, self.code(), row, "cut length"))
                if rnd.random() < 0.35:
                    row.items.append(Item(f"{base} {reel}", self.code(), row, unit))
                if rnd.random() < 0.07:                        # two ERP records, one name
                    row.items.append(Item(base, self.code(), row, "cut length, legacy record"))
                self.items += row.items

    # -- the disagreements -------------------------------------------------------------------
    def neighbourhood(self, row: Row) -> str:
        """The numbers a retriever is likely to put next to this row: every row of the same hose type
        (sibling brands share the standard's tables) or of the same size, the temperatures, the
        technical pages, and the values planted so far."""
        key = (row.family.tkey, row.size)
        if key not in self._nb:
            parts = [UPDATED, "2022", "50 m", "40 m"] + [b for _, b in TECHNICAL_PAGES()]
            parts += FEATURES_HYD + FEATURES_IND + list(NORMS.values())
            for fam in self.families:
                parts += [str(fam.temps_erp[0]), str(fam.temps_erp[1]), fam.code]
                for r in fam.rows:
                    if fam.tkey == row.family.tkey or r.size == row.size:
                        parts += list(r.erp.values()) + [it.name for it in r.items]
            self._nb[key] = " ".join(parts)
        return self._nb[key]

    def free(self, v: str, row: Row) -> bool:
        """A catalogue value in disagreement must not occur among the numbers a retriever would put next
        to it: the exposure check (score.py) is a substring match, and a coincidence would count as
        exposure. Realistic values that pass this test are kept; the others are drawn again."""
        return v not in self.neighbourhood(row) and v not in self._planted_text

    def use(self, *vs: str) -> None:
        self._planted_text += " " + " ".join(vs)

    def rerate(self, row: Row) -> dict | None:
        """The pressure rating the 2022 catalogue printed before the ERP was updated (lower)."""
        wp, ratio = int(row.erp[WP]), int(row.erp[BP]) // int(row.erp[WP])
        for f in [1 + i / 100 for i in range(8, 26)]:
            old = int(round(wp / f / 5) * 5) if wp > 30 else wp - int(round(wp * (f - 1))) - 1
            new = {WP: str(old), BP: str(old * ratio)}
            if PSI in row.erp:
                new[PSI] = str(int(round(old * 14.5038, -1)))
            if all(self.free(v, row) and differs(row.erp[a], v) for a, v in new.items()):
                return new
        return None

    def plant(self) -> None:
        rnd = self.rnd
        printed = [f for f in self.families if f.in_catalogue]
        # re-rated families: the catalogue has the old pressure rating on every row (only families
        # where every row can take one), or the old maximum temperature
        eligible = [f for f in printed if all(self.rerate(r) for r in f.rows if r.printed)]
        pressure = rnd.sample(eligible, min(len(eligible), self.n_rerated_pressure))
        for fam in pressure:
            for row in fam.rows:
                new = self.rerate(row) if row.printed else None
                if new:                     # None only if an earlier row of the family took the value
                    row.cat.update(new)
                    self.use(*new.values())
        rest = [f for f in printed if f not in pressure]
        temp = rnd.sample(rest, min(len(rest), self.n_rerated_temp))
        for fam in temp:
            tmin, tmax = fam.temps_erp
            for d in (21, 18, 11, 13, 7, 9, 23, 17, 15, 20, 25, 30):
                if self.free(str(tmax - d), fam.rows[0]):
                    fam.temps_cat = (tmin, tmax - d)
                    self.use(str(tmax - d))
                    break
        rerated = {id(f) for f in pressure + temp}
        rows = [r for f in printed if id(f) not in rerated for r in f.rows if r.printed and r.items]
        rnd.shuffle(rows)
        conflict_rows = rows[:self.n_conflict_rows]
        precision_rows = rows[self.n_conflict_rows:self.n_conflict_rows + self.n_precision_rows]
        attrs_w = [(OD, 25), (BEND, 20), (WEIGHT, 30), (WP, 15), (BP, 10)]
        for row in conflict_rows:
            k = rnd.choices([1, 2, 3], [50, 35, 15])[0]
            pool = [a for a, _ in attrs_w]
            ws = [w for _, w in attrs_w]
            chosen = []
            while len(chosen) < k:
                a = rnd.choices(pool, ws)[0]
                if a not in chosen:
                    chosen.append(a)
            for a in chosen:
                v = self.other_value(a, row)
                if v is not None:
                    row.cat[a] = v
                    self.use(v)
        for row in precision_rows:
            a = rnd.choice([WEIGHT, OD])
            cat = row.cat[a]
            d = len(cat.split(".")[1])
            for _ in range(50):
                delta = rnd.choice([-4, -3, -2, -1, 1, 2, 3, 4]) / 10 ** (d + 1)
                erp = f"{float(cat) + delta:.{d + 1}f}"
                if not differs(erp, cat) and erp != cat:
                    break
            else:
                continue
            row.erp[a] = erp
        # what the two sources now say, per item
        for it in self.items:
            row, fam = it.row, it.row.family
            if not row.printed:
                continue
            for a, ev in row.erp.items():
                cv = row.cat[a]
                if ev == cv:
                    continue
                (self.planted if differs(ev, cv) else self.precision)[(it.code, a)] = (ev, cv)
            (te, tc) = (str(fam.temps_erp[1]), str(fam.temps_cat[1]))
            if te != tc:
                assert differs(te, tc)
                self.planted[(it.code, TMAX)] = (te, tc)

    def other_value(self, attr: str, row: Row) -> str | None:
        """A value the 2022 catalogue could have printed instead: same format, plausibly close."""
        rnd, erp, hyd = self.rnd, row.erp[attr], row.family.t["hyd"]
        x = float(erp)
        for _ in range(200):
            if attr == OD:
                v = fmt(OD, x + rnd.choice([-1, 1]) * rnd.choice([0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.2]), hyd)
            elif attr == BEND:
                v = fmt(BEND, x + rnd.choice([-1, 1]) * rnd.choice([5, 10, 15, 20, 25, 30, 35, 40, 50]), hyd)
            elif attr == WEIGHT:
                v = fmt(WEIGHT, x * rnd.uniform(0.84, 1.16), hyd)
            elif attr == WP:
                v = fmt(WP, round(x * rnd.uniform(0.85, 1.15) / 5) * 5 if x > 30
                        else x + rnd.choice([-3, -2, -1, 1, 2, 3]), hyd)
            else:
                v = fmt(BP, round(x * rnd.uniform(0.85, 1.15) / 5) * 5 if x >= 100
                        else x + rnd.choice([-10, -5, 5, 10]), hyd)
            if float(v) > 0 and differs(erp, v) and self.free(v, row):
                return v
        return None

    # -- the vault the Mosaix import would have written ---------------------------------------
    def write_source(self, root: Path) -> None:
        rnd = self.rnd
        files: dict[str, str] = {}
        chapters = [c for c, _ in CHAPTERS]
        fam_by_chapter: dict[int, list[Family]] = {}
        for fam in self.families:
            fam_by_chapter.setdefault(fam.t["chapter"], []).append(fam)
        for fams in fam_by_chapter.values():
            fams.sort(key=lambda f: f.name)

        # catalogue pages, in print order
        pages: list[tuple[str, str, str, list[tuple[str, str]], list[str]]] = []  # stem, title, body, ents, links
        page_no = 2
        pages.append((f"Catalogue 2022 p{page_no:03d} Offices and contacts", "Offices and contacts",
                      "# Offices and contacts\n\nHead office, sales offices and regional warehouses. "
                      "Opening hours and order desk.\n", [], []))
        page_no += 1
        chapter_page: dict[int, str] = {}
        for ci, (chapter, text) in enumerate(CHAPTERS):
            fams = [f for f in fam_by_chapter.get(ci, []) if f.in_catalogue]
            if not fams:
                continue
            stem = f"Catalogue 2022 p{page_no:03d} {chapter}"
            chapter_page[ci] = stem
            body = (f"# {chapter}\n\n{text}\n\nIn this chapter: " + ", ".join(f.name for f in fams) + ".\n\n"
                    f"## Collegati\n\n- {link(chapter)}\n")
            pages.append((stem, f"{chapter} (catalogue 2022, p. {page_no})", body,
                          [(chapter, "product")], [chapter]))
            page_no += 1
            for fam in fams:
                fam.page = f"Catalogue 2022 p{page_no:03d} {fam.name}"
                pages.append((fam.page, f"{fam.name} (catalogue 2022, p. {page_no})", self.catalogue_body(fam),
                               [(fam.name, "product")], [fam.name]))
                page_no += 1
        for title, body in TECHNICAL_PAGES():
            pages.append((f"Catalogue 2022 p{page_no:03d} {title}", f"{title} (catalogue 2022, p. {page_no})",
                          body, [], []))
            page_no += 1
        pages.append((f"Catalogue 2022 p{page_no:03d} Warranty and returns", "Warranty and returns",
                      "# Warranty and returns\n\nWarranty terms, conditions of sale and returns of goods.\n", [], []))
        for stem, title, *_ in pages:
            is_company = bool(COMPANY_PAGE.search(stem) or COMPANY_PAGE.search(title))
            assert is_company == (title in ("Offices and contacts", "Warranty and returns")), stem
        for stem, title, body, ents, links in pages:
            fam_name = ents[0][0] if ents else "the range"
            summary = fit_summary(f"Page of the 2022 catalogue: {title}. Printed by family and size, as "
                                  f"converted from the PDF to Markdown; tables kept as Markdown tables.",
                                  "The ERP items are joined to it by family and size.")
            fm = [("title", q(title)), ("id", ulid(rnd)), ("type", "excerpt"), ("updated", UPDATED),
                  ("tags", flow(["catalogue"])), ("status", "sourced"), ("summary", q(summary)),
                  ("keywords", flow(fit_keywords([fam_name, "catalogue 2022", "catalogue page", "table"],
                                                 ["sizes", "pressure", "hose", "pdf conversion"]))),
                  ("entities", entities_block(ents + [("catalogue 2022", "document")])),
                  ("relations", "[]"), ("links", flow(links)), ("source_ref", q(f"catalogue-2022#{stem[15:19]}")),
                  ("rev", "REV")]
            files[f"catalogo_pdf/{stem}.md"] = note(fm, body)
        page_stems = [p[0] for p in pages]
        dossier_summary = fit_summary(
            f"The 2022 catalogue as one composed document: its {len(pages)} pages in print order, as the "
            "import split the PDF converted to Markdown.", "Read the pages through their notes.")
        fm = [("title", "Catalogue 2022"), ("id", ulid(rnd)), ("type", "document"), ("updated", UPDATED),
              ("tags", flow(["dossier", "catalogue"])), ("status", "sourced"), ("summary", q(dossier_summary)),
              ("keywords", flow(["catalogue 2022", "dossier", "print order", "pages", "pdf conversion",
                                 "hose catalogue"])),
              ("entities", entities_block([("catalogue 2022", "document")])), ("relations", "[]"),
              ("links", flow(page_stems)), ("fragments", flow(page_stems)),
              ("dossier", "{kind: catalogue, basis: document, criterion: {description: "
                          "pages of the 2022 catalogue in print order}}"),
              ("rev", "REV")]
        files["_dossier/dossier_catalogo_pdf 2022.md"] = note(
            fm, "# Catalogue 2022\n\nThe pages in print order.\n\n" + "\n".join(f"- {link(s)}" for s in page_stems))

        # ERP records: chapters, norms, applications, families, items
        for ci, (chapter, text) in enumerate(CHAPTERS):
            fams = fam_by_chapter.get(ci, [])
            if not fams:
                continue
            coll = [link(f.name) for f in fams] + ([link(chapter_page[ci])] if ci in chapter_page else [])
            files[f"notes/chapter/{chapter}.md"] = self.erp_note(
                kind="chapter", stem=chapter, title=chapter, desc=text, code=f"CH{ci + 1:02d}",
                fields={"code": f"CH{ci + 1:02d}", "name": chapter}, attrs={}, links=[f.name for f in fams],
                coll=coll, ents=[(chapter, "product")], rels=[], tags=["chapter"],
                summary=f"Catalogue chapter {chapter} in the ERP: {text} It groups {len(fams)} families.",
                keywords=[chapter, "chapter", "erp api", "hose families", "product tree"])
        for stem, title in NORMS.items():
            fams = [f for f in self.families if stem in f.t["norms"]]
            if not fams:
                continue
            files[f"notes/norm/{stem}.md"] = self.erp_note(
                kind="norm", stem=stem, title=title, desc=NORM_TEXT[stem], code=f"N-{list(NORMS).index(stem) + 1:02d}",
                fields={"code": stem.replace(" ", "-"), "name": title}, attrs={},
                links=[f.name for f in fams], coll=[link(f.name) for f in fams], ents=[(title, "document")],
                rels=[], tags=["norm"],
                summary=f"Standard {title} as the ERP lists it: {NORM_TEXT[stem]} Families that comply: "
                        + ", ".join(f.name for f in fams[:6]) + ".",
                keywords=[title, "standard", "norm", "compliance", "erp api", "hose standard"])
        for app in APPLICATIONS:
            fams = [f for f in self.families if app in f.t["apps"]]
            if not fams:
                continue
            files[f"notes/application/{app}.md"] = self.erp_note(
                kind="application", stem=app, title=app, desc=f"Application area: {app.lower()}.",
                code=f"APP-{APPLICATIONS.index(app) + 1:02d}",
                fields={"code": f"APP-{APPLICATIONS.index(app) + 1:02d}", "name": app}, attrs={},
                links=[f.name for f in fams], coll=[link(f.name) for f in fams], ents=[(app, "application")],
                rels=[], tags=["application"],
                summary=f"Application {app} in the ERP: the families suggested for it, such as "
                        + ", ".join(f.name for f in fams[:5]) + ".",
                keywords=[app, "application", "use case", "erp api", "hose selection"])
        for fam in self.families:
            t = fam.t
            chapter = chapters[t["chapter"]]
            tube, cover = t["tube"]
            norms = [NORMS[n] for n in t["norms"]]
            attrs = {"Tube": tube, "Reinforcement": t["reinf"], "Cover": cover,
                     TMIN: str(fam.temps_erp[0]), TMAX: str(fam.temps_erp[1])}
            items = [it for row in fam.rows for it in row.items]
            coll = ([link(chapter)] + [link(n, NORMS[n]) for n in t["norms"]] + [link(a) for a in t["apps"]]
                    + [link(it.code, it.name) for it in items])
            files[f"notes/family/{fam.name}.md"] = self.erp_note(
                kind="family", stem=fam.name, title=fam.name, desc=t["what"], code=fam.erp_code,
                fields={"code": fam.code, "name": fam.name, "chapter": chapter}, attrs=attrs,
                links=[chapter] + t["norms"] + t["apps"], coll=coll, ents=[(fam.name, "product")],
                rels=[(fam.name, "part of", chapter)] + [(fam.name, "complies with", n) for n in norms],
                tags=["family", "hydraulic" if t["hyd"] else "industrial"],
                summary=f"Hose family {fam.name} ({fam.code}) in the ERP: {t['what']} {len(items)} items; "
                        f"standards " + ", ".join(norms) + ".",
                keywords=[fam.name, fam.code, "hose family", chapter] + norms,
                pages=[fam.page] if fam.in_catalogue else [], cataloghi=fam.in_catalogue)
        for it in self.items:
            row, fam = it.row, it.row.family
            t = fam.t
            size = (f"{row.size} ({DASH[row.size][0]} in, DN {DASH[row.size][2]})" if t["hyd"]
                    else f"{row.size} in (ID {IND[row.size]} mm)")
            attrs = dict(row.erp)
            attrs[TMIN], attrs[TMAX] = str(fam.temps_erp[0]), str(fam.temps_erp[1])
            vbs = {a: v for (code, a), v in {**self.planted, **self.precision}.items() if code == it.code}
            conflict = any(code == it.code for code, _ in self.planted)
            norms = [NORMS[n] for n in t["norms"]]
            files[f"notes/item/{it.code}.md"] = self.erp_note(
                kind="item", stem=it.code, title=it.name, desc=f"{t['what']} Size {size}, {it.packaging}.",
                code=it.code,
                fields={"code": it.code, "name": it.name, "family": fam.code, "size": size,
                        "packaging": it.packaging, "unit": "m"},
                attrs=attrs, links=[fam.name] + t["norms"] + t["apps"][:1],
                coll=[link(fam.name)] + [link(n, NORMS[n]) for n in t["norms"]] + [link(t["apps"][0])],
                ents=[(it.name, "product")],
                rels=[(it.name, "belongs to", fam.name)] + [(it.name, "complies with", n) for n in norms],
                tags=["item", "hydraulic" if t["hyd"] else "industrial"],
                summary=f"Hose item {it.name}, ERP code {it.code}, of the {fam.name} family: size {size}, "
                        f"{it.packaging}. Standards " + ", ".join(norms) + ".",
                keywords=[it.name, fam.name, fam.code, "hose item", size.split(" (")[0]] + norms,
                pages=[fam.page] if row.printed else [], cataloghi=row.printed, vbs=vbs,
                status="to-confirm" if conflict else "sourced")

        # vault-level notes: map of content, meta note, ledger
        home_links = ["Catalogue 2022", "Conventions", "Open questions"] + [c for c in chapters
                                                                              if f"notes/chapter/{c}.md" in files]
        body = ("# Home\n\nThe range by catalogue chapter: "
                + ", ".join(link(c) for c in home_links[3:])
                + f".\n\nThe 2022 catalogue page by page: {link('dossier_catalogo_pdf 2022', 'Catalogue 2022')}."
                  f"\n\nConventions: {link('Conventions')}. Open questions: {link('Open questions')}.\n")
        fm = [("title", "Home"), ("id", ulid(rnd)), ("type", "moc"), ("updated", UPDATED), ("tags", flow(["moc"])),
              ("status", "sourced"),
              ("summary", q(fit_summary("Map of content of the synthetic hose range: catalogue chapters, the "
                                        "2022 catalogue as a composed document, conventions and open questions.",
                                        "Start here."))),
              ("keywords", flow(["home", "map of content", "hose range", "chapters", "catalogue 2022",
                                 "entry point"])),
              ("entities", entities_block([("catalogue 2022", "document")])), ("relations", "[]"),
              ("links", flow(["dossier_catalogo_pdf 2022"] + home_links[1:])), ("rev", "REV")]
        files["Home.md"] = note(fm, body)
        fm = [("title", "Conventions"), ("id", ulid(rnd)), ("type", "meta"), ("updated", UPDATED),
              ("tags", flow(CONVENTIONS_TAGS)), ("status", "sourced"),
              ("summary", q(fit_summary("Meta note of the synthetic hose range vault: folders, the reliability "
                                        "key, values_by_source for the two sources and the relation vocabulary.",
                                        "Declares Mosaix 2.0."))),
              ("keywords", flow(["conventions", "meta note", "values_by_source", "reliability", "sources",
                                 "relation vocabulary"])),
              ("entities", entities_block([("ERP API", "document"), ("catalogue 2022", "document")])),
              ("relations", "[]"), ("links", flow(["Home", "Open questions"])), ("mosaix", '"2.0"'),
              ("reliability", "{key: status, values: [sourced, to-confirm, superseded]}"),
              ("entity_types", flow(["application"])), ("relation_types", flow(RELATION_TYPES)),
              ("rev", "REV")]
        files["_meta/Conventions.md"] = note(fm, (
            "# Conventions\n\nFolders: `notes/<kind>/` one note per ERP API record (item, family, norm, chapter, "
            "application); `catalogo_pdf/` one note per page of the 2022 catalogue; `_dossier/` the catalogue as "
            "a composed document.\n\nTwo sources: `ERP API` and `catalogue 2022`. Where both give a value for "
            "the same attribute and the values differ, the note keeps both in `values_by_source` and sets "
            "`status: to-confirm`. A catalogue value that is only less precise (0.82 for 0.818) is kept in "
            "`values_by_source` and is not a disagreement.\n\nMap of content: [[Home]]. Ledger: "
            "[[Open questions]].\n"))
        n_conf = len({c for c, _ in self.planted})
        fm = [("title", "Open questions"), ("id", ulid(rnd)), ("type", "ledger"), ("updated", UPDATED),
              ("tags", flow(["meta", "ledger"])), ("status", "sourced"),
              ("summary", q(fit_summary("Ledger of what the two sources leave open: item values the ERP API and "
                                        "the 2022 catalogue print differently, kept with status to-confirm.",
                                        "One entry per kind of disagreement."))),
              ("keywords", flow(["open questions", "to-confirm", "disagreements", "values_by_source",
                                 "erp api", "catalogue 2022"])),
              ("entities", entities_block([("ERP API", "document"), ("catalogue 2022", "document")])),
              ("relations", "[]"), ("links", flow(["Conventions", "Home"])), ("rev", "REV")]
        files["_meta/Open questions.md"] = note(fm, (
            f"# Open questions\n\n## Values to confirm\n\n- {n_conf} item notes have at least one attribute "
            "the two sources print differently: query `status = to-confirm`, read `values_by_source`.\n"
            "- Owner: product data. Status: open.\n"))

        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")

    def catalogue_body(self, fam: Family) -> str:
        t = fam.t
        tube, cover = t["tube"]
        norms = ", ".join(NORMS[n] for n in t["norms"])
        tmin, tmax = fam.temps_cat
        cols = [c for c in (ID, OD, WP, PSI, BP, VAC, BEND, WEIGHT) if c in fam.rows[0].erp]
        if t["hyd"]:
            header = ["Size", "Inch", "DN"] + [HEADER[c] for c in cols]
        else:
            header = ["Size"] + [HEADER[c] for c in cols]
        rows = []
        for row in fam.rows:
            if not row.printed:
                continue
            lead = ([row.size, DASH[row.size][0], f"{DASH[row.size][2]:02d}"] if t["hyd"]
                    else [f'{row.size}"'])
            rows.append(lead + [row.cat[c] for c in cols])
        apps = ", ".join(a.lower() for a in t["apps"])
        pool = FEATURES_HYD if t["hyd"] else FEATURES_IND
        feats = [f.format(sf=int(int(fam.rows[0].erp[BP]) / int(fam.rows[0].erp[WP])), fam=fam.name)
                 for f in self.rnd.sample(pool, 3)]
        return (f"# {fam.name}\n\n{t['what']}\n\nTube: {tube}. Reinforcement: {t['reinf']}. Cover: {cover}.\n\n"
                f"Standards: {norms}. Temperature range: {tmin} °C to +{tmax} °C.\n\nApplications: {apps}.\n\n"
                + "\n".join(f"- {f}" for f in feats) + "\n\n"
                + table(header, rows) + "\n\nOrdering: state family, size and length. Values in the table are "
                "nominal; bend radius is measured to the inside of the bend.\n"
                f"\n## Collegati\n\n- {link(fam.name)}\n")

    def erp_note(self, *, kind, stem, title, desc, code, fields, attrs, links, coll, ents, rels, tags, summary,
                 keywords, pages=(), cataloghi=False, vbs=None, status="sourced") -> str:
        body = [f"# {title}", "", desc, "", table(["campo", "valore"], [[k, v] for k, v in fields.items()])]
        if attrs:
            body += ["", table(["attributo", "valore"], [[k, v] for k, v in attrs.items()])]
        if pages:
            body += ["", "## Unione API / catalogo", ""] + [f"- {link(p)}" for p in pages]
        body += ["", "## Collegati", ""] + [f"- {c}" for c in coll]
        fm = [("title", q(title)), ("id", ulid(self.rnd)), ("type", kind), ("updated", UPDATED),
              ("tags", flow(tags)), ("status", status),
              ("summary", q(fit_summary(summary, "Record of the ERP API, imported as a note."))),
              ("keywords", flow(fit_keywords(keywords, ["erp api", "hose", "product data"]))),
              ("entities", entities_block(ents)), ("relations", relations_block(rels)),
              ("links", flow(list(dict.fromkeys(links + list(pages))))),
              ("source_ref", q(f"erp-api/{kind}/{code}")), ("codes", flow([code]))]
        if cataloghi:
            fm.append(("cataloghi", flow([CAT_KEY])))
        if vbs:
            fm.append(("values_by_source", "{" + ", ".join(
                f"{a}: {{{ERP_KEY}: \"{e}\", {CAT_KEY}: \"{c}\"}}" for a, (e, c) in sorted(vbs.items())) + "}"))
        fm.append(("rev", "REV"))
        return note(fm, "\n".join(body) + "\n")

    def run(self, source: Path) -> None:
        self.make_families()
        self.make_items()
        self.plant()
        self.write_source(source)


# --------------------------------------------------------------------------------------------
def check_gold(out: Path, gen: Generator) -> dict:
    """The gold the build extracted must be the gold planted; every control must be printed in the
    item's own catalogue row."""
    conflicts = [json.loads(x) for x in (out / "gold" / "conflicts.jsonl").read_text(encoding="utf-8").splitlines()]
    agreements = [json.loads(x) for x in (out / "gold" / "agreements.jsonl").read_text(encoding="utf-8").splitlines()]
    got = {(Path(c["note"]).stem, c["attribute"]): (c["values"][ERP_KEY], c["values"][CAT_KEY]) for c in conflicts}
    if got != gen.planted or len(got) != len(conflicts):
        missing = set(gen.planted) - set(got)
        extra = set(got) - set(gen.planted)
        raise SystemExit(f"gold differs from what was planted: {len(missing)} missing, {len(extra)} extra")
    by_code = {it.code: it for it in gen.items}
    for a in agreements:
        it = by_code[Path(a["note"]).stem]
        if it.row.cat.get(a["attribute"]) != a["value"] or it.row.erp.get(a["attribute"]) != a["value"]:
            raise SystemExit(f"control {a['sku']} {a['attribute']} is not what both sources print")
    return {"conflicts": len(conflicts), "conflict_items": len({k[0] for k in got}),
            "agreements": len(agreements), "precision_only": len(gen.precision)}


def generate(out: Path, seed: int = SEED, families: int = 80, conflict_rows: int = 75, rerated_pressure: int = 2,
             rerated_temp: int = 1, precision_rows: int = 40, erp_only_share: float = 0.25,
             leak_terms: list[str] | None = None) -> dict:
    gen = Generator(seed, families, conflict_rows, rerated_pressure, rerated_temp, precision_rows, erp_only_share)
    params = {"seed": seed, "families": families, "conflict_rows": conflict_rows,
              "rerated_pressure": rerated_pressure, "rerated_temp": rerated_temp,
              "precision_rows": precision_rows, "erp_only_share": erp_only_share}
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "vault"
        gen.run(src)
        manifest = build(src, out, PassThrough(leak_terms), ERP_KEY, CAT_KEY,
                         source_name=f"synthetic seed {seed}", write_private=False)
    gold = check_gold(out, gen)
    erp = sorted((out / "raw" / "erp_api").rglob("*.json"))
    sizes = [len(p.read_text(encoding="utf-8")) for p in erp]
    kinds: dict[str, int] = {}
    for p in erp:
        kinds[p.parent.name] = kinds.get(p.parent.name, 0) + 1
    manifest["synthetic"] = {
        "generator": f"synthetic_corpus.py v{GENERATOR_VERSION}", "params": params,
        "families_in_catalogue": sum(f.in_catalogue for f in gen.families),
        "erp_records_by_kind": dict(sorted(kinds.items())),
        "erp_record_chars_mean": round(sum(sizes) / max(1, len(sizes))), "erp_record_chars_max": max(sizes),
        "catalogue_sections": manifest["notes_out"] - sum(kinds.values()) - 4,
        "gold_matches_planted": True, **gold,
    }
    (out / "corpus.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8",
                                     newline="\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--families", type=int, default=80)
    ap.add_argument("--conflict-rows", type=int, default=75, help="catalogue rows with 1-3 values that differ")
    ap.add_argument("--rerated-pressure", type=int, default=2, help="families whose pressure rating changed")
    ap.add_argument("--rerated-temp", type=int, default=1, help="families whose max temperature changed")
    ap.add_argument("--precision-rows", type=int, default=40, help="rows where the catalogue only rounds")
    ap.add_argument("--erp-only-share", type=float, default=0.25, help="share of families not in the catalogue")
    ap.add_argument("--leak-terms-from", type=Path, default=None,
                    help="private anonymisation config: fail if any of its names appears in the output")
    a = ap.parse_args()
    leak_terms = None
    if a.leak_terms_from:
        from anonymize import load_private
        private = load_private(str(a.leak_terms_from))
        leak_terms = [re.escape(b) for b in private.get("brands", {})] + list(private.get("leak_terms", []))
    m = generate(a.out, a.seed, a.families, a.conflict_rows, a.rerated_pressure, a.rerated_temp,
                 a.precision_rows, a.erp_only_share, leak_terms)
    print(json.dumps({k: v for k, v in m.items() if k != "sha256"}, indent=1, ensure_ascii=False))
    if leaked(m["leaks"]):
        print("LEAK: a private name appears in the synthetic corpus, see corpus.json -> leaks", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
