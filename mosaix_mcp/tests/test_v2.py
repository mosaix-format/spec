"""2.0: check runs the reference checker; write_note gives ids; update_dossier versions a dossier (R7)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from mosaix_mcp.vault import VaultIndex, parse_frontmatter  # noqa: E402

EDGE = ROOT / "tests" / "conformance" / "edge-cases"


def test_server_has_no_copy_of_the_checker():
    """#30: the server imports the checker from the library; it keeps no copy of its own."""
    assert not (ROOT / "mosaix_mcp" / "_audit.py").exists()


def test_check_uses_declared_version(tmp_path):
    v = VaultIndex(EDGE / "v1_declared_broken")
    r = v.check()
    assert r["target"] == "1.x" and r["conformant"] and r["would_fail_2_0"] == 7
    r2 = v.check(target="2.0")
    assert {e["id"] for e in r2["errors"]} == {"E018", "E019", "E020", "E021", "E022", "E023", "E024"}
    one = v.check("Question.md", target="2.0")
    assert [e["id"] for e in one["errors"]] == ["E021"]


def test_update_dossier_versions_and_recomputes(tmp_path):
    vault = tmp_path / "v"
    shutil.copytree(EDGE / "v2_clean", vault)
    v = VaultIndex(vault)
    before = parse_frontmatter((vault / "_dossier/topic/Dossier.md").read_text())[0]
    r = v.update_dossier("Dossier", add=["Current"], exclude=["Question"])
    assert r["superseded"] and r["fragments"] == ["Plain", "Current"]
    fm, _ = parse_frontmatter((vault / "_dossier/topic/Dossier.md").read_text())
    assert fm["id"] == before["id"]                       # same id across versions
    assert fm["excluded"] == ["Question"] and fm["links"] == ["Plain", "Current"]
    assert isinstance(fm["dossier"], dict) and fm["dossier"]["basis"] == "owner"
    old, _ = parse_frontmatter((vault / r["superseded"]).read_text())
    assert old["status"] == "superseded" and old["id"] == before["id"]
    assert [d["path"] for d in VaultIndex(vault).list_dossiers()] == ["_dossier/topic/Dossier.md"]
    # still conformant under 2.0, superseded copy included
    assert VaultIndex(vault).check()["conformant"], VaultIndex(vault).check()["errors"]


def test_write_note_gives_an_id(tmp_path):
    vault = tmp_path / "v"
    shutil.copytree(EDGE / "v2_clean", vault)
    v = VaultIndex(vault)
    fm = parse_frontmatter((vault / "Plain.md").read_text())[0]
    old_id = fm.pop("id")
    v.write_note("Plain.md", fm, "\n# Plain\n")
    assert parse_frontmatter((vault / "Plain.md").read_text())[0]["id"] == old_id
