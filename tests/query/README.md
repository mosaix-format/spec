# Query corpus (RFC 0002)

`cases.json` pairs a vault and a query with the exact set of notes it must return. It tests the
filter **semantics**, so any implementation (scan, SQLite index, another language) must pass it.

`vault/` is a small fixture written for the corpus. It is **deliberately not conformant**: it mixes
Italian aliases, a superseded copy that keeps its id, a non-date `as_of` and placeholder `rev`
values, because queries must work on the vaults people actually have.

Run: `python -m pytest mosaix-py/tests/test_query.py`.
