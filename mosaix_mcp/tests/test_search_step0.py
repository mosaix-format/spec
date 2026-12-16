"""#33, search step 0: a note named in the question (title, id, code) comes first."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp.resolve import codes_in  # noqa: E402
from mosaix_mcp.vault import VaultIndex  # noqa: E402

ID_A = "01JABCDEFGHJKMNPQRSTVWXYZ0"


def _note(root, rel, title, summary, body="", extra=""):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntitle: {title}\ntype: note\nsummary: {summary}\n{extra}---\n\n{body}\n", encoding="utf-8")


@pytest.fixture
def index(tmp_path):
    _note(tmp_path, "Valve.md", "Valve", "Generic valve family, many products and many valve notes.",
          body="valve valve valve valve")
    _note(tmp_path, "Valve price 2026.md", "Valve price 2026", "The 2026 price list for the valve range.",
          extra=f"id: {ID_A}\n")
    _note(tmp_path, "Hose X.md", "Hose X", "A hose whose product code sits in the keywords only.",
          extra="keywords: [hose, AB-1234/5]\n")
    _note(tmp_path, "Order.md", "Order 77", "An order that mentions a code in the body only.",
          body="Shipped item AB-1234/5 and AB-1234/55.")
    _note(tmp_path, "Old.md", "Valve price 2025", "Retired price list, kept as history only.",
          extra="status: superseded\n")
    return VaultIndex(tmp_path)


def test_title_in_question_comes_first_longest_wins(index):
    hits = index.search("what is the valve price 2026 for retail?")
    assert hits[0]["path"] == "Valve price 2026.md" and hits[0]["match"] == "title"
    assert hits[1]["path"] == "Valve.md" and hits[1]["match"] == "title"


def test_id_in_question(index):
    hits = index.search(f"tell me about {ID_A.lower()}")
    assert hits[0] == {**hits[0], "path": "Valve price 2026.md", "match": "id"}


def test_code_matches_whole_token_metadata_before_body(index):
    hits = index.search("stock for AB-1234/5?")
    assert [(h["path"], h["match"]) for h in hits[:2]] == [("Hose X.md", "code"), ("Order.md", "code")]
    assert not any(h["path"] == "Order.md" for h in index.search("AB-1234/555"))


def test_superseded_stays_out_unless_asked(index):
    assert all(h["path"] != "Old.md" for h in index.search("valve price 2025"))
    assert index.search("valve price 2025", include_superseded=True)[0]["path"] == "Old.md"


def test_field_search_and_plain_queries_unchanged(index):
    assert all("match" not in h for h in index.search("valve", field="body"))
    assert all("match" not in h for h in index.search("price list"))


def test_short_titles_need_the_whole_question(tmp_path):
    _note(tmp_path, "Q1.md", "Q1", "The first quarter review with numbers and plans.")
    idx = VaultIndex(tmp_path)
    assert idx.search("Q1")[0]["match"] == "title"
    assert all("match" not in h for h in idx.search("q1 numbers"))


def test_codes_in():
    assert codes_in("price of AB-1234/5, and PN.778-2 please") == ["AB-1234/5", "PN.778-2"]
    assert codes_in("plain words, 2026 and e-mail") == []
