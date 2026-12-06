"""Dossiers (§6.1) and version handling (2.0), through the library."""
from pathlib import Path

from mosaix import parse_note, validate_note, validate_vault

CORPUS = Path(__file__).parent.parent.parent / "tests" / "conformance" / "edge-cases"


def codes(issues):
    return {i.code for i in issues}


def test_dossier_broken_vault():
    r = validate_vault(CORPUS / "dossier_broken")
    assert {"E016", "E017"} <= codes(r.errors)
    assert {"W010", "W011"} <= codes(r.warnings)


def test_dossier_valid_vault():
    r = validate_vault(CORPUS / "dossier_valid")
    assert r.conformant and not r.warnings


def test_v2_broken_all_codes():
    r = validate_vault(CORPUS / "v2_broken")
    assert r.target == "2.0"
    assert codes(r.errors) == {"E018", "E019", "E020", "E021", "E022", "E023", "E024"}
    assert codes(r.warnings) == {"W012", "W014"}


def test_v1_declared_keeps_1x_verdict():
    r = validate_vault(CORPUS / "v1_declared_broken")
    assert r.target == "1.x" and r.declared == "1.3"
    assert r.conformant
    assert r.would_fail_2_0 == 7
    assert "I004" in codes(r.info)
    r2 = validate_vault(CORPUS / "v1_declared_broken", target="2.0")
    assert not r2.conformant


def test_validate_note_dossier_and_optional_keys():
    r = validate_note(parse_note(CORPUS / "v2_broken" / "_dossier" / "topic" / "Dossier.md"))
    assert "W012" in codes(r.warnings)
    r = validate_note(parse_note(CORPUS / "v2_broken" / "Question.md"))
    assert codes(r.errors) == {"E021"}
    r = validate_note(parse_note(CORPUS / "v2_broken" / "NoId.md"), target="1.3")
    assert codes(r.warnings) == {"W003"} and r.conformant
