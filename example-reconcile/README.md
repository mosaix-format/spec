# Reconcile example: two price lists

A small example of `mosaix reconcile` that is not about hoses: a bakery buys ingredients, and the
same articles are listed in two files that do not agree everywhere. All data is invented.

- `supplier-price-list.csv`: the supplier's list. 12 articles, semicolons, decimal commas.
- `purchasing-export.csv`: the bakery's own purchasing sheet. 13 rows, commas, other column names.
- `reconcile.json`: the mapping. The supplier list is the primary source (one record per article).
  Rows are joined on the article code, written `FL-0012` in one file and `fl0012` in the other
  (`normalise: ["upper", "alnum"]`). Three columns of the export are mapped to the supplier's names.

```bash
mosaix reconcile example-reconcile/reconcile.json --dry-run
```

```
12 record(s) from supplier price list
  purchasing export: 10 joined, 1 not in this source, 1 ambiguous, 1 row(s) matching no record
  values compared: 30; agreed 24, precision only 1, conflicts 5 on 5 record(s), 4 decision(s)
  problems: ambiguous 1, orphan_row 1
```

What was planted, and what the plan says:

| planted | result |
|---|---|
| 5 values that differ (rye flour price, semolina pack size, fresh yeast lead time, two butter prices) | 5 conflicts, both values kept with their source |
| the two butter prices are one question (Dairy, price) | 4 decisions for 5 conflicts |
| wholemeal flour: 0,948 against 0.95 | precision only, not a conflict |
| dry yeast: 9,80 against 9.8 | agreed |
| brown sugar is not in the export | counted, not a problem |
| sea salt is in the export twice, with two prices | `ambiguous`: no value taken, both rows listed |
| olive oil is in the export only | `orphan_row`: reported, no record invented |
| columns `product` and `organic` are not mapped | listed under `unmapped_columns` in the report |

`--report report.json` writes the full report: counts, every conflict, the decisions and the
problems.

## Writing the vault

```bash
mosaix reconcile example-reconcile/reconcile.json --out my-vault
```

```
vault my-vault: 12 note(s) created, 0 updated, 0 unchanged
ledger _meta/Open questions.md: 6 entries opened, 0 still open, 0 closed, 0 already decided
checker: CONFORMANT (0 error(s), 0 warning(s))
```

- One note per article in `notes/product/`. The rye flour note is `status: to-confirm`, keeps
  `values_by_source: {Price (EUR/kg): {supplier price list: "1,20", purchasing export: "1.35"}}`
  and prints both prices in its body.
- The ledger gets 6 entries: the 4 decisions and the 2 join problems. Nothing was guessed: the
  sea salt note has the supplier's values only.
- An empty folder also gets the meta note, `Home` and a map of the records, so the vault passes
  the checker. An existing vault keeps its own.
- Run it again and nothing is written. Note ids come from the article code, so they never change.
- Change a price in a source and run it again: one note is updated, and a ledger entry the
  sources no longer support is closed with the date. Entries a person wrote stay as they are.

Then query it:

```bash
mosaix query my-vault "type:product status:to-confirm" --fields category,values_by_source
mosaix questions my-vault --group sources
```

## Deciding

The tool records, a person decides:

```bash
mosaix resolve vault "FL-0040 Durum semolina" --attribute "Pack size (kg)" \
  --keep "purchasing export" --by "Ada Rossi" --why "the 20 kg pack is what arrives"
```

The ledger entry gets the decision (who, why, date, the source kept) and becomes `resolved`. The
note is `sourced` again and still prints both values, the one kept marked. The note as it was is
kept next to it as `FL-0040 Durum semolina_superseded.md`. Run `mosaix reconcile` again: nothing
is written. Change the pack size in a source and run it again: the conflict is open again, with
the earlier decision quoted.

## When a source changes

```bash
mosaix diff-source reconcile.json --vault vault            # what changed, nothing written
mosaix diff-source reconcile.json --vault vault --apply    # write it, keeping each changed note as it was
```

The diff names each change: a new conflict, a conflict the sources no longer have, a decision a
source now contradicts, a new record, a record that is gone. A note whose record is gone is kept
and entered in the ledger.
