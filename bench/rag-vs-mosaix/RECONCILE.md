# Building the vault, measured (#40)

Every other result in this folder reads a vault that was reconciled before the test. This page
measures the step before: `mosaix reconcile` building that vault from the raw sources. No model
and no network are used, so the run is free and anyone can repeat it.

Run of 2026-12-19, synthetic corpus, seed 20261210, one Windows laptop, Python 3.13.

```bash
python synthetic_corpus.py --out corpus-synth
python measure_reconcile.py --corpus corpus-synth --seeds 5 --out runs/reconcile-measure
```

The mapping is `reconcile-synth.json`: ERP API item records (JSON) as the primary source, the
catalogue's Markdown tables as the second. Rows are joined on family and size. The family code of
the ERP is translated to the catalogue's family name with a lookup read from the ERP family
records. The catalogue writes the temperature range once per family, in a sentence: two declared
regular expressions read it (`section_values`). Nothing else is read from prose.

## 1. Clean sources

The plan is built from `raw/` only. The gold (`gold/conflicts.jsonl`) is what the generator planted.

| measure | result |
|---|---|
| ERP item records | 735 |
| joined to a catalogue row | 542 (193 are not printed in the catalogue: counted, not flagged) |
| values both sources report | 4,842 |
| contradictions planted / recorded / found | 180 / 180 / 180 |
| recall, precision | 1.00, 1.00 |
| recorded values equal to the gold | 180 of 180 |
| precision-only differences (0.818 against 0.82) planted / recorded as conflicts | 53 / 0 |
| items with the same values by source as the generator's own vault | 735 of 735 |
| decisions in the ledger (conflicts grouped by family, quantity, sources) | 88 for 180 conflicts |
| catalogue rows that match no ERP record (reported, in the ledger) | 4 |
| notes written, checker | 735, CONFORMANT, 0 errors, 0 warnings |
| second run on the same sources | 0 files written |

The 4 unmatched rows are in the generated corpus itself: sizes the catalogue prints and the ERP
does not hold.

## 2. Join errors planted on purpose

Twenty errors are planted in a copy of the catalogue, five of each kind, on tables drawn at random.
Repeated with 5 seeds: 100 errors.

| planted error | what the tool must do | reported | in the ledger |
|---|---|---|---|
| a row printed twice, with two pressures | `ambiguous`: no value taken from either row | 25 of 25 | 25 of 25 |
| a size written another way (`-12` as `12`, `3/4"` as `3/4 inch`) | `orphan_row`: the row is not joined | 25 of 25 | 25 of 25 |
| a family renamed in the catalogue | every row of it an `orphan_row`, no item joined | 25 of 25 | 25 of 25 |
| two column headers exchanged (outer diameter, working pressure) | `swapped_columns`: neither column compared | 25 of 25 | 25 of 25 |

Across the five runs:

| measure | result |
|---|---|
| records joined to a wrong row | 0 |
| conflicts recorded that the clean sources do not have | 0 |
| planted contradictions not compared, because their row was not joined or their column was left out | 9 to 29 per run, all on records an error touches |
| checker on the vault written from the damaged sources | CONFORMANT in all 5 |

So a join error costs coverage, not correctness: the contradictions behind it are not seen until
a person fixes the source or the mapping, and the ledger says where.

## 3. Time

| step | seconds |
|---|---|
| plan (read 735 JSON records and 60 catalogue tables, join, compare) | 0.2 |
| render 738 notes and the ledger | 0.1 |
| write them (738 atomic writes, each flushed to disk, one journal) | 3.9 |
| reference checker on the new vault | 8.9 on the first read, 0.2 afterwards |
| whole second run (plan, compare with the vault, checker) | 1.0 |

Cost in model tokens: 0. The mapping file was written by hand; that time is not measured.

## Limits

- **One corpus, and the one the rules were tuned on.** The mapping language was also tried on a
  second, different dataset (two price lists, `example-reconcile/`), but only this corpus has a
  planted gold. A corpus from someone else is the missing test.
- **The planted errors are the ones the tool was designed to catch.** The four kinds were listed
  before the code was written, and the rule for exchanged columns was written knowing that some
  families are re-rated. A join error of another kind, for example two different products that
  share a family and a size, is not measured.
- **Exchanged columns are recognised by their values.** Two columns with similar numbers would
  not be told apart.
- **Tables only.** The catalogue's prose is not reconciled, apart from the one declared sentence.
  A source that writes its values in sentences needs an extraction step first, and that step
  would have its own error rate.
- **The gold and the tool share the precision rule** (`mosaix.reconcile.values.differs`). The
  measurement shows the join is right, not that the rule is the right one for a given business.
- Times are from one machine and include an antivirus scan of new files on the first read.
