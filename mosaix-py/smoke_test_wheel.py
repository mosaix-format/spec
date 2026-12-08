"""Install the built wheel in a fresh venv and check that the CLI and the MCP server start.

    python mosaix-py/smoke_test_wheel.py mosaix-py/dist
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VAULT = ROOT / "example-vault-bakery" / "vault"


def main(dist: str) -> int:
    wheel = sorted(Path(dist).glob("mosaix_format-*.whl"))[-1]
    with tempfile.TemporaryDirectory() as tmp:
        vault = Path(tmp) / "vault"            # a copy: --index writes .mosaix/ into the vault
        shutil.copytree(VAULT, vault)
        venv.create(tmp, with_pip=True)
        bindir = Path(tmp) / ("Scripts" if sys.platform == "win32" else "bin")
        subprocess.check_call([str(bindir / "python"), "-m", "pip", "install", "-q", str(wheel)])
        subprocess.check_call([str(bindir / "mosaix"), "check", str(vault)])
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "smoke", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "query", "arguments": {"query": "type:moc"}}},
        ]
        stdin = "".join(json.dumps(r) + "\n" for r in requests)
        # The three ways a client starts the server, as server.json and the READMEs give them.
        for cmd in (["mosaix-format", "mcp", str(vault), "--index"], ["mosaix-mcp", str(vault)],
                    ["mosaix", "mcp", str(vault)]):
            out = subprocess.run([str(bindir / cmd[0]), *cmd[1:]], input=stdin, capture_output=True,
                                 text=True, timeout=120, check=True).stdout
            replies = {r["id"]: r for r in map(json.loads, out.splitlines()) if "id" in r}
            assert replies[1]["result"]["serverInfo"]["name"] == "mosaix-mcp", replies[1]
            names = {t["name"] for t in replies[2]["result"]["tools"]}
            assert {"read_note", "query", "check"} <= names, names
            assert "error" not in replies[3] and not replies[3]["result"].get("isError"), replies[3]
            print(f"ok: {' '.join(cmd[:2])} -> {len(names)} tools")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "mosaix-py" / "dist")))
