"""#33: the checker's lite profile keeps as errors only frontmatter, id and unresolved links."""
import shutil
import subprocess
import sys
from pathlib import Path

from mosaix import validate_vault
from mosaix import _audit

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "example-vault" / "vault"


def _vault(tmp_path):
    dst = tmp_path / "v"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns(".mosaix"))
    return dst


def _add(root, name, fm, body="\n"):
    (root / name).write_text("---\n" + fm + "---\n" + body, encoding="utf-8")


def test_full_vault_is_the_same_under_both_profiles(tmp_path):
    v = _vault(tmp_path)
    full, lite = validate_vault(v), validate_vault(v, profile="lite")
    assert full.conformant and lite.conformant and lite.demoted == 0
    assert len(full.warnings) == len(lite.warnings)


def test_lite_demotes_style_errors_and_keeps_identity_and_links(tmp_path):
    v = _vault(tmp_path)
    _add(v, "Short.md", "title: Short\ntype: note\nid: 01JZZZZZZZZZZZZZZZZZZZZZZZ\nsummary: too short\n"
         "keywords: [a]\n", "\nSee [[Home]].\n")
    _add(v, "Broken.md", "title: Broken\ntype: note\nid: 01JZZZZZZZZZZZZZZZZZZZZZZY\nsummary: x\n",
         "\nSee [[Nowhere]] and [[Short]].\n")
    _add(v, "No id.md", "title: No id\ntype: note\n", "\n[[Broken]]\n")
    full = validate_vault(v)
    lite = validate_vault(v, profile="lite")
    codes = lambda issues: sorted({(i.code, i.path) for i in issues})  # noqa: E731
    assert {"E003", "E004"} <= {i.code for i in full.errors}
    assert codes(lite.errors) == [("E006", "Broken.md"), ("E018", "No id.md")]
    assert lite.demoted == len(full.errors) - len(lite.errors)
    assert {i.code for i in lite.warnings} >= {"E003", "E004"}
    assert not lite.conformant


def test_bad_profile_is_refused():
    try:
        _audit.apply_profile({"errors": []}, "huge")
    except ValueError as exc:
        assert "huge" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_cli_profile(tmp_path):
    v = _vault(tmp_path)
    _add(v, "Short.md", "title: Short\ntype: note\nid: 01JZZZZZZZZZZZZZZZZZZZZZZZ\nsummary: too short\n",
         "\n[[Home]]\n")
    env = {**__import__("os").environ, "PYTHONPATH": str(ROOT / "mosaix-py" / "src")}
    full = subprocess.run([sys.executable, "-m", "mosaix.cli", "check", str(v)], capture_output=True, text=True, env=env)
    lite = subprocess.run([sys.executable, "-m", "mosaix.cli", "check", str(v), "--profile", "lite"],
                          capture_output=True, text=True, env=env)
    assert full.returncode == 1 and lite.returncode == 2
    assert "lite profile" in lite.stdout
    ref = subprocess.run([sys.executable, str(ROOT / "audit_reference.py"), str(v), "--profile=lite"],
                         capture_output=True, text=True)
    assert ref.returncode == 2 and "lite profile" in ref.stdout


def test_migrate_lite_adds_only_frontmatter_id_and_rev(tmp_path):
    v = _vault(tmp_path)
    (v / "Plain.md").write_bytes("\ufeffJust text, no frontmatter.\r\n[[Home]]\r\n".encode("utf-8"))
    (v / "Crlf.md").write_bytes(b"---\r\ntitle: Crlf\r\ntype: note\r\nzeta: 1\r\nalpha: 2\r\n---\r\n\r\nBody [[Home]]\r\n")
    (v / "Dup.md").write_text("---\ntitle: Dup\nid: 01JVKE4X2P8RNMKQF3GHDBC90T\n---\n\n[[Home]]\n", encoding="utf-8")
    home_id = "01JVKE4X2P8RNMKQF3GHDBC90T"
    home = (v / "Home.md").read_text(encoding="utf-8")
    if home_id not in home:   # make the duplicate real whatever Home's id is
        import re
        hid = re.search(r"^id: (\S+)", home, re.M).group(1)
        (v / "Dup.md").write_text(f"---\ntitle: Dup\nid: {hid}\n---\n\n[[Home]]\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in v.rglob("*.md")}
    root = ROOT
    env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}
    dry = subprocess.run([sys.executable, str(root / "mosaix_migrate.py"), str(v), "--lite"],
                         capture_output=True, text=True, encoding="utf-8", env=env)
    assert dry.returncode == 0 and "[DRY RUN]" in dry.stdout
    assert {p: p.read_bytes() for p in v.rglob("*.md")} == before
    out = subprocess.run([sys.executable, str(root / "mosaix_migrate.py"), str(v), "--lite", "--apply"],
                         capture_output=True, text=True, encoding="utf-8", env=env).stdout
    assert "Applied: 3 note(s)" in out and "give one of them a new id" in out
    plain = (v / "Plain.md").read_bytes()
    assert plain.startswith(b"---\r\ntitle: Plain\r\nid: ")   # the BOM goes: the checker needs --- first
    assert plain.endswith("---\r\nJust text, no frontmatter.\r\n[[Home]]\r\n".encode("utf-8"))
    crlf = (v / "Crlf.md").read_bytes().decode("utf-8")
    assert crlf.startswith("---\r\ntitle: Crlf\r\nid: ")
    assert "\r\nzeta: 1\r\nalpha: 2\r\nrev: " in crlf and crlf.endswith("\r\n---\r\n\r\nBody [[Home]]\r\n")
    assert "\n" not in crlf.replace("\r\n", "")
    dup = (v / "Dup.md").read_text(encoding="utf-8")
    assert dup.count("id: ") == 1 and "rev: " in dup
    untouched = [p for p in before if p.name not in ("Plain.md", "Crlf.md", "Dup.md")]
    assert all(p.read_bytes() == before[p] for p in untouched)
    lite = validate_vault(v, profile="lite")
    assert [i.code for i in lite.errors] == ["E020"] * len(lite.errors) and lite.errors
