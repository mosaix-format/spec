# License

**Mosaix Format — Specification** (files `Mosaix-Format-v*.md`, `spec.yaml`, `audit_reference.py`, `action.yml`, `CHANGELOG.md`, the example vaults in `example-vault*/`, and the text of the site in `site/`)
© 2026 Andrea Fiorino.

Licensed under the **Creative Commons Attribution-ShareAlike 4.0 International** license (CC BY-SA 4.0).
Full text: https://creativecommons.org/licenses/by-sa/4.0/legalcode

You are free to share and adapt this material for any purpose, including commercially, under these terms:

- **Attribution** — credit "Mosaix Format, Andrea Fiorino", link to the license, and indicate if changes were made.
- **ShareAlike** — if you remix, transform or build upon the material, you must distribute your contributions under the same license.

## Software: MIT

The tools in this repository are licensed under the **MIT License** (text below): the Python library and CLI in `mosaix-py/` (`mosaix-format` on PyPI), the reference MCP server in `mosaix_mcp/`, `mosaix_init.py`, `mosaix_migrate.py`, and the skills in `skill/`. The reference checker `audit_reference.py` is available under either license, CC BY-SA 4.0 or MIT, at your choice, so that its vendored copies (`mosaix-py/src/mosaix/_audit.py`, `mosaix_mcp/_audit.py`, `skill/mosaix-audit/scripts/`) can ship with the MIT tools.

```
MIT License

Copyright (c) 2026 Andrea Fiorino

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## What these licenses do *not* cover

These licenses apply to the files listed above. It does not grant any right to:

- the names "Mosaix" and "SLIM" used as product or service names outside the phrase "Mosaix Format";
- any software outside this repository that produces, enriches, searches, composes, edits or serves vaults in this format (such software is separately owned and licensed);
- the Mosaix mark, favicon and wordmark in `brand/`: they may be reproduced unaltered to refer to the format (for example next to a conformance claim), not as the identity of another product or service;
- the IBM Plex fonts in `site/fonts/`, which are distributed under their own SIL Open Font License 1.1;
- any vault content produced by the author or by third parties.

Conformance claims ("Mosaix 2.1 conformant") are permitted only for vaults that pass the checks in §10 of the specification.
