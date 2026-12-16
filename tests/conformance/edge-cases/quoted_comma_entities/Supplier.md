---
id: 01QC0000000000000000000004
title: Supplier
updated: 2026-12-10
tags: [navigation]
summary: "Note whose entities have names with a comma inside quotes, in both double and single quotes and in both flow and block lists. A parser that splits on that comma reads a wrong name; a correct one reads Acme, Inc. as one value."
keywords: [supplier, quoted, comma, entity, parser, conformance]
entities:
  - {name: "Acme, Inc.", type: company}
  - {type: company, name: 'Rossi, Bianchi & C. S.p.A.'}
  - {name: "Smith, John", type: person}
rev: 000000000000
status: sourced
---

# Supplier

Acme, Inc. supplies the parts; the contact is John Smith.
