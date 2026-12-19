"""Tool results as the text a model reads (#60): `format: "text"` on search, query and list_notes,
`view: "lite"` on read_note. The rendering is the library's (`mosaix.read`); this module only
adapts the server's result shapes to it. JSON stays the default, for clients that parse."""
from __future__ import annotations

from typing import Any

FORMATS = ("json", "text")
VIEWS = ("full", "lite")
_DROP = ("score", "version")   # ranking and concurrency bookkeeping: nothing a model answers with


def check(args: dict, key: str, allowed: tuple[str, ...]) -> str:
    v = args.get(key, allowed[0])
    if v not in allowed:
        raise ValueError(f"VALIDATION_ERROR: {key} must be one of {', '.join(allowed)}")
    return v


def _page_line(result: dict) -> str:
    if result.get("truncated"):
        return (f"{result['returned']} of {result['total']} shown; "
                f"more with cursor {result['next_cursor']}")
    return ""


def listing(read, result: Any, *, exact: str | None = None) -> str:
    """search and list_notes: one line per note, through `mosaix.read.rows_text`."""
    items = result["items"] if isinstance(result, dict) else result
    rows = [{k: v for k, v in it.items() if k not in _DROP} for it in items]
    text = read.rows_text(rows, exact=exact) if rows else "no notes found"
    tail = _page_line(result) if isinstance(result, dict) else ""
    return "\n".join(x for x in (text, tail) if x)


def query_rows(read, result: dict) -> str:
    """query: the rows as lines, and how many matched when the limit cut them."""
    rows = result.get("rows") or []
    text = read.rows_text(rows) if rows else "no notes match"
    for hint in result.get("suggestions") or []:
        text += f"\ntry: {hint}"
    if result.get("total", 0) > result.get("returned", 0):
        text += f"\n{result['returned']} of {result['total']} shown; raise limit for more"
    return text


def lite_note(read, qvault, path: str) -> str:
    """read_note with view lite: the body, status when it is not the default, source_ref and,
    only when the sources disagree, each value with its source."""
    return read.note_text(qvault, [path], fields=("status", "source_ref"))
