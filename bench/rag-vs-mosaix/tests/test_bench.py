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


def test_joined_store_puts_both_sources_on_one_item(tmp_path):
    """The control arm: each ERP item joined with its catalogue row by family and size."""
    import json
    from joined import _size_key, joined_chunks
    assert _size_key("-20 (1 1/4 in, DN 31)") == "-20" and _size_key('5/8"') == _size_key("5/8 in (ID 16 mm)")
    raw = tmp_path / "raw"
    (raw / "erp_api" / "family").mkdir(parents=True)
    (raw / "erp_api" / "item").mkdir(parents=True)
    (raw / "erp_api" / "family" / "00001.json").write_text(json.dumps(
        {"kind": "family", "name": "Arvelo 4SH", "fields": {"code": "AV4SH"}}), encoding="utf-8")
    (raw / "erp_api" / "item" / "00001.json").write_text(json.dumps(
        {"kind": "item", "name": "AV4SH-20", "ref": "erp-api/item/Q9", "fields": {
            "code": "Q9", "family": "AV4SH", "size": "-20 (1 1/4 in, DN 31)"},
         "attributes": {"Weight (kg/m)": "3.78", "Max temperature (°C)": "121"}}), encoding="utf-8")
    (raw / "catalogue-2022.md").write_text(
        "# Arvelo 4SH\n\nStandards: EN 856. Temperature range: -40 °C to +121 °C.\n\n"
        "| Size | Inch | W.P. (bar) | Weight (kg/m) |\n|---|---|---|---|\n| -20 | 1 1/4 | 325 | 4.07 |\n",
        encoding="utf-8")
    chunks, stats = joined_chunks(tmp_path)
    item = next(c for c in chunks if c["id"].startswith("joined/"))
    assert stats["joined"] == 1
    assert "Weight (kg/m): ERP API 3.78; catalogue 2022 4.07" in item["text"]
    assert "Working pressure (bar): catalogue 2022 325" in item["text"]
    assert "Max temperature (°C): ERP API 121; catalogue 2022 121" in item["text"]
    assert any(c["source"] == "catalogue 2022" for c in chunks)
