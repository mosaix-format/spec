"""The shape of the tool surface (MCP-TOOL-SURFACE.md §Response caps, #35): bounded responses,
a small profile, and a confirmation step before a destructive call.

- **Caps.** Every tool has a response cap. Listing tools return at most `items` entries and a
  cursor to the next page; reading tools return at most `chars` characters of text and an offset
  to the rest. Listings never carry bodies.
- **Lite profile.** `--profile lite` (or `MOSAIX_MCP_PROFILE=lite`) exposes 4 tools instead of the
  full set: tool definitions travel with every model call, so fewer tools cost fewer tokens.
- **Confirmation.** `delete_note` and `move_note` first answer with what they would change and a
  `confirm_token`; the change happens on a second call with `confirm` set to that token (or `true`).

Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from typing import Any

# Response caps per tool: `items` for listings, `chars` for text. Documented in MCP-TOOL-SURFACE.md.
CAPS: dict[str, dict[str, int]] = {
    "list_notes": {"items": 200},
    "search": {"items": 20},
    "list_dossiers": {"items": 100},
    "triples": {"items": 200},
    "entities": {"items": 100},
    "neighbours": {"items": 100},
    "query": {"items": 50},
    "sql": {"items": 200},
    "read_note": {"chars": 20_000},
    "compose": {"chars": 40_000},
}
MAX_ITEMS = 1000      # a client may ask for a bigger page, never more than this
MAX_CHARS = 100_000

LIST_TOOLS = ("list_notes", "search", "list_dossiers", "triples", "entities")
OWN_LIMIT = ("query", "sql", "neighbours")   # answer {total, returned, ...} already; `limit` is clamped
DESTRUCTIVE = ("delete_note", "move_note")
LITE_TOOLS = ("search", "read_note", "query", "write_note")
PROFILES = ("full", "lite")


def profile_from(args: list[str] | None = None) -> str:
    """`--profile lite` on the command line, else `MOSAIX_MCP_PROFILE`, else `full`."""
    args = args or []
    for i, a in enumerate(args):
        if a == "--profile" and i + 1 < len(args):
            return _check_profile(args[i + 1])
        if a.startswith("--profile="):
            return _check_profile(a.split("=", 1)[1])
    return _check_profile(os.environ.get("MOSAIX_MCP_PROFILE", "full"))


def _check_profile(p: str) -> str:
    p = p.strip().lower() or "full"
    if p not in PROFILES:
        raise ValueError(f"unknown profile {p!r}: use one of {', '.join(PROFILES)}")
    return p


def tool_definitions(tools: list[dict], profile: str, writable: bool) -> list[dict]:
    """The tool list for `tools/list`: the schemas extended with caps, cursors and confirmation,
    reduced to the lite profile when asked."""
    out = []
    for t in tools:
        if profile == "lite" and (t["name"] not in LITE_TOOLS or (t["name"] == "write_note" and not writable)):
            continue
        out.append(_extend(t))
    return out


def _extend(tool: dict) -> dict:
    t = copy.deepcopy(tool)
    props = t.setdefault("inputSchema", {}).setdefault("properties", {})
    name = t["name"]
    cap = CAPS.get(name, {})
    if name in LIST_TOOLS:
        props.setdefault("limit", {"type": "integer", "default": cap["items"],
                                   "description": f"Page size (max {MAX_ITEMS})."})
        props["cursor"] = {"type": "string", "description": "next_cursor from the previous page."}
        t["description"] = (t.get("description", "") +
                            f" At most {cap['items']} entries per page; with more, the answer is "
                            "{items, total, truncated, next_cursor}. Never bodies.").strip()
    if "chars" in cap:
        props["offset"] = {"type": "integer", "default": 0, "description": "Character offset in the text."}
        props["max_chars"] = {"type": "integer", "default": cap["chars"],
                              "description": f"Characters returned (max {MAX_CHARS})."}
        t["description"] = (t.get("description", "") +
                            f" Text capped at {cap['chars']} characters; with more, `truncated: true` "
                            "and `next_offset`.").strip()
    if name in DESTRUCTIVE:
        props["confirm"] = {"type": ["string", "boolean"],
                            "description": "Leave out for a dry run that returns what would change and a "
                                           "confirm_token; then call again with confirm: <token> (or true)."}
        t["description"] = (t.get("description", "") +
                            " Two steps: the first call changes nothing and returns what would change "
                            "and a confirm_token.").strip()
    return t


def clamp_limit(name: str, args: dict) -> dict:
    """For tools that page by themselves: the default limit, and never more than MAX_ITEMS."""
    out = dict(args)
    out["limit"] = _int(args, "limit", CAPS[name]["items"], MAX_ITEMS) or CAPS[name]["items"]
    return out


def _int(args: dict, key: str, default: int, top: int) -> int:
    try:
        v = int(args.get(key, default))
    except (TypeError, ValueError):
        raise ValueError(f"VALIDATION_ERROR: {key} must be an integer") from None
    return max(0, min(v, top))


def paginate(name: str, items: list, args: dict) -> Any:
    """A page of a listing. Unchanged list when it fits and the client asked for no page;
    otherwise {items, total, returned, truncated, next_cursor}."""
    limit = _int(args, "limit", CAPS[name]["items"], MAX_ITEMS) or CAPS[name]["items"]
    start = 0
    if args.get("cursor") not in (None, ""):
        try:
            start = int(str(args["cursor"]))
        except ValueError:
            raise ValueError("VALIDATION_ERROR: invalid cursor") from None
    page = items[start:start + limit]
    truncated = start + limit < len(items)
    if not truncated and start == 0 and "limit" not in args and "cursor" not in args:
        return items
    return {"items": page, "total": len(items), "returned": len(page), "truncated": truncated,
            "next_cursor": str(start + limit) if truncated else None}


def cap_text(name: str, result: dict, field: str, args: dict) -> dict:
    """Cap the text in `result[field]` at `max_chars` from `offset`."""
    text = result.get(field)
    if not isinstance(text, str):
        return result
    max_chars = _int(args, "max_chars", CAPS[name]["chars"], MAX_CHARS) or CAPS[name]["chars"]
    offset = _int(args, "offset", 0, len(text))
    piece = text[offset:offset + max_chars]
    out = dict(result)
    out[field] = piece
    end = offset + len(piece)
    if offset or end < len(text):
        out.update({"offset": offset, "total_chars": len(text), "truncated": end < len(text),
                    "next_offset": end if end < len(text) else None})
    return out


def confirm_token(name: str, preview: dict) -> str:
    """A token bound to what the dry run showed: it stops matching if the note or its links change."""
    blob = json.dumps({"tool": name, **preview}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
