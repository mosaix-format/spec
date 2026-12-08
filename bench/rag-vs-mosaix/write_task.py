"""Multi-agent write task: several agents update the same knowledge at the same time.

Scenario (frozen by seed): a 2024 catalogue edition and an ERP sync arrive together. For each of
S items two agents receive an update of the same attribute from different sources with different
values (a real contradiction), and a third agent updates another attribute of the same item.
K agents work their queues concurrently; each update is read -> merge -> write, and a seeded
scheduler interleaves the steps of different agents (the overlap real concurrent agents have).

Stores (same events, same interleaving):
  docstore      the RAG way: each item is a document (the ERP record) in a store that upserts by
                id. An agent reads the document, changes the value, writes the whole document back.
                No versions, no concurrency control: this is what a vector store upsert gives.
  mosaix-naive  the Mosaix vault through the MCP server, but the agent does not send if_version
                (ablation: shows what the concurrency check is worth on its own).
  mosaix        the Mosaix vault through the MCP server: read_note -> values_by_source[attr][source]
                -> write_note(if_version); on CONFLICT the agent reads again, merges, retries.
                A value the sources disagree on sets status: to-confirm. Old versions are kept (R7).

The agents here are deterministic (the same policy an LLM agent is told to follow), so the
measure is about the store and its guarantees, not about a model. The LLM version of this task
uses the same events and metrics (phase 2 of PROTOCOL.md).

Metrics per store, mean and min-max over N seeds:
  lost_updates           updates whose value is in no current record
  lost_original          values of the original record no longer in the current record
  recoverable_original   ... of those, the ones still readable from history (superseded versions)
  hidden_contradictions  attributes that received different values from different sources and
                         whose current record shows one value with no flag
  untraced_values        values in the current record with no source attached
  retries / reads / writes  the price of the guarantees
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import re
import shutil
import statistics
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

from mosaix_mcp.vault import ConflictError, VaultIndex  # noqa: E402

SOURCES = ("catalogue 2024", "ERP sync 2024-11")
ORIGINAL = "ERPlink"


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def pick_items(corpus: Path, n: int, rnd: random.Random) -> list[dict]:
    """Items with a unique name, an ERP record and at least two numeric attributes."""
    records = {}
    for p in sorted((corpus / "raw" / "erp_api" / "item").glob("*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        nums = [k for k, v in (rec.get("attributes") or {}).items() if _num(v) is not None]
        if len(nums) >= 2:
            records.setdefault(str(rec["name"]).lower(), []).append((p, rec, nums))
    by_ref = {}
    for p in sorted((corpus / "vault" / "notes" / "item").glob("*.md")):
        m = re.search(r'^source_ref: "?([^"\n]+)"?$', p.read_text(encoding="utf-8"), re.M)
        if m:
            by_ref.setdefault(m.group(1), []).append(p)
    pool = []
    for name, recs in sorted(records.items()):
        if len(recs) != 1:
            continue
        p, rec, nums = recs[0]
        notes = by_ref.get(str(rec.get("ref")), [])
        if len(notes) == 1:
            pool.append({"name": rec["name"], "doc": p.relative_to(corpus / "raw").as_posix(),
                         "note": notes[0].relative_to(corpus / "vault").as_posix(),
                         "attrs": sorted(nums), "record": rec})
    rnd.shuffle(pool)
    return pool[:n]


def make_events(items: list[dict], rnd: random.Random) -> list[dict]:
    ev = []
    for it in items:
        a1, a2 = rnd.sample(it["attrs"], 2)
        base = _num(it["record"]["attributes"][a1])
        v1 = round(base * rnd.choice([0.9, 0.95, 1.05, 1.1]), 2)
        v2 = round(base * rnd.choice([0.8, 0.85, 1.15, 1.2]), 2)
        b2 = _num(it["record"]["attributes"][a2])
        v3 = round(b2 * rnd.choice([0.9, 1.1]), 2)
        ev.append({"item": it["name"], "attr": a1, "source": SOURCES[0], "value": str(v1)})
        ev.append({"item": it["name"], "attr": a1, "source": SOURCES[1], "value": str(v2)})
        ev.append({"item": it["name"], "attr": a2, "source": SOURCES[0], "value": str(v3)})
    return ev


def assign(events: list[dict], k: int, rnd: random.Random, order: str = "aligned") -> list[list[dict]]:
    """Events of the same item go to different agents (that is where agents collide)."""
    queues = [[] for _ in range(k)]
    by_item: dict[str, list[dict]] = {}
    for e in events:
        by_item.setdefault(e["item"], []).append(e)
    for item_events in by_item.values():
        agents = rnd.sample(range(k), len(item_events))
        for a, e in zip(agents, item_events):
            queues[a].append(e)
    if order == "shuffled":
        for q in queues:
            rnd.shuffle(q)
    # "aligned": every feed is processed in the same item order (catalogue order), so the agents
    # reach the same item at about the same time, as two imports started together do
    return queues


# --- stores ----------------------------------------------------------------------------------
class DocStore:
    name = "docstore"

    def __init__(self, items):
        self.docs = {it["name"]: json.dumps(it["record"]) for it in items}
        self.stats = {"reads": 0, "writes": 0, "retries": 0}

    def read(self, item):
        self.stats["reads"] += 1
        return json.loads(self.docs[item])

    def write(self, agent_state, e):
        rec = agent_state                      # the copy the agent read (maybe stale)
        rec.setdefault("attributes", {})[e["attr"]] = e["value"]
        self.docs[e["item"]] = json.dumps(rec)  # upsert by id: last write wins
        self.stats["writes"] += 1
        return True

    def current(self, item):
        rec = json.loads(self.docs[item])
        return {"values": {a: {None: v} for a, v in (rec.get("attributes") or {}).items()},
                "flagged": set(), "history": []}


class MosaixStore:
    def __init__(self, vault: Path, items, safe: bool):
        self.vault = VaultIndex(vault)
        self.notes = {it["name"]: it["note"] for it in items}
        self.safe = safe
        self.name = "mosaix" if safe else "mosaix-naive"
        self.stats = {"reads": 0, "writes": 0, "retries": 0}

    def read(self, item):
        self.stats["reads"] += 1
        r = self.vault.read_note(self.notes[item])
        return {"fm": copy.deepcopy(r["frontmatter"]), "body": r["body"], "version": r["version"]}

    @staticmethod
    def merge(state, e):
        fm = state["fm"]
        vbs = fm.get("values_by_source") or {}
        vbs = {k: dict(v) for k, v in vbs.items()}
        row = vbs.setdefault(e["attr"], {})
        if not row:
            # first time two sources meet on this attribute: keep the value the note already had
            m = re.search(rf"^\| {re.escape(e['attr'])} \| ([^|]+) \|", state["body"], re.M)
            if m:
                row[ORIGINAL] = m.group(1).strip()
        row[e["source"]] = e["value"]
        fm["values_by_source"] = vbs
        distinct = {_num(v) for v in row.values()}
        if len(distinct) > 1:
            fm["status"] = "to-confirm"
        return fm

    def write(self, state, e):
        for attempt in range(10):
            fm = self.merge(state, e)
            try:
                self.vault.write_note(self.notes[e["item"]], fm, state["body"],
                                      if_version=state["version"] if self.safe else None)
                self.stats["writes"] += 1
                return True
            except ConflictError:
                self.stats["retries"] += 1
                state.update(self.read(e["item"]))
        return False

    def current(self, item):
        r = self.vault.read_note(self.notes[item])
        fm, body = r["frontmatter"], r["body"]
        values = {}
        for m in re.finditer(r"^\| ([^|]+?) \| ([^|]+?) \|$", body, re.M):
            values.setdefault(m.group(1), {})[None] = m.group(2)
        for attr, row in (fm.get("values_by_source") or {}).items():
            values[attr] = dict(row)
        flagged = set(fm.get("values_by_source") or {}) if fm.get("status") == "to-confirm" else set()
        hist = self.vault.history(self.notes[item]).get("chain", [])
        history_vals = []
        for h in hist:
            try:
                hn = self.vault.read_note(h["rel"])
            except Exception:
                continue
            history_vals.append(hn["body"] + json.dumps(hn["frontmatter"].get("values_by_source") or {}))
        return {"values": values, "flagged": flagged, "history": history_vals}


# --- run ---------------------------------------------------------------------------------------
def simulate(store, queues, rnd: random.Random):
    pending = [list(q) for q in queues]
    held: list[tuple[dict, dict] | None] = [None] * len(queues)
    while any(pending) or any(held):
        ready = [i for i in range(len(queues)) if pending[i] or held[i]]
        i = rnd.choice(ready)
        if held[i] is None:
            e = pending[i].pop(0)
            held[i] = (e, store.read(e["item"]))
        else:
            e, state = held[i]
            store.write(state, e)
            held[i] = None


def measure(store, items, events) -> dict:
    lost_updates = lost_orig = recoverable = hidden = untraced = 0
    by_attr: dict[tuple, set] = {}
    for e in events:
        by_attr.setdefault((e["item"], e["attr"]), set()).add(_num(e["value"]))
    for it in items:
        cur = store.current(it["name"])
        flat = {a: {_num(v) for v in row.values()} for a, row in cur["values"].items()}
        for e in (x for x in events if x["item"] == it["name"]):
            if _num(e["value"]) not in flat.get(e["attr"], set()):
                lost_updates += 1
        for a, v in (it["record"].get("attributes") or {}).items():
            if _num(v) is None:
                continue
            if _num(v) not in flat.get(a, set()):
                lost_orig += 1
                if any(str(v) in h for h in cur["history"]):
                    recoverable += 1
        for (item, a), vals in by_attr.items():
            if item != it["name"]:
                continue
            if len(vals) > 1 and len(flat.get(a, set())) <= 1 and a not in cur["flagged"]:
                hidden += 1
        for a, row in cur["values"].items():
            if a in {e["attr"] for e in events if e["item"] == it["name"]}:
                untraced += sum(1 for s in row if s is None)
    return {"lost_updates": lost_updates, "lost_original": lost_orig, "recoverable_original": recoverable,
            "hidden_contradictions": hidden, "untraced_values": untraced, **store.stats}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--items", type=int, default=40)
    ap.add_argument("--agents", type=int, default=4)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    ap.add_argument("--order", choices=["aligned", "shuffled"], default="aligned")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    results: dict[str, list[dict]] = {}
    for seed in a.seeds:
        rnd = random.Random(seed)
        items = pick_items(a.corpus, a.items, rnd)
        events = make_events(items, rnd)
        queues = assign(events, a.agents, rnd, a.order)
        for kind in ("docstore", "mosaix-naive", "mosaix"):
            with tempfile.TemporaryDirectory() as tmp:
                if kind == "docstore":
                    store = DocStore(items)
                else:
                    vault = Path(tmp) / "vault"
                    shutil.copytree(a.corpus / "vault", vault)
                    store = MosaixStore(vault, items, safe=(kind == "mosaix"))
                simulate(store, queues, random.Random(seed * 7919))
                m = measure(store, items, events)
            m["events"] = len(events)
            results.setdefault(kind, []).append({"seed": seed, **m})
            print(kind, seed, m, file=sys.stderr)
    summary = {}
    for kind, rows in results.items():
        keys = [k for k in rows[0] if k != "seed"]
        summary[kind] = {k: {"mean": round(statistics.mean(r[k] for r in rows), 2),
                             "min": min(r[k] for r in rows), "max": max(r[k] for r in rows)} for k in keys}
    out = {"items": a.items, "agents": a.agents, "order": a.order, "seeds": a.seeds, "summary": summary, "runs": results}
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
