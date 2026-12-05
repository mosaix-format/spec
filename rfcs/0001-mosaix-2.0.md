# RFC 0001 — Mosaix Format 2.0

- **Status:** draft, open for discussion (GOVERNANCE §2)
- **Author:** Andrea Fiorino
- **Opened:** 2026-12-05
- **Target:** Mosaix Format 2.0.0 (MAJOR)
- **Base:** 1.3.1

## Summary

2.0 turns the promises 1.x made as warnings into rules, and gives the checker a way to keep validating 1.x vaults. It adds no new concept. Every change below is either already announced in 1.x (`id`), already implemented as a warning, or a gap in the checker that lets a vault look conformant while its references are ambiguous.

The six changes, in order of weight:

| # | Change | 1.x | 2.0 |
|---|---|---|---|
| 1 | `id` required and a valid ULID | W003, W004 | **E018**, **E019** |
| 2 | `id` unique across the vault | not checked | **E020** |
| 3 | `question`, `origin`, `as_of` validated when present | not checked | **E021**, **E022**, **E023** |
| 4 | a declared relation vocabulary is closed | W002 | **E024** |
| 5 | `dossier.origin` renamed `dossier.basis` | — | old name accepted, **W012** |
| 6 | the checker validates against the version the vault declares | always latest | `mosaix:` in the meta note |

Plus the tooling that makes the jump cheap: `mosaix_migrate.py --to 2.0` (§7).

## 1. `id` required

**Problem.** Since 1.1 every link can resolve by `id`, and §3.1 says ids are what survives renames. A vault where some notes have no `id` cannot rely on that: half its references survive a rename and half do not. GOVERNANCE §4 has announced this change since 1.1.

**Proposal.** §3.1: `id` moves from "warning until v2.0" to required. §10: "`id` present and a valid ULID on every note outside `_inbox/`, `_private/` and declared payload folders" becomes an error row. Missing → E018, invalid → E019. W003 and W004 are retired in 2.0 mode and kept in 1.x mode (§6).

**Backward compatibility.** Breaking: a 1.x vault with notes lacking `id` becomes non-conformant under 2.0. Mitigated by §6 (a vault declaring `mosaix: "1.3"` keeps its 1.x verdict) and §7 (migration adds the ids).

## 2. `id` unique

**Problem.** Today two notes may carry the same `id`. The checker builds its id index by overwriting, so an id link silently resolves to whichever note was read last. Measured on the Mnemora vault (71 notes, written by tools): 1 duplicated id. A copied note keeps its id; nothing catches it.

**Proposal.** §3.1: "`id` MUST be unique within the vault." New error **E020** `{rel}: id {ulid} also used by {other}`, reported once per extra note. In 1.x mode it is reported as warning **W013**, because it is new.

**Backward compatibility.** Breaking only for vaults that already have an ambiguity the format never allowed in spirit.

## 3. Optional keys validated when present

**Problem.** 1.2 defined `question` (MUST end with `?`), `origin` (`human` · `distilled` · `observed`) and `as_of` (`YYYY-MM-DD`), and said "not validated by the checker". A value outside the definition is therefore conformant, which makes the definition advisory. The Mnemora vault has one `as_of` that is not a date.

**Proposal.** Keys stay optional. When present:
- `question` not ending with `?` → **E021**
- note-level `origin` outside the three values (after aliases) → **E022**
- `as_of` not `YYYY-MM-DD` → **E023**

`updated` keeps its current treatment: only its presence is checked. Validating its format would break more vaults than it helps (open question Q2).

**Backward compatibility.** Breaking only for notes whose value already violates the 1.2 text.

## 4. Declared relation vocabulary is closed

**Problem.** §5.4 calls `relation_types` a "closed relation vocabulary", but a relation outside it is only a warning. A vault that declares a vocabulary wants it enforced; one that declares none is unaffected.

**Proposal.** When the meta note declares `relation_types` or `relation_vocabulary`, a relation whose `type` is not in it is an error **E024** (was W002). Declaring a vocabulary stays optional: a mandatory vocabulary for every vault, listed as "under discussion" since 1.0, is **rejected** here. It would make a two-note vault write a schema before its first relation.

The `from`/`to` constraints of `relation_vocabulary` stay a MAY-warning.

## 5. `dossier.origin` → `dossier.basis`

**Problem.** `origin` means "who wrote this note" at the top level (`human` · `distilled` · `observed`) and "how this dossier was made" inside `dossier` (`document` · `model` · `owner`). Same key, two vocabularies. 1.3.1 documented the difference; 2.0 removes it.

