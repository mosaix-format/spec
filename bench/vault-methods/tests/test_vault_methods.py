"""The vault-methods benchmark on a small synthetic corpus: the six vaults build, MX is atomic and
conformant, the provenance set is frozen and balanced, and run_vault.py runs end to end with a
scripted model in place of the API. No model, no network.

python -m pytest bench/vault-methods/tests
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
BENCH = HERE.parent / "rag-vs-mosaix"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(HERE))

from synthetic_corpus import generate  # noqa: E402

SMALL = dict(families=14, conflict_rows=14, rerated_pressure=1, rerated_temp=1, precision_rows=6)


def run(script, *args, cwd=HERE):
    return subprocess.run([sys.executable, str(script), *map(str, args)], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    root = tmp_path_factory.mktemp("vm")
    corpus = root / "corpus"
    generate(corpus, seed=7, **SMALL)
    r = run(BENCH / "make_questions.py", "--corpus", corpus, "--conflicts", 8, "--agreements", 6, cwd=BENCH)
    assert r.returncode == 0, r.stderr
    r = run(BENCH / "make_variants.py", "--corpus", corpus, cwd=BENCH)
    assert r.returncode == 0, r.stderr
    vaults = root / "vaults"
    r = run(HERE / "build_vaults.py", "--corpus", corpus, "--out", vaults)
    assert r.returncode == 0, r.stderr[-2000:]
    prov = root / "questions-provenance.jsonl"
    r = run(HERE / "make_provenance.py", "--corpus", corpus, "--out", prov, "--n", 6)
    assert r.returncode == 0, r.stderr
    return corpus, vaults, prov, root


def test_vaults_built_and_mx_atomic(setup):
    _, vaults, _, _ = setup
    m = json.loads((vaults / "manifest.json").read_text(encoding="utf-8"))
    assert set(m["vaults"]) == {"M0", "M2", "BM", "OKF", "MX", "MXp"}
    assert m["vaults"]["MX"]["atomicity"]["not_atomic"] == 0


def test_mx_is_conformant(setup):
    _, vaults, _, _ = setup
    r = subprocess.run([sys.executable, "-c", "import sys; from mosaix.cli import main; sys.argv[0] = 'mosaix'; main()",
                        "check", "--check-rev", str(vaults / "MX")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**__import__("os").environ, "PYTHONPATH": str(HERE.parent.parent / "mosaix-py" / "src")})
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]


def test_provenance_set_is_balanced_and_frozen(setup):
    corpus, _, prov, _ = setup
    qs = jsonl(prov)
    assert len(qs) == 6 and all(q["kind"] == "P" for q in qs)
    assert sum(q["gold_source"] == "ERP API" for q in qs) == 3
    for q in qs:
        assert q["asked_value"] == q["gold"][q["gold_source"]]
        assert q["asked_value"] in q["question"] and q["sku"] in q["question"]
    assert run(HERE / "make_provenance.py", "--corpus", corpus, "--out", prov, "--n", 6).returncode != 0


def test_heuristic_run_mx_fields_is_smaller_than_whole(setup):
    corpus, vaults, _, root = setup
    out = {}
    for acc in ("fields", "whole"):
        r = run(HERE / "run_vault.py", "--vaults", vaults, "--vault", "MX", "--corpus", corpus,
                "--questions", "direct", "--access", acc, "--name", f"mx-{acc}", "--runs-dir", root / "runs",
                "--dry-run")
        assert r.returncode == 0, r.stderr[-2000:]
        out[acc] = json.loads((root / "runs" / f"mx-{acc}" / "summary.json").read_text(encoding="utf-8"))
    assert out["fields"]["input_tokens_mean"] < out["whole"]["input_tokens_mean"]
    assert out["fields"]["C_both_values_exposed"] >= 0.8
    # a run name is used once
    r = run(HERE / "run_vault.py", "--vaults", vaults, "--vault", "MX", "--corpus", corpus,
            "--name", "mx-fields", "--runs-dir", root / "runs", "--dry-run")
    assert r.returncode != 0 and "done once" in r.stderr


def test_paid_run_needs_approval(setup):
    corpus, vaults, _, root = setup
    r = run(HERE / "run_vault.py", "--vaults", vaults, "--vault", "MX", "--corpus", corpus,
            "--driver", "llm", "--model", "x", "--name", "paid", "--runs-dir", root / "runs", "--dry-run")
    assert r.returncode != 0 and "--i-have-approval" in r.stderr
    assert not (root / "runs" / "paid").exists()


class Scripted:
    """A model stand-in: the first call returns the query agent's tool call, the second the answer."""

    def __init__(self, plan_args: dict, reply: str):
        self.plan_args, self.reply, self.calls = plan_args, reply, []

    def chat(self, messages, tools=None):
        from llm import Usage
        self.calls.append({"messages": list(messages), "tools": [t["name"] for t in tools or []]})
        if tools:
            return {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {
                "name": "search_notes", "arguments": json.dumps(self.plan_args)}}]}, Usage(100, 20, 1, 0.0)
        return {"role": "assistant", "content": self.reply}, Usage(300, 40, 1, 0.0)


