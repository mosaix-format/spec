"""The synthetic corpus (synthetic_corpus.py): deterministic, gold known by construction, a conformant
vault, and the whole dry-run pipeline running on it unchanged. No model, no network.

python -m pytest bench/rag-vs-mosaix/tests
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

from build_corpus import differs  # noqa: E402
from synthetic_corpus import ERP_KEY, CAT_KEY, generate  # noqa: E402

SMALL = dict(families=14, conflict_rows=14, rerated_pressure=1, rerated_temp=1, precision_rows=6)


def run(*args, cwd=HERE):
    return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    out = tmp_path_factory.mktemp("synth") / "corpus"
    manifest = generate(out, seed=7, **SMALL)
    return out, manifest


def test_same_seed_same_hashes(small, tmp_path):
    out, m1 = small
    m2 = generate(tmp_path / "again", seed=7, **SMALL)
    assert m1["sha256"] == m2["sha256"] and m1["vault_sha256"] == m2["vault_sha256"]
    assert (out / "corpus.json").read_bytes() == (tmp_path / "again" / "corpus.json").read_bytes()
    m3 = generate(tmp_path / "other", seed=8, **SMALL)
    assert m3["vault_sha256"] != m1["vault_sha256"]


def test_layout_is_the_private_corpus_layout(small):
    out, m = small
    assert (out / "raw" / "catalogue-2022.md").is_file()
    kinds = {p.name for p in (out / "raw" / "erp_api").iterdir()}
    assert kinds == {"item", "family", "norm", "chapter", "application"}
    assert (out / "vault" / "notes" / "item").is_dir() and (out / "vault" / "catalogue_pdf").is_dir()
    assert not (out / "_private").exists()
    assert m["company_pages_dropped"] == 2 and m["erp_records"] == sum(m["synthetic"]["erp_records_by_kind"].values())
    assert not any(m["leaks"].values())


def test_gold_is_known_by_construction(small):
    out, m = small
    conflicts = jsonl(out / "gold" / "conflicts.jsonl")
    agreements = jsonl(out / "gold" / "agreements.jsonl")
    s = m["synthetic"]
    assert s["gold_matches_planted"] and s["conflicts"] == len(conflicts) == m["conflicts"] > 0
    assert s["agreements"] == len(agreements) > 0 and s["precision_only"] > 0
    catalogue = (out / "raw" / "catalogue-2022.md").read_text(encoding="utf-8")
    for c in conflicts:
        erp, cat = c["values"][ERP_KEY], c["values"][CAT_KEY]
        assert differs(erp, cat)                                   # never a rounding difference
        assert cat in catalogue
    conflict_notes = {c["note"] for c in conflicts}
    assert not conflict_notes & {a["note"] for a in agreements}   # controls come from items that agree
    # the questions need items with a unique name on both sides
    assert len({c["sku"] for c in conflicts if c["unique_name"]}) >= 8
    assert len({a["sku"] for a in agreements if a["unique_name"]}) >= 6


def test_catalogue_never_prints_item_names(small):
    out, _ = small
    catalogue = (out / "raw" / "catalogue-2022.md").read_text(encoding="utf-8")
    names = {json.loads(p.read_text(encoding="utf-8"))["name"]
             for p in (out / "raw" / "erp_api" / "item").glob("*.json")}
    assert names and not [n for n in names if n in catalogue]


def test_vault_is_conformant(small):
    out, _ = small
    r = run(ROOT / "audit_reference.py", out / "vault", "--json", cwd=ROOT)
    report = json.loads(r.stdout)
    assert r.returncode in (0, 2), report["errors"][:5]
    assert report["errors"] == []


def test_dry_run_pipeline_end_to_end(small, tmp_path):
    out, _ = small
    r = run("make_questions.py", "--corpus", out, "--conflicts", 8, "--agreements", 6)
    assert r.returncode == 0, r.stderr
    qs = jsonl(out / "gold" / "questions.jsonl")
    assert sum(q["kind"] == "C" for q in qs) == 8 and sum(q["kind"] == "A" for q in qs) == 6
    runs = tmp_path / "runs"
    summaries = {}
    for arm in ("rag", "rag-agent", "mosaix", "mosaix-direct", "mosaix-preretrieval"):
        r = run("run_qa.py", "--corpus", out, "--arm", arm, "--name", f"dry-{arm}", "--dry-run", "--runs-dir", runs)
        assert r.returncode == 0, r.stderr
        summaries[arm] = json.loads((runs / f"dry-{arm}" / "summary.json").read_text(encoding="utf-8"))
        assert summaries[arm]["questions"] == 14 and summaries[arm]["sku_in_context"] == 1.0
    assert summaries["mosaix"]["C_both_values_exposed"] == 1.0
    assert summaries["mosaix-direct"]["C_both_values_exposed"] == 1.0
    assert summaries["mosaix-preretrieval"]["C_both_values_exposed"] == 1.0
    r = run("score.py", "--corpus", out, *(runs / f"dry-{a}" for a in summaries))
    assert r.returncode == 0, r.stderr
    r = run("write_task.py", "--corpus", out, "--items", 6, "--seeds", 1, "--out", runs / "write.json")
    assert r.returncode == 0, r.stderr
    w = json.loads((runs / "write.json").read_text(encoding="utf-8"))["summary"]
    assert w["mosaix"]["lost_updates"]["max"] == 0 and w["mosaix"]["lost_original"]["max"] == 0
    assert w["docstore"]["hidden_contradictions"]["min"] == 6


class FakeClient:
    """Answers from the prompt without calling tools: records what the model was sent."""

    def __init__(self):
        self.sent = []

    def chat(self, messages, tools=None):
        from llm import Usage
        self.sent.append((messages, tools))
        return {"role": "assistant", "content": '{"values": [], "conflict": false}'}, Usage(100, 10, 1, 0.0, False)


def test_preretrieval_puts_notes_in_the_first_prompt(small):
    from agents import MosaixTools, PreRetrievalMosaix, answer
    out, _ = small
    if not (out / "gold" / "questions.jsonl").exists():
        assert run("make_questions.py", "--corpus", out, "--conflicts", 8, "--agreements", 6).returncode == 0
    q = jsonl(out / "gold" / "questions.jsonl")[0]
    tools = MosaixTools(out / "vault")
    pre = PreRetrievalMosaix(tools, out)
    client = FakeClient()
    rec = answer("mosaix-preretrieval", "llm", q, mosaix=tools, client=client, pre=pre)
    messages, offered = client.sent[0]
    assert messages[1]["content"].startswith("Context:\n[note: ")
    assert q["sku"].lower() in messages[1]["content"].lower()
    assert [t["name"] for t in offered] == [t["name"] for t in tools.tools]   # tools kept as fallback
    assert rec["trace"][0]["tool"] == "pre_retrieval" and len(rec["trace"][0]["ids"]) == 5
    assert rec["usage"]["calls"] == 1
