"""Unit tests that need no private data: python -m pytest bench/retrieval/tests"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from anonymize_questions import leak_terms, leaks  # noqa: E402
from score_retrieval import hit_at, hit_target, ndcg_at, score  # noqa: E402


def test_hit_at_3_needs_a_note_that_answers():
    grades = {"a": 1, "b": 2, "c": 0}
    assert hit_at(["a", "b", "x"], grades)
    assert not hit_at(["a", "c", "x", "b"], grades)        # the answer is fourth
    assert not hit_at(["x", "y", "z"], grades)              # unjudged counts as 0


def test_ndcg_is_one_for_the_ideal_order_and_lower_otherwise():
    grades = {"a": 2, "b": 1, "c": 0}
    assert abs(ndcg_at(["a", "b", "c"], grades) - 1.0) < 1e-9
    assert ndcg_at(["b", "a", "c"], grades) < 1.0
    assert ndcg_at(["x"], {}) == 0.0


def test_hand_targets_match_names_or_paths():
    assert hit_target(["notes/family/Steam Hose 340.md"], ["steam hose"])
    assert hit_target(["notes/chapter/Steam.md"], ["chapter/steam.md"])
    assert not hit_target(["notes/chapter/Steam.md"], ["family/steam"])


def test_score_aggregates_per_set_and_counts_unjudged():
    questions = {"0": {"set": "product"}, "1": {"set": "product"}, "2": {"set": "overview"}}
    labels = {"0": {"a": 2}, "1": {"b": 1}, "2": {"c": 2}}
    rankings = {"m": {"0": ["a", "x", "y"], "1": ["b", "z", "w"], "2": ["q", "r", "c"]}}
    out = score(questions, rankings, labels, {"0": ["a"], "1": ["nothing"], "2": ["c"]})["m"]
    assert out["product"]["hit3"] == 1 and out["product"]["questions"] == 2
    assert out["product"]["unjudged_top3"] == 4
    assert out["overview"]["hit3_rate"] == 1.0 and out["overview"]["hit3_targets"] == 1
    assert out["all"]["hit3"] == 2 and out["all"]["hit3_targets"] == 2


def test_leak_check_fails_on_brand_code_email_and_url():
    terms = leak_terms({"brands": {"acmeflex": "zorblink"}, "leak_terms": ["acme ?cloud"]})
    originals = {"777zz"}
    assert leaks({"ok": "zorblink steam hose ISO 6134"}, originals, terms) == []
    at, web = "@", "ww" + "w."                              # built here, so this file passes the check
    found = leaks({"brand": "Acmeflex hose", "system": "from ACME cloud", "code": "the 777ZZ hose",
                   "mail": f"write to a{at}b.example", "url": f"see {web}example.com"}, originals, terms)
    assert {f.split(":")[0] for f in found} == {"brand", "system", "code", "mail", "url"}


def test_published_files_hold_aggregates_only():
    data = HERE.parent / "data"
    results = json.loads((data / "results.json").read_text(encoding="utf-8"))
    assert set(results) == {"run", "metrics"}
    for per_set in results["metrics"].values():
        assert set(per_set) == {"product", "overview", "all"}
        assert per_set["product"]["questions"] == 40 and per_set["overview"]["questions"] == 16
    questions = json.loads((data / "questions.json").read_text(encoding="utf-8"))
    assert len(questions) == 56
    assert all(set(q) == {"set", "text_it", "text_en"} for q in questions.values())
    assert ".md" not in json.dumps(results)                 # no note paths