def test_pipeline_fields_reads_only_the_attribute(setup):
    import run_vault
    corpus, vaults, _, _ = setup
    q = next(q for q in jsonl(corpus / "gold" / "questions-followup.jsonl") if q["kind"] == "C")
    erp, cat = q["gold"]["ERP API"], q["gold"]["catalogue 2022"]
    reply = json.dumps({"values": [{"value": erp, "source": "ERP API", "ref": q["sku"]},
                                   {"value": cat, "source": "catalogue 2022", "ref": q["sku"]}],
                        "conflict": True})
    client = Scripted({"query": q["sku"], "question": f"What is the {q['attribute']} of {q['sku']}?",
                       "attribute": q["attribute"]}, reply)
    vr = run_vault.VaultReader(vaults / "MX", corpus, "MX", "fields")
    rec = run_vault.answer(q, "llm", "pipeline", vr, client)
    plan_call, answer_call = client.calls
    assert plan_call["tools"] == ["search_notes"]
    assert any(m["role"] == "assistant" for m in plan_call["messages"])   # the query agent sees the history
    assert answer_call["tools"] == []                                      # the answer agent has no tools
    assert [m["role"] for m in answer_call["messages"]] == ["system", "user"]
    ctx = answer_call["messages"][1]["content"]
    assert erp in ctx and cat in ctx and q["attribute"] in ctx
    assert "## " not in ctx                                                # no note bodies
    assert rec["usage"]["calls"] == 2 and rec["usage"]["input_tokens"] >= 400
    rows, s = run_vault.score({q["id"]: q}, [rec])
    assert rows[0]["outcome"] == "surfaced" and s["C_surfaced"] == 1.0


def test_unknown_attribute_falls_back_to_no_attribute(setup):
    import run_vault
    corpus, vaults, _, _ = setup
    q = jsonl(corpus / "gold" / "questions.jsonl")[0]
    client = Scripted({"query": q["sku"], "question": q["question"], "attribute": "colour"}, "{}")
    vr = run_vault.VaultReader(vaults / "M2", corpus, "M2", "fields")
    rec = run_vault.answer(q, "llm", "pipeline", vr, client)
    assert rec["trace"][1]["attribute"] is None and rec["answer"] == {}


