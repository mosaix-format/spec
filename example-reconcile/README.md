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
