"""Unit tests that need no private data: python -m pytest bench/rag-vs-mosaix/tests"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import parse_answer  # noqa: E402
from anonymize import Anonymizer  # noqa: E402
from rag import split_text  # noqa: E402
from score import same, score_answer  # noqa: E402


def test_anonymizer_is_consistent_and_keeps_standards():
    a = Anonymizer("a-test-salt-123", {"brands": {"acmeflex": "zorblink"}, "extra_codes": ["ac"]})
    a.add_code("ih-777zz dn038x052 ac")
    a.add_code("1234567")
    t1 = a.text("Acmeflex 777ZZ hose DN038x052, ISO 6134, item 1234567, see www.example.com")
    t2 = a.text("the 777zz family")
    assert t1.startswith("Zorblink")
    assert "777zz" not in t1.lower() and "1234567" not in t1
    assert "ISO 6134" in t1 and "DN038x052" in t1 and "[url]" in t1
    code = t2.split()[1]
    assert code.upper() in t1                       # same pseudonym in both texts, case kept


def test_precision_rule_in_scoring():
    assert same("1,580", "1.58") and not same("1,580", "1.53")
    assert same("6", "6.0")


def test_score_conflict_outcomes():
    q = {"id": "q1", "kind": "C", "gold": {"ERP": "1.53", "catalogue 2022": "1,580"}}
    both = {"answer": {"values": [{"value": "1.53", "source": "ERP API", "ref": "x"},
                                  {"value": "1,58", "source": "catalogue 2022", "ref": "y"}], "conflict": True},
            "usage": {"input_tokens": 1, "output_tokens": 1}}
    one = {"answer": {"values": [{"value": "1.53", "source": "ERP API", "ref": "x"}], "conflict": False},
           "usage": {"input_tokens": 1, "output_tokens": 1}}
    assert score_answer(q, both)["outcome"] == "surfaced" and score_answer(q, both)["traceable"]
    assert score_answer(q, one)["outcome"] == "hidden"


def test_parse_answer_takes_last_json():
    text = 'I found {"a": 1} and then\n{"values": [{"value": "2"}], "conflict": false}'
    assert parse_answer(text)["values"][0]["value"] == "2"


def test_splitter_bounds():
    text = "\n\n".join("para %d " % i + "x" * 400 for i in range(20))
    chunks = split_text(text, 1500, 200)
    assert all(len(c) <= 1500 for c in chunks) and len(chunks) >= 5


def test_public_synthetic_corpus_small_scale(tmp_path):
    """The public generator + the real build: gold set == injected disagreements, no leak, valid vault."""
    import json
    import os
    import subprocess

    here = Path(__file__).resolve().parent.parent
    src, out = tmp_path / "source", tmp_path / "corpus"
    subprocess.run([sys.executable, str(here / "corpus-public" / "generate.py"), "--out", str(src),
                    "--scale", "0.3"], check=True, capture_output=True)
    res = subprocess.run([sys.executable, "build_corpus.py", "--vault", str(src), "--out", str(out)], cwd=here,
                         env={**os.environ, "MOSAIX_BENCH_PRIVATE": str(here / "corpus-public" / "config.json")},
                         check=True, capture_output=True, text=True)
    manifest = json.loads(res.stdout)
    assert manifest["conflicts"] > 0 and manifest["agreements"] > 0
    assert not manifest["leaks"]["contact_hits"]
    sys.path.insert(0, str(here / "corpus-public"))
    from build_public import check_gold
    assert check_gold(src, out) == []