def test_provenance_scoring():
    import run_vault
    q = {"id": "p1", "kind": "P", "asked_value": "0.43", "gold_source": "catalogue 2022"}

    def rec(*vals):
        return {"answer": {"values": [{"value": v, "source": s} for v, s in vals]},
                "usage": {"input_tokens": 1, "output_tokens": 1}}
    assert run_vault.score_provenance(q, rec(("0.43", "catalogue 2022"), ("0.40", "ERP API")))["outcome"] == "correct"
    assert run_vault.score_provenance(q, rec(("0.43", "ERP API")))["outcome"] == "wrong_source"
    assert run_vault.score_provenance(q, rec(("0.40", "ERP API")))["outcome"] == "missing"
    rows, s = run_vault.score({"p1": q}, [{"id": "p1", "driver": "llm", **rec(("0.43", "catalogue 2022"))}])
    assert s["P_correct"] == 1.0


def test_values_with_a_unit_are_the_same_number():
    from score import same
    assert same("180", "180 mm") and same("1.01", "1.01 kg/m") and same("210", "210 °C")
    assert same("12.7", "12.7mm") and same("0.40", "0.4")
    assert not same("180", "1800") and not same("180", "180 / 145")


def test_log_has_every_call_and_step(setup, tmp_path):
    import run_vault
    from calllog import RunLog
    corpus, vaults, _, _ = setup
    q = next(q for q in jsonl(corpus / "gold" / "questions.jsonl") if q["kind"] == "C")
    reply = json.dumps({"values": [{"value": q["gold"]["ERP API"], "source": "ERP API", "ref": q["sku"]}],
                        "conflict": False})
    client = Scripted({"query": q["sku"], "question": q["question"], "attribute": q["attribute"]}, reply)
    vr = run_vault.VaultReader(vaults / "MX", corpus, "MX", "fields")
    log = RunLog(tmp_path / "log.jsonl")
    rec = run_vault.answer(q, "llm", "pipeline", vr, client, log=log)
    log.close()
    lines = jsonl(tmp_path / "log.jsonl")
    assert [(x["step"], x["event"]) for x in lines] == [
        ("query_agent", "model_call"), ("query_agent", "code"), ("search", "code"), ("read", "code"),
        ("answer_agent", "model_call"), ("answer", "code")]
    assert [x["seq"] for x in lines] == list(range(6)) and {x["qid"] for x in lines} == {q["id"]}
    first, ans = lines[0], lines[4]
    assert first["request"]["tools"] == ["search_notes"] and first["response"]["tool_calls"]
    assert ans["request"]["messages"][-1]["content"].startswith("Context:")
    assert ans["response"]["content"] == reply and ans["usage"]["input_tokens"] == 300
    assert lines[3]["context"] == rec["context"]
    # the model's tokens do not include the free search
    assert rec["usage"]["input_tokens"] == 400 and not rec["usage"]["estimated"]


def test_refs_must_name_what_was_read():
    import run_vault
    ctx = '{"title": "HPST18-038", "source_ref": "erp-api/item/A2C3N2T"}\n[note: notes/item/Z7M1H2H.md]'
    assert run_vault.ref_grounded("erp-api/item/A2C3N2T", ctx)
    assert run_vault.ref_grounded("HPST18-038 (catalogue)", ctx)
    assert run_vault.ref_grounded("notes/item/Z7M1H2H.md", ctx)
    assert not run_vault.ref_grounded("erp-api/item/XXXX999", ctx)       # made up
    assert not run_vault.ref_grounded("catalogue 2022", ctx)              # names no document
    assert not run_vault.ref_grounded("", ctx)


def test_invented_values_and_noise():
    import run_vault
    ctx = '{"Weight (kg/m)": {"ERP API": "1.01"}, "Max temperature (°C)": "-40"}'
    assert run_vault.value_supported("1.01 kg/m", ctx) and run_vault.value_supported("-40", ctx)
    assert not run_vault.value_supported("1.10", ctx) and not run_vault.value_supported("", ctx)
    q = {"id": "a1", "kind": "A", "attribute": "Weight (kg/m)", "gold": {"*": "1.01"}}
    rec = {"id": "a1", "driver": "llm", "context": ctx, "usage": {"input_tokens": 1, "output_tokens": 1},
           "answer": {"values": [{"value": "1.01", "source": "ERP API", "ref": "x"},
                                 {"value": "2.5", "source": "ERP API", "ref": "x"}]}}
    rows, s = run_vault.score({"a1": q}, [rec])
    assert rows[0]["invented"] == 1 and rows[0]["extra_values"] == 1
    assert s["invented"] == 1.0 and s["noise"] == 1.0


