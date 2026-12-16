# Contributing to the Mosaix Format specification

For the full governance model, versioning policy, RFC process, backward compatibility guarantees, and deprecation policy, see [GOVERNANCE.md](GOVERNANCE.md).

The specification changes through this repository, in this order.

1. **Open an issue** describing the case the current text gets wrong: a note, a vault excerpt, or a checker result that does not match the intent. Use the *RFC* issue template for spec changes (see [GOVERNANCE.md §2](GOVERNANCE.md#2-rfc-process)); use the *Specification change* issue form for smaller clarifications. Issues without a concrete case are usually closed as questions.
2. **Discuss.** Most changes are a clarification, an example, or a new warning. Anything that would make a conformant vault non-conformant is a MAJOR change and waits (see [GOVERNANCE.md §1](GOVERNANCE.md#1-versioning-policy-semver) and §11 of the specification).
3. **Pull request** against the current English file (today `Mosaix-Format-v2.1.en.md`). English is normative; the Italian file follows in the same PR or a later one. Add a line to `CHANGELOG.md`. If a conformance check changes, change `audit_reference.py` in the same PR and make sure `example-vault/` still passes:

   ```
   python example-vault/export_vault.py
   python example-vault-bakery/export_vault.py
   ```

   Both runs must end with `CONFORMANT`.
4. **Release.** Maintainers tag `vMAJOR.MINOR.PATCH`; the site follows the latest tag.

## MINOR or MAJOR

Versions follow `MAJOR.MINOR.PATCH` (§11).

- **PATCH**: wording, examples, typos, translations. No change to what the checker reports.
- **MINOR**: may add optional keys, note types, aliases or warnings. It never turns a conformant vault into a non-conformant one. A vault that passes §10 today still passes after a MINOR release.
- **MAJOR**: may make a conformant vault non-conformant. That includes turning a warning into an error, making an optional key required, removing a key, alias or note type, or tightening a range. MAJOR changes are collected and released together, not merged one at a time.

State in the pull request which of the three the change is. If in doubt, ask in the issue first.

## Language

English is the normative text. Every change lands in the current English file first; other languages are courtesy translations and never diverge in meaning from the English file.

## Translations

Translations are welcome as `Mosaix-Format-vX.Y.<lang>.md`, where `<lang>` is a two-letter ISO 639-1 code. Open the file with the same courtesy banner the Italian file uses, translated into the target language:

> Courtesy translation. In case of discrepancy, the English version (`Mosaix-Format-vX.Y.en.md`) prevails.

Keep section numbers, key names, note types, status values and rule identifiers (R1–R7, plus recommendation R8) as they are in the English file: they are part of the format, not of the prose.

## Code: checker, library, MCP server

Bugs and improvements in the tools are welcome without an RFC. Use the *Bug report* issue form for a wrong result, and say which tool and version.

```bash
git clone https://github.com/mosaix-format/spec && cd spec
pip install -e mosaix-py pytest
python -m pytest mosaix-py/tests mosaix_mcp/tests       # library and MCP server
python tests/run_conformance.py                         # checker against the conformance corpus (51 cases)
```

Keep the tools standard-library only. Edit the checker only in `audit_reference.py`, then run `python scripts/sync_checker.py`: it writes the copies that ship it (`mosaix-py/src/mosaix/_audit.py`, `skill/mosaix-audit/scripts/`, `site/`). A test and CI (`--check`) fail if a copy differs. The MCP server has no copy: it imports the checker from the library.

## What this repository is not

The specification defines files, not software (§8). The tools here are reference implementations: the checker stays read-only and offline, the library and the MCP server stay dependency-free. Larger products that produce, enrich, search or compose vaults belong in their own repositories; tell us about them in an issue and we can link them.

## License

By contributing you agree that your contribution is released under [CC BY-SA 4.0](LICENSE.md), the same license as the specification.

## Releasing `mosaix-format`

1. Raise the version in `mosaix-py/pyproject.toml`, in `server.json` (both `version` fields) and in `SERVER_INFO` in `mosaix_mcp/server.py`; `mosaix-py/tests/test_mcp_registry.py` fails if they differ.
2. Publish a GitHub release. The `publish-pypi.yml` workflow builds the package with `mosaix-py/build_dist.py` (which copies `mosaix_mcp/` into it), smoke-tests the wheel, publishes it to PyPI and then publishes `server.json` to the MCP Registry.

To build locally: `pip install build && python mosaix-py/build_dist.py`, then `python mosaix-py/smoke_test_wheel.py mosaix-py/dist`.
