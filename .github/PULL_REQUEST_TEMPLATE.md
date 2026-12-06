## What changes

<!-- One or two sentences. Link the issue with the concrete case. -->

## Checklist

- [ ] For a spec change: the current English file (`Mosaix-Format-vX.Y.en.md`) is changed (English is normative; the Italian file follows in this PR or a later one)
- [ ] A line is added to `CHANGELOG.md`
- [ ] If a conformance check changes, `audit_reference.py` is updated in this PR, and copied to its vendored copies
- [ ] For a code change: `python -m pytest mosaix-py/tests mosaix_mcp/tests` and `python tests/run_conformance.py` pass
- [ ] `python example-vault/export_vault.py` exits `CONFORMANT`
- [ ] `python example-vault-bakery/export_vault.py` exits `CONFORMANT`
- [ ] Declared below: **PATCH**, **MINOR** (no conformant vault becomes non-conformant) or **MAJOR**

Version impact: <!-- PATCH / MINOR / MAJOR -->