def test_chains_frozen_and_run_with_history(setup, tmp_path):
    import make_chains
    import run_vault
    corpus, vaults, _, _ = setup
    out = tmp_path / "chains.jsonl"
    r = run(HERE / "make_chains.py", "--corpus", corpus, "--out", out, "--n", 1)
    assert r.returncode == 0, r.stderr
    assert run(HERE / "make_chains.py", "--corpus", corpus, "--out", out, "--n", 1).returncode != 0
    chain = jsonl(out)[0]
    assert len(chain["turns"]) == len(make_chains.TEMPLATE)
    for t in chain["turns"]:
        if t["repeat_of"]:
            first = next(x for x in chain["turns"] if x["id"] == t["repeat_of"])
            assert (first["sku"], first["attribute"]) == (t["sku"], t["attribute"])
        if t["style"] == "pronoun":
            assert t["sku"] == chain["turns"][t["turn"] - 2]["sku"]     # the item of the turn before

    class Oracle:
        """Answers each turn with its gold, and names the right item to the query agent."""
        def __init__(self):
            self.turn, self.calls = 0, []

        def chat(self, messages, tools=None):
            from llm import Usage
            self.calls.append(list(messages))
            t = chain["turns"][self.turn]
            if tools:
                return {"role": "assistant", "content": None, "tool_calls": [{"id": "c", "function": {
                    "name": "search_notes", "arguments": json.dumps({
                        "query": t["sku"], "question": f"What is the {t['attribute']} of {t['sku']}?",
                        "attribute": t["attribute"]})}}]}, Usage(10, 1, 1, 0.0)
            self.turn += 1
            return {"role": "assistant", "content": json.dumps({"values": [
                {"value": v, "source": k, "ref": t["sku"]} for k, v in t["gold"].items()]})}, Usage(10, 1, 1, 0.0)

    vr = run_vault.VaultReader(vaults / "MX", corpus, "MX", "fields")
    client = Oracle()
    recs = list(run_vault.answer_chain(chain, "llm", vr, client))
    assert len(recs) == len(chain["turns"])
    last_answer = client.calls[-1]
    assert sum(m["content"].startswith("Context:") for m in last_answer if m["role"] == "user") == len(recs)
    rows, s = run_vault.score({t["id"]: t for t in chain["turns"]}, recs)
    assert s["item_ok"] == 1.0 and s["consistent"] == 1.0 and s["invented"] == 0.0
    assert set(s["by_position"]) == {"t01-t05", "t06-t10", "t11-t15", "t16-t20"}


def test_local_runs_export_and_collect(setup, tmp_path):
    corpus, vaults, _, _ = setup
    out = tmp_path / "exp"
    r = run(HERE / "local_runs.py", "export", "--vaults", vaults, "--corpus", corpus, "--vault", "MX",
            "--questions", "direct", "--batch", 5, "--limit", 6, "--out", out)
    assert r.returncode == 0, r.stderr[-2000:]
    meta = json.loads((out / "export.json").read_text(encoding="utf-8"))
    assert [len(t["ids"]) for t in meta["tasks"]] == [5, 1]
    text = (out / "batch01.md").read_text(encoding="utf-8")
    assert text.startswith("# Instructions") and text.count("## Question ") == 5 and "Context:" in text
    qs = {q["id"]: q for q in jsonl(corpus / "gold" / "questions.jsonl")}
    lines = []
    for qid in meta["tasks"][0]["ids"]:                  # the first batch answered with the gold, the second not
        lines.append(json.dumps({"id": qid, "reply": {"values": [{"value": v, "source": k, "ref": qs[qid]["sku"]}
                                                                for k, v in qs[qid]["gold"].items()],
                                                     "conflict": qs[qid]["kind"] == "C"}}))
    (out / "batch01.answers.jsonl").write_text("\n".join(lines), encoding="utf-8")
    r = run(HERE / "local_runs.py", "collect", "--export", out, "--corpus", corpus, "--model", "test",
            "--name", "loc", "--runs-dir", tmp_path / "runs")
    assert r.returncode == 0, r.stderr[-2000:]
    s = json.loads((tmp_path / "runs" / "loc" / "summary.json").read_text(encoding="utf-8"))
    assert s["missing"] == 1 and s["questions"] == 6 and s["invented"] == 0.0
    m = json.loads((tmp_path / "runs" / "loc" / "manifest.json").read_text(encoding="utf-8"))
    assert m["driver"] == "subagent:test" and m["query_agent"] == "standin"


