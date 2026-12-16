"""Issue #29: a comma inside a quoted value of an inline map or list is part of the value."""
from pathlib import Path

import pytest

from mosaix import _audit
from mosaix._yaml import parse_frontmatter

CASE = (Path(__file__).parent.parent.parent / "tests" / "conformance" / "edge-cases"
        / "quoted_comma_entities")


@pytest.mark.parametrize("text, expected", [
    ('---\nentities: [{name: "X, Y", type: company}]\n---\nb',
     [{"name": "X, Y", "type": "company"}]),
    ("---\nentities:\n  - {type: company, name: 'Acme, Inc.'}\n---\nb",
     [{"type": "company", "name": "Acme, Inc."}]),
    ('---\nkeywords: ["a, b", c]\n---\nb', ["a, b", "c"]),
    ('---\nentities: [{name: X, type: company}, {name: "Y, Z", type: person}]\n---\nb',
     [{"name": "X", "type": "company"}, {"name": "Y, Z", "type": "person"}]),
])
def test_quoted_comma_is_one_value(text, expected):
    fm, _ = parse_frontmatter(text)
    assert list(fm.values())[0] == expected


def test_apostrophe_inside_a_plain_value_is_not_a_quote():
    fm, _ = parse_frontmatter("---\nentities: [{name: Dell'Orto, type: company}, {name: B, type: person}]\n---\nb")
    assert fm["entities"] == [{"name": "Dell'Orto", "type": "company"}, {"name": "B", "type": "person"}]


@pytest.mark.skipif(not CASE.exists(), reason="outside the spec repository")
@pytest.mark.parametrize("note", sorted(CASE.rglob("*.md")) if CASE.exists() else [],
                         ids=lambda p: p.name)
def test_library_reads_entities_like_the_checker(note):
    text = note.read_text(encoding="utf-8")
    lib, _ = parse_frontmatter(text)
    ref, _ = _audit.parse_frontmatter(text)
    assert lib["entities"] == ref["entities"]
    assert all("," not in e["name"] or not e["name"].startswith(("\"", "'")) for e in lib["entities"])
