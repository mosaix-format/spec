"""The `rag-vault` arm's store: plain RAG over what `mosaix export --chunks` writes.

Mosaix is the knowledge layer; a vector index is one way to read it. This arm tests that
hand-off: the vault is exported as text chunks, one per note, and the same RAG as the `rag` arm
(same chunk rendering, embeddings, `k`, prompt, one model call) retrieves from them. Nothing of
Mosaix is used at question time: no tool, no query, no frontmatter.

Two vaults can be exported:
- the corpus's own vault (`<corpus>/vault`, default): the one the Mosaix arms read;
- `--vault reconcile`: a vault built here by `mosaix reconcile` from the raw sources with
  `reconcile-synth.json`, then exported. That is the whole open pipeline, raw files to chunks,
  with no hand-written join. The other ERP records and the catalogue chunks are added to the
  store, as `rag-joined` keeps them, because that vault holds the item records only.

The expectation, stated before running: the same exposure as `rag-joined` (PROTOCOL.md).
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "mosaix-py" / "src"))   # this clone's library

from rag import split_text  # noqa: E402


def vault_chunks(corpus: Path, vault: str | None = None) -> tuple[list[dict], dict]:
    """The store and what it was built from."""
    from mosaix.export_chunks import chunks as export
    stats: dict = {"vault": vault or "corpus"}
    extra: list[dict] = []
    if vault == "reconcile":
        from mosaix.reconcile import apply, load_mapping, plan
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name) / "vault"
        rep = apply(plan(load_mapping(HERE / "reconcile-synth.json", base=corpus)), root, today="2026-12-19")
        stats.update(reconciled_notes=rep["notes"]["created"], conflicts=rep["counts"].get("conflicts", 0),
                     checker_conformant=rep["checker"]["conformant"])
        raw = corpus / "raw"
        for p in sorted((raw / "erp_api").rglob("*.json")):
            rel = p.relative_to(raw).as_posix()
            text = p.read_text(encoding="utf-8")
            if json.loads(text).get("kind") != "item":
                extra.append({"id": rel, "doc": rel, "source": "ERP API", "text": text})
        for i, c in enumerate(split_text((raw / "catalogue-2022.md").read_text(encoding="utf-8"))):
            extra.append({"id": f"catalogue-2022.md#{i:04d}", "doc": "catalogue-2022.md",
                          "source": "catalogue 2022", "text": c})
    else:
        tmp = None
        root = Path(vault) if vault else corpus / "vault"
    out = [{"id": f"vault/{c['metadata']['path']}" + (f"#{c['metadata']['part']}" if "part" in c["metadata"] else ""),
            "doc": c["metadata"]["path"], "source": "vault export", "text": c["text"]}
           for c in export(root)]
    stats.update(chunks=len(out), with_conflict=sum("(the sources differ)" in c["text"] for c in out),
                 other_chunks=len(extra))
    if tmp is not None:
        tmp.cleanup()
    return out + extra, stats
