# Query corpus (RFC 0002)

`cases.json` pairs a vault and a query with the exact set of notes it must return. It tests the
filter **semantics**, so any implementation (scan, SQLite index, another language) must pass it.

`vault/` is a small fixture written for the corpus. It is **deliberately not conformant**: it mixes
Italian aliases, a superseded copy that keeps its id, a non-date `as_of` and placeholder `rev`
values, because queries must work on the vaults people actually have.

Run: `python -m pytest mosaix-py/tests/test_query.py`.

## The index is a cache (§4.1)

`mosaix-py/tests/test_index_rebuild.py` checks the promise that the index can be deleted at any time.
On this vault and on the two example vaults it compares every query surface (the cases above, rows
with `order_by`, triples, entities, neighbours, dossier members, search ranking, SQL) with the index,
without it, and after `.mosaix/` is deleted and rebuilt. It also edits, adds, deletes and renames
notes, refreshes the index, and checks that the refreshed index holds exactly what a fresh rebuild
holds. Another implementation with a cache can run the same comparison.

Run: `python -m pytest mosaix-py/tests/test_index_rebuild.py`.
