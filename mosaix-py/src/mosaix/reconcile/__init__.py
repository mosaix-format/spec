"""Reconcile tabular sources into one record per entity, keeping what they disagree on.

    from mosaix.reconcile import load_mapping, plan
    p = plan(load_mapping("reconcile.json"))     # pure: reads the sources, writes nothing
    print(p.summary())
    p.report()                                   # counts, conflicts, decisions, join problems
    apply(p, vault="vault/")                     # notes, ledger entries, checker; all files or none

Tables only (CSV, JSON records, Markdown tables). Nothing is extracted from prose by a model, and
nothing is matched by similarity: a join the key does not decide is reported, never guessed.
The rules come from the owner's slim-synth reconciliation; see `plan.py`.
"""
from .decide import Decision, ResolveError, read_decisions, resolve
from .diff import apply_diff, diff
from .write import apply, render
from .mapping import Entity, Mapping, MappingError, Source, load_mapping, parse_mapping
from .plan import Group, Plan, Problem, Record, Row, normalise, plan, read_source
from .values import decimals, differs, header_key, num, number, unit_of, unitless

__all__ = ["load_mapping", "parse_mapping", "plan", "apply", "render", "Mapping", "MappingError", "Source", "Entity",
           "Plan", "Record", "Problem", "Group", "Row", "read_source", "normalise",
           "differs", "decimals", "num", "number", "header_key", "unit_of", "unitless"]