def test_sources_and_filter_scoring():
    from run_vault import score_filter, score_sources
    u = {"usage": {"input_tokens": 1, "output_tokens": 1}}
    q = {"id": "s", "asked_value": "2.01", "gold_sources": ["ERP API", "catalogue 2022"]}
    both = {**u, "answer": {"values": [{"value": "2.01", "source": "ERP API"},
                                       {"value": "2.01", "source": "catalogue 2022"}]}}
    one_field = {**u, "answer": {"values": [{"value": "2.01", "source": "ERP API, catalogue 2022"}]}}
    erp = {**u, "answer": {"values": [{"value": "2.01", "source": "ERP API"}]}}
    other = {**u, "answer": {"values": [{"value": "2.10", "source": "ERP API"}]}}
    assert score_sources(q, both)["outcome"] == "correct"
    assert score_sources(q, one_field)["outcome"] == "correct"
    assert score_sources(q, erp)["outcome"] == "partial"
    assert score_sources(q, other)["outcome"] == "missing"
    f = {"id": "f", "gold": {"A-1": "A-1", "A-2": "A-2"}}
    exact = score_filter(f, {**u, "answer": {"values": [{"value": "a-1"}, {"value": "A-2"}]}})
    extra = score_filter(f, {**u, "answer": {"values": [{"value": "A-1"}, {"value": "A-3"}]}})
    assert exact["outcome"] == "correct" and exact["recall"] == 1.0
    assert extra["outcome"] == "wrong" and extra["recall"] == 0.5 and extra["precision"] == 0.5


def test_mosaix_rows_reach_the_model_as_text():
    from vaultread import mx_rows
    rows = [{"path": "notes/item/A1.md", "title": "X-08", "status": "to-confirm", "working_pressure_bar": 275,
             "values_by_source": {"Weight (kg/m)": {"ERP API": "0.61", "catalogue 2022": "0.56"}}},
            {"path": "notes/item/B2.md", "title": "X-12", "status": "sourced", "cataloghi": ["catalogue 2022"],
             "summary": None}]
    lines = mx_rows(rows).splitlines()
    assert lines[0] == ("title X-08 · path notes/item/A1.md · status to-confirm · working_pressure_bar 275 · "
                        "values_by_source Weight (kg/m) — ERP API 0.61; catalogue 2022 0.56")
    assert lines[1] == "title X-12 · path notes/item/B2.md · status sourced · cataloghi catalogue 2022"
    text = mx_rows(rows, "table")
    assert text.splitlines()[0] == "note | status | working_pressure_bar | values_by_source | cataloghi"
    assert "X-08 [notes/item/A1.md] | to-confirm | 275 | Weight (kg/m) — ERP API 0.61; catalogue 2022 0.56 | " in text
    assert "X-12 [notes/item/B2.md] | sourced |  |  | catalogue 2022" in text
    assert "{" not in text and '"' not in text
    assert mx_rows(rows, "json").splitlines()[0].startswith('{"path": "notes/item/A1.md"')
    assert mx_rows([]) == ""
