"""server.json (MCP Registry) must stay in step with the package it points to."""
import json
import re
import unittest
from pathlib import Path

PY = Path(__file__).resolve().parent.parent
ROOT = PY.parent


class TestMcpRegistry(unittest.TestCase):
    def test_server_json_matches_package(self):
        server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        version = re.search(r'^version = "([^"]+)"', (PY / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        pkg = server["packages"][0]
        self.assertEqual(pkg["identifier"], "mosaix-format")
        self.assertEqual(pkg["version"], version)
        self.assertEqual(server["version"], version)
        # Ownership proof read by the registry from the PyPI description (the package README).
        self.assertIn(f"<!-- mcp-name: {server['name']} -->", (PY / "README.md").read_text(encoding="utf-8"))

    def test_server_info_version(self):
        text = (ROOT / "mosaix_mcp" / "server.py").read_text(encoding="utf-8")
        version = re.search(r'^version = "([^"]+)"', (PY / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.assertIn(f'"version": "{version}"', text)


if __name__ == "__main__":
    unittest.main()
