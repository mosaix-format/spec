---
title: Conventions
id: 01850A9D5DZQT02J8VBX68CZ48
type: meta
updated: 2026-09-30
tags: [moc, meta, ledger, item, family, norm, chapter, application, catalogue, dossier, hydraulic, industrial]
status: sourced
summary: "Meta note of the synthetic hose range vault: folders, the reliability key, values_by_source for the two sources and the relation vocabulary."
keywords: [conventions, meta note, values_by_source, reliability, sources, relation vocabulary]
entities:
  - {name: ERP API, type: document}
  - {name: catalogue 2022, type: document}
relations: []
links: ["Home", "Open questions"]
mosaix: "2.0"
reliability: {key: status, values: [sourced, to-confirm, superseded]}
entity_types: [application]
relation_types: [belongs to, complies with, used in, printed in, part of]
domain_keys: {cataloghi: "list, the catalogues that print the item (catalogue 2022); absent when only the ERP API gives it", burst_pressure_bar: "number, as printed", chapter: string, cover: string, family: "string, the family code, one of: AV1SN = Arvelo 1SN; AV4SH = Arvelo 4SH; AVR4 = Arvelo R4; BR4SH = Brennic 4SH; BRR12 = Brennic R12; CV1SN = Corvane 1SN; CV2SN = Corvane 2SN; CV4SP = Corvane 4SP; CVR12 = Corvane R12; DM2SC = Delmora 2SC; DM2SN = Delmora 2SN; DM4SH = Delmora 4SH; DMAW20 = Delmora Air-Water 20; DMR13 = Delmora R13; DMR7 = Delmora R7; ES1SN = Estrion 1SN; ES2SC = Estrion 2SC; ES4SH = Estrion 4SH; ESFD10 = Estrion Food 10; ESR12 = Estrion R12; ESR13 = Estrion R13; FN2SC = Fendril 2SC; FNFU16 = Fendril Fuel 16; FNR13 = Fendril R13; HP4SP = Hesperan 4SP; HPST18 = Hesperan Steam 18; IL2SN = Ilvaro 2SN; ILR12 = Ilvaro R12; ILR13 = Ilvaro R13; JV2SC = Jorvane 2SC; JV2SN = Jorvane 2SN; JVOS10 = Jorvane Oil SD 10; JVR12 = Jorvane R12; KT1SN = Kantrel 1SN; KT2SN = Kantrel 2SN; KT4SH = Kantrel 4SH; KTAW20 = Kantrel Air-Water 20; LV2SN = Lumivar 2SN; LV4SP = Lumivar 4SP; MX1SN = Morvex 1SN; MX2SC = Morvex 2SC; MX2SN = Morvex 2SN; MX4SH = Morvex 4SH; MXAW20 = Morvex Air-Water 20; MXR4 = Morvex R4; MXST18 = Morvex Steam 18; NV2SC = Nalvic 2SC; NV4SP = Nalvic 4SP; NVAW20 = Nalvic Air-Water 20; NVFD10 = Nalvic Food 10; NVR12 = Nalvic R12; OM1SN = Osmira 1SN; OM2SN = Osmira 2SN; OMR12 = Osmira R12; PL1SN = Pellion 1SN; PL2SC = Pellion 2SC; PLCH16 = Pellion Chem 16; PLOS10 = Pellion Oil SD 10; PLR4 = Pellion R4; QN2SN = Quarnis 2SN; QNR12 = Quarnis R12; RV2SC = Rovanta 2SC; RV2SN = Rovanta 2SN; RVCH16 = Rovanta Chem 16; RVR7 = Rovanta R7; SB2SC = Sabrevo 2SC; UM2SC = Ulmeric 2SC; UM2SN = Ulmeric 2SN; UM4SP = Ulmeric 4SP; UMFD10 = Ulmeric Food 10; UMR4 = Ulmeric R4; UMST18 = Ulmeric Steam 18; VD2SC = Vandrel 2SC; VDAW20 = Vandrel Air-Water 20; WD2SC = Wendaro 2SC; WDCH16 = Wendaro Chem 16; WDR12 = Wendaro R12; ZT1SN = Zentaro 1SN; ZTFD10 = Zentaro Food 10; ZTST18 = Zentaro Steam 18", inner_diameter_mm: "number, as printed", max_temperature_c: "number, as printed", min_bend_radius_mm: "number, as printed", min_temperature_c: "number, as printed", outer_diameter_mm: "number, as printed", packaging: string, reinforcement: string, size: string, tube: string, unit: string, vacuum_bar: "number, as printed", weight_kg_m: "number, as printed", working_pressure_bar: "number, as printed", working_pressure_psi: "number, as printed"}
rev: "3ffcdcc95c63"
---
# Conventions

Folders: `notes/<kind>/` one note per ERP API record (item, family, norm, chapter, application); `catalogo_pdf/` one note per page of the 2022 catalogue; `_dossier/` the catalogue as a composed document.

Two sources: `ERP API` and `catalogue 2022`. Where both give a value for the same attribute and the values differ, the note keeps both in `values_by_source` and sets `status: to-confirm`. A catalogue value that is only less precise (0.82 for 0.818) is kept in `values_by_source` and is not a disagreement.

Map of content: [[Home]]. Ledger: [[Open questions]].