**Proposal.** The canonical key inside the `dossier` map becomes `basis`. `origin` (and the Italian `origine`) inside `dossier` stay accepted as aliases and report **W012** `dossier key origin is deprecated, use basis`. Removal of the alias is a 3.0 question. W011 becomes `dossier basis {value} not one of document, model, owner`.

**Backward compatibility.** Not breaking: old dossiers stay conformant, with a warning. Tools writing dossiers (vault-mcp) should switch to `basis`.

Open question Q1: the name. `basis` says "what the selection rests on". Alternatives: `made_by`, `provenance`.

## 6. Version-aware checking

**Problem.** GOVERNANCE §3 promises that the checker at version N validates vaults conformant to N−1 with at most warnings, and §5 says the checker validates against the declared version. The checker does neither: it always applies its own version. Without this, releasing 2.0 makes every 1.x vault fail in CI the day the Action is bumped.

**Proposal.**
- The checker reads `mosaix:` from the meta note.
  - `"1"`, `"1.x"`, `"1.x.y"` → **1.x mode**: every 2.0 error that 1.x did not have (E018–E024) is reported as its 1.x warning (W003, W004, W013, W002) or not at all (E021–E023 become info I004). The report adds one line: `vault declares 1.3: N findings would be errors under 2.0`.
  - `"2"`, `"2.x"`, absent → **2.0 mode**.
- `--target=1.3|2.0` overrides the declaration.
- JSON output gains `"target": "1.3"` and `"would_fail_2_0": N`.
- The per-note `mosaix_version` of GOVERNANCE §5 is dropped: a vault has one version, declared once. GOVERNANCE §5 is amended accordingly.

**Backward compatibility.** This is what makes 2.0 safe to ship: a vault that declares its version keeps its verdict until it chooses to move.

## 7. Migration: `mosaix_migrate.py --to 2.0`

Dry-run by default; `--apply` writes. Body never touched (§3.1).

1. Generate a ULID for every note without `id` (already done by the 1.x migrator; reused).
2. For each duplicated `id`, keep it on the note with the oldest `updated` and give the others new ULIDs; list every `links` entry that pointed to the old id so a person decides (no automatic rewrite: R8).
3. Rename `origin` → `basis` inside `dossier` maps.
4. Report, not fix, the E021–E024 findings: they need a human choice.
5. Set `mosaix: "2.0"` in the meta note only when the dry run shows zero errors.

## 8. What is not in 2.0

- MCP server dossier writes (`update_dossier`, refresh of `members`): tooling, can ship in any 2.x.
- Obsidian plugin and the PyPI library: follow the spec, released separately. Release criterion below.
- New note types, new CORE keys: none.

## 9. Impact checklist (GOVERNANCE §2)

| Area | Change |
|---|---|
| Spec | new `Mosaix-Format-v2.0.en.md` / `.it.md`: §3.1, §5.4, §6.1, §10, §11; 1.3 files kept |
| `spec.yaml` | version 2.0.0; E018–E024, W012, W013, I004; `future_severity` fields resolved |
| Checker | modes (§6), new codes, `basis` alias, unique-id index |
| Skills | `mosaix-audit`, `mosaix-enrich`, `mosaix-compose`: `basis`, required `id`, closed vocabulary |
| Corpus | per new code one failing and one passing case; a 1.3-declared vault that passes in 1.x mode and fails in 2.0 mode; dossier with `origin` (W012) |
| Migrator | `--to 2.0` (§7) |
| GOVERNANCE | §5 amended (§6) |
| Site | `spec.html`, error table, badge text "Mosaix 2.0 conformant" |

## 10. Release criteria

2.0.0 ships when all hold:
1. The full corpus passes, including the new 1.x-mode cases.
2. Both example vaults pass in 2.0 mode with zero warnings.
3. `mosaix_migrate.py --to 2.0` brings the Mnemora vault and at least one other production vault to zero errors, with the human decisions listed and taken.
4. The GitHub Action at `@v2.0.0` keeps 1.3-declared vaults green.

## 11. Open questions

- **Q1.** Name for `dossier.origin`: `basis`, `made_by` or `provenance`?
- **Q2.** Validate the format of `updated` too (error, or warning only)?
- **Q3.** Keep the 30-day discussion window of GOVERNANCE §2 (earliest decision 2027-01-04), or shorten it while the format has no outside users?

## Appendix — measured on existing vaults (checker 1.3.1)

| Vault | Notes | Missing `id` | Duplicate `id` | Bad `as_of` |
|---|---|---|---|---|
| example-vault | 48 | 0 | 0 | 0 |
| example-vault-bakery | 26 | 0 | 0 | 0 |
| Mnemora (slim_cli-vault/mnemora) | 71 | 1 | 1 | 1 |
