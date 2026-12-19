"""MCP server over stdio — JSON-RPC 2.0 newline-delimited transport."""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from . import surface, textout

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mosaix-mcp", "version": "2.1.3"}

# Instructions sent to the AI on initialize — teaches the Mosaix Format rules
# so the AI can write conformant notes without reading the spec externally.
SERVER_INSTRUCTIONS = """\
Mosaix Format vault server. ALWAYS load the "mosaix" skill before writing notes — it has the full rules.

Quick ref (the skill has details):
- Frontmatter REQUIRED: title, updated (YYYY-MM-DD), tags (list), summary (120-240 chars, declarative), keywords (6-8 terms), entities ({name,type} list), links (wikilink targets), rev (12 hex).
- Optional: id (ULID), question (ends with ?), origin, as_of, type, status, relations, fragments.
- Dossiers (§6.1): notes in _dossier/ with a `dossier` map (kind, criterion.description, basis — `origin` before 2.0) that gather notes by a criterion; members + added - excluded = fragments. Never remove an entry from `excluded`. Start a cross-note question from list_dossiers / read_dossier.
- Types: atomic (default), moc, synthesis, document, meta, ledger, log.
- Vault needs: _meta/Conventions.md (type:meta, mosaix:"1.3"), _meta/Open questions.md (type:ledger), at least one MOC.
- Rules: one idea per note (R1), no orphans (R3), supersede don't delete (R7).
- Italian aliases accepted: titolo, riassunto, parole_chiave, aggiornato, domanda, entita, tipo, stato.
- Always run check after writing. Call switch_vault first if no vault is loaded.
"""

TOOLS = [
    {
        "name": "switch_vault",
        "description": (
            "Load or switch to a different Mosaix vault. "
            "Re-indexes the vault at the given path. All subsequent tool calls operate on this vault."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "vault_path": {
                    "type": "string",
                    "description": "Absolute path to the vault directory.",
                }
            },
            "required": ["vault_path"],
        },
    },
    {
        "name": "reindex",
        "description": (
            "Rebuild the in-memory index from disk. The server indexes once at switch_vault and "
            "updates it only for notes it writes itself: after external writes, or after R7 "
            "creates a superseded copy, check/search/list_notes describe a stale vault until "
            "reindex is called."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "history",
        "description": (
            "Version chain of a note, following the R7 supersession arcs backwards and "
            "forwards. Returns metadata only (id, updated, status, title) — read the bodies "
            "with read_note. Cheap by design: the chain costs a few hundred bytes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Vault-relative path or stem"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "read_note",
        "description": (
            "Read a Mosaix note: frontmatter, body, path, version. view lite: body, source and "
            "disagreeing values as text, then a last line `version <hash>` for if_version."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path from vault root (e.g. 'spec/§3 The note.md') or just stem name.",
                },
                "view": {"type": "string", "enum": ["full", "lite"], "default": "full"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_note",
        "description": (
            "Write a validated Mosaix note. Requires server started with --writable. "
            "Validates §10 rules and the vault (unique id, links that resolve) before writing; "
            "nothing is written if a check fails. Writes are atomic. If the file already exists, applies R7 "
            "(rename the old file with _superseded suffix and mark it superseded) unless "
            "supersede is false, in which case the file is overwritten in place."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative path from vault root"},
                "frontmatter": {"type": "object", "description": "Note frontmatter as a JSON object"},
                "body": {"type": "string", "description": "Note body (Markdown, without frontmatter block)"},
                "supersede": {"type": "boolean", "default": True,
                              "description": "Keep the previous version as *_superseded (R7). "
                                             "false overwrites in place, for corrections that "
                                             "do not deserve a version."},
                "if_version": {"type": "string",
                               "description": "The `version` returned by read_note. If the file changed since, "
                                              "the server refuses with CONFLICT and writes nothing."},
                "allow_unresolved_links": {"type": "boolean", "default": False,
                                           "description": "Accept links and wikilinks to notes that do not "
                                                          "exist yet (a draft written in several steps). "
                                                          "A duplicate id is refused anyway."},
            },
            "required": ["path", "frontmatter", "body"],
        },
    },
    {
        "name": "move_note",
        "description": (
            "Move or rename a note. The server rewrites every incoming wikilink and `links` "
            "entry that pointed to the old name. The destination must not already exist. "
            "All or nothing: if a step fails, every file is put back. "
            "Does not version the note (use write_note for that)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"type": "string", "description": "Current vault-relative path or stem"},
                "to": {"type": "string", "description": "Target vault-relative path; must not exist"},
                "if_version": {"type": "string",
                               "description": "The `version` returned by read_note. If the file changed since, "
                                              "the server refuses with CONFLICT and writes nothing."},
            },
            "required": ["from", "to"],
        },
    },
    {
        "name": "delete_note",
        "description": (
            "Delete a note from the vault. If other notes link to it, the server refuses "
            "unless force is true. Per R7, prefer marking a note as status: superseded over "
            "deleting it: deletion is not recoverable."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Vault-relative path or stem"},
                "force": {"type": "boolean", "default": False,
                          "description": "Delete even if incoming links exist."},
                "if_version": {"type": "string",
                               "description": "The `version` returned by read_note. If the file changed since, "
                                              "the server refuses with CONFLICT and writes nothing."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "search",
        "description": (
            "Case-insensitive search across vault notes. First the notes the query names by title, "
            "`id` or a code such as AB-1234/5 (`match`: title, id or code), then a text ranking over "
            "summary + keywords + title. Returns up to 20 results."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "field": {
                    "type": "string",
                    "description": "Restrict to one field: summary, keywords, entities, title, body",
                    "enum": ["summary", "keywords", "entities", "title", "body"],
                },
                "include_superseded": {"type": "boolean", "default": False,
                                       "description": "Include retired notes (status: superseded). "
                                                      "Excluded by default: they are history."},
                "format": {"type": "string", "enum": ["json", "text"], "default": "json",
                           "description": "text: lines to read; json: for programs"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "compose",
        "description": (
            "Assemble a composed document (type: document) or a dossier (§6.1) from its fragments. "
            "Supports three modes: 'text' (default), 'structure', and 'file'. "
            "Returns the concatenated body text and the list of fragment paths."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path or stem of the document note"},
                "mode": {"type": "string", "enum": ["text", "structure", "file"], "default": "text", "description": "Mode of composition: text, structure, or file"},
                "fragments": {"type": "array", "items": {"type": "string"}, "description": "Optional list of stems to compose; if provided, only these fragments are used"}
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_dossiers",
        "description": (
            "List the vault's dossiers (§6.1): notes that gather other notes by a saved criterion. "
            "Returns path, title, kind, basis (also as `origin`, its 1.x name), criterion, number of notes and whether the dossier is stale."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"kind": {"type": "string", "description": "Optional: only dossiers of this kind"}},
        },
    },
    {
        "name": "read_dossier",
        "description": (
            "Read one dossier with its resolved notes (members + added - excluded): title, path, summary "
            "and status of each. Use it as the starting group for a question that spans many notes; "
            "then read_note only the ones you need, or compose the dossier."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path or stem of the dossier note"}},
            "required": ["path"],
        },
    },
    {
        "name": "update_dossier",
        "description": (
            "Change a dossier (§6.1) and save it as a new version: the previous one is kept as *_superseded "
            "with the same id (R7). `members` replaces the computed list; `add` and `exclude` record a person's "
            "choices. fragments and links are recomputed (members + added - excluded). An exclusion is a "
            "decision: use `unexclude` only when a person explicitly asks. The body is never touched."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path or stem of the dossier note"},
                "members": {"type": "array", "items": {"type": "string"},
                            "description": "Optional: the notes that now answer the criterion (replaces members)"},
                "add": {"type": "array", "items": {"type": "string"}, "description": "Notes a person adds by hand"},
                "exclude": {"type": "array", "items": {"type": "string"}, "description": "Notes a person takes out"},
                "unexclude": {"type": "array", "items": {"type": "string"},
                              "description": "Only on a person's explicit request: undo exclusions"},
                "remove_added": {"type": "array", "items": {"type": "string"}, "description": "Undo manual additions"},
                "recompute": {"type": "boolean", "default": False,
                              "description": "Set members to the notes matching criterion.filters now (RFC 0002). "
                                             "Never touches added or excluded."},
                "if_version": {"type": "string",
                               "description": "The `version` returned by read_note. If the dossier changed since, "
                                              "the server refuses with CONFLICT and writes nothing."},
                "criterion": {"type": "string", "description": "Optional: new criterion description"},
                "basis": {"type": "string", "enum": ["document", "model", "owner"]},
                "supersede": {"type": "boolean", "description": "Keep the previous version (default true)"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "check",
        "description": (
            "Run the Mosaix §10 conformance check with the reference checker. Checks against the version "
            "the vault declares (1.x or 2.0) unless target is given. If path is given, returns that note's findings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Optional: relative path for a single-note check. Omit for full vault.",
                },
                "target": {"type": "string", "description": "Optional: check against this version (1.3 or 2.0)"},
            },
        },
    },
    {
        "name": "query",
        "description": (
            "Query the vault as a database (RFC 0002): every condition must hold, list values are "
            "alternatives. Returns rows (path, title, requested fields), never bodies: read the notes "
            "you need with read_note or compose. Superseded notes are left out unless include_superseded. "
            "Use this for exact questions (which notes, how many, about whom, since when); use search "
            "for ranked free-text retrieval."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {
                    "type": "object",
                    "description": (
                        "JSON filter. Keys: types, tags, folders, entities, entity_types, documents, paths, "
                        "links_to, linked_from (lists); relations (list of {from?, type?, to?}); "
                        "where ({column: value} or {column: {op: value}}, ops = != < <= > >= in exists contains; "
                        "columns: id, title, type, status, updated, as_of, origin, question, summary, keywords, "
                        "tags, rev_ok, is_dossier, folder or any frontmatter/domain key); text (all words must "
                        "appear); stale (rev no longer matches body); include_superseded."
                    ),
                },
                "q": {"type": "string",
                      "description": "Alternative to filter, one-line syntax: "
                                     "'type:decision entity:\"Northline Foods\" status:sourced as_of>=2026-01-01 valve'"},
                "fields": {"type": "array", "items": {"type": "string"},
                           "description": "Extra columns per row, e.g. [\"summary\", \"as_of\", \"entities\"]"},
                "order_by": {"type": "string", "description": "Column, '-column' for descending"},
                "limit": {"type": "integer", "default": 50},
                "format": {"type": "string", "enum": ["json", "text"], "default": "json",
                           "description": "text: lines to read; json: for programs"},
            },
        },
    },
    {
        "name": "triples",
        "description": "Typed relations across the vault as (from, type, to, note) rows. Any of from/type/to filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"type": "string"}, "type": {"type": "string"}, "to": {"type": "string"},
                "include_superseded": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "neighbours",
        "description": (
            "What is reachable from a note or an entity within depth hops (1-3): entities and notes, each with "
            "the shortest path that reached it. Edges: relations (typed), mentions (a note names an entity), "
            "links (a note links a note). 'Everything within two hops of X', 'what depends on Y'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "Note (path, name or id) or entity name; a note wins if both exist"},
                "depth": {"type": "integer", "default": 1, "minimum": 1, "maximum": 3},
                "via": {"type": "array", "items": {"type": "string", "enum": ["relations", "mentions", "links"]}},
                "types": {"type": "array", "items": {"type": "string"}, "description": "Relation types to follow"},
                "limit": {"type": "integer", "default": 100},
            },
            "required": ["start"],
        },
    },
    {
        "name": "entities",
        "description": "Entities named in the vault (same name = same entity), with their types and the notes naming them.",
        "inputSchema": {
            "type": "object",
            "properties": {"type": {"type": "string", "description": "Only entities of this type"},
                           "limit": {"type": "integer", "default": 100}},
        },
    },
    {
        "name": "list_notes",
        "description": "List vault notes with optional tag and/or type filter, sorted by updated descending.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tag": {"type": "string", "description": "Filter by tag value"},
                "type": {"type": "string", "description": "Filter by note type (moc, synthesis, document, …)"},
                "include_superseded": {"type": "boolean", "default": False,
                                       "description": "Include retired notes (status: superseded). "
                                                      "Excluded by default: they are history."},
                "format": {"type": "string", "enum": ["json", "text"], "default": "json",
                           "description": "text: lines to read; json: for programs"},
            },
        },
    },
]


SQL_TOOL = {
    "name": "sql",
    "description": (
        "Read-only SQL on the vault index (SQLite; enabled with --allow-sql). Tables: notes(path, id, title, "
        "type, status, updated, as_of, origin, question, summary, rev, rev_ok, superseded, is_meta, is_dossier, "
        "folder, frontmatter), tags(note, tag), keywords(note, keyword), fields(note, key, value), "
        "entities(note, name, name_key, type), relations(note, \"from\", type, \"to\", from_type, to_type, "
        "to_note, note_level), links(src, dst), notes_fts(path, title, summary, keywords, body). "
        "Prefer the query tool: this layout is an implementation detail, not part of the format."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {"statement": {"type": "string"}, "limit": {"type": "integer", "default": 200}},
        "required": ["statement"],
    },
}


class _ToolError(Exception):
    """Errors returned to the client as isError:true tool results."""


class _ServerState:
    """Mutable server state holding the current vault index."""

    def __init__(self, vault_path: Path | None, writable: bool, use_index: bool = False,
                 allow_sql: bool = False, profile: str = "full") -> None:
        self.writable = writable
        self.profile = profile
        self.use_index = use_index or allow_sql
        self.allow_sql = allow_sql
        self.qvault = None   # the query engine's Vault, kept while the vault stays the same
        self.index = None
        self.vault_path: Path | None = None
        if vault_path is not None:
            self.load_vault(vault_path)

    def load_vault(self, vault_path: Path) -> int:
        from .vault import VaultIndex
        vault_path = vault_path.resolve()
        if not vault_path.is_dir():
            raise _ToolError(f"Directory not found: {vault_path}")
        print(f"mosaix-mcp: indexing {vault_path} …", file=sys.stderr)
        self.index = VaultIndex(vault_path)
        self.vault_path = vault_path
        if self.qvault is not None:
            self.qvault.close()
        self.qvault = None
        count = len(self.index)
        mode = "writable" if self.writable else "read-only"
        print(f"mosaix-mcp: ready — {count} notes indexed ({mode})", file=sys.stderr)
        return count

    def require_index(self):
        if self.index is None:
            raise _ToolError("No vault loaded. Call switch_vault first with the path to your vault.")
        return self.index


def _configure_stdio() -> None:
    """Force UTF-8 on the stdio transport.

    On Windows a child process launched without PYTHONIOENCODING/PYTHONUTF8
    inherits the legacy ANSI code page (cp1252) for its pipes. Any response
    containing a character outside that code page ('→', 'à', '×', emoji)
    would then raise UnicodeEncodeError inside _send(), and the client would
    receive a JSON-RPC error instead of the tool result. The same applies in
    the opposite direction: incoming UTF-8 arguments would be decoded as
    cp1252 and arrive mojibake'd.
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass  # stream already detached or not reconfigurable


def run(vault_path: Path | None = None, writable: bool = False, verbose: bool = False,
        use_index: bool = False, allow_sql: bool = False, profile: str = "full") -> None:
    """Optionally index a vault, then serve MCP requests on stdin/stdout until EOF."""
    _configure_stdio()
    state = _ServerState(vault_path, writable, use_index=use_index, allow_sql=allow_sql, profile=profile)
    if profile != "full":
        print(f"mosaix-mcp: {profile} profile — {', '.join(surface.LITE_TOOLS)}", file=sys.stderr)

    if vault_path is None:
        print("mosaix-mcp: started without vault — use switch_vault to load one", file=sys.stderr)

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"mosaix-mcp: JSON parse error: {exc}", file=sys.stderr)
            continue

        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method.startswith("notifications/"):
            continue  # notifications need no response

        try:
            result = _dispatch(method, params, state)
            if req_id is not None:
                _send({"jsonrpc": "2.0", "id": req_id, "result": result})
        except _ToolError as exc:
            if req_id is not None:
                _send({
                    "jsonrpc": "2.0", "id": req_id,
                    "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
                })
        except Exception as exc:
            if verbose:
                traceback.print_exc(file=sys.stderr)
            if req_id is not None:
                _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})


def _send(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def _dispatch(method: str, params: dict, state: _ServerState) -> Any:
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
            "instructions": SERVER_INSTRUCTIONS,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = TOOLS + ([SQL_TOOL] if state.allow_sql else [])
        return {"tools": surface.tool_definitions(tools, state.profile, state.writable)}
    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        return _call_tool(name, args, state)
    raise Exception(f"Method not found: {method}")


def _query_engine():
    """The query engine lives once, in the `mosaix-format` library (RFC 0002 §7). Installed
    package first; from a clone of the repository, the sibling `mosaix-py/src`."""
    try:
        from mosaix import query as engine
        return engine
    except ImportError:
        src = Path(__file__).resolve().parent.parent / "mosaix-py" / "src"
        if (src / "mosaix" / "query").is_dir():
            sys.path.insert(0, str(src))
            from mosaix import query as engine
            return engine
    raise _ToolError("The query tools need the mosaix-format library: pip install 'mosaix-format>=2.1'")


def _qvault(state: _ServerState, engine) -> Any:
    """The library's view of the vault, always on the current files (with --index: only what changed)."""
    if state.qvault is None or state.qvault.root != state.vault_path:
        state.qvault = engine.Vault(state.vault_path, index=state.use_index)
    else:
        state.qvault.refresh()
    return state.qvault


def _read_lib():
    """`mosaix.read`, the text a model is sent (#60); found as the query engine is."""
    _query_engine()
    from mosaix import read
    return read


def _suggest():
    """`mosaix.query.suggest`: what to try when nothing is found."""
    _query_engine()
    from mosaix.query import suggest
    return suggest


def _search_hints(state: _ServerState, text: str) -> list[str]:
    try:
        return _suggest().search_hints(_qvault(state, _query_engine()), text)
    except Exception:   # a hint never fails a search
        return []


def _query_tool(name: str, args: dict, state: _ServerState) -> Any:
    engine = _query_engine()
    try:
        vault = _qvault(state, engine)
        if name in surface.OWN_LIMIT:
            args = surface.clamp_limit(name, args)
        if name == "sql":
            rows = vault.sql(args["statement"])
            limit = int(args["limit"])
            return {"total": len(rows), "returned": min(len(rows), limit), "rows": rows[:limit]}
        if name == "triples":
            return surface.paginate(name, vault.triples(
                from_=args.get("from"), type=args.get("type"), to=args.get("to"),
                include_superseded=bool(args.get("include_superseded", False))), args)
        if name == "neighbours":
            return vault.neighbours(args["start"], depth=int(args.get("depth", 1)), via=args.get("via"),
                                    types=args.get("types"), limit=int(args["limit"]))
        if name == "entities":
            return surface.paginate(name, vault.entities(type=args.get("type")), args)
        query = args.get("filter")
        if query is None and args.get("q"):
            query = engine.parse(args["q"])
        limit = int(args["limit"])
        total = vault.count(query or {})
        fields = [f for f in (args.get("fields") or []) if f != "body"]   # rows, never bodies
        rows = vault.query(query or {}, fields=fields, order_by=args.get("order_by"), limit=limit)
        out = {"total": total, "returned": len(rows), "rows": rows}
        if total == 0:
            hints = _suggest().query_hints(vault, query or {})
            if hints:
                out["suggestions"] = hints   # additive: what to try when nothing matches
        return out
    except engine.QueryError as exc:
        raise _ToolError(f"VALIDATION_ERROR: {exc}") from exc
    except __import__("sqlite3").Error as exc:
        raise _ToolError(f"VALIDATION_ERROR: SQL: {exc}") from exc


def _confirmed(name: str, args: dict, run) -> Any:
    """Two-step destructive call (#35): a dry run with a confirm_token, then the change.
    `run(dry_run)` calls the vault method."""
    confirm = args.get("confirm")
    if confirm is True:
        return run(False)
    preview = run(True)
    token = surface.confirm_token(name, preview)
    if confirm in (None, False, ""):
        return {**preview, "confirm_token": token,
                "message": f"Nothing changed. To apply, call {name} again with confirm: {token!r}."}
    if str(confirm) != token:
        raise _ToolError(f"CONFLICT: the confirm_token does not match what {name} would do now "
                         f"(the note or its links changed). Dry run again: the new token is {token!r}.")
    return run(False)


def _call_tool(name: str, args: dict, state: _ServerState) -> dict:
    if state.profile == "lite" and name not in surface.LITE_TOOLS:
        raise _ToolError(f"PERMISSION_DENIED: {name} is not in the lite profile "
                         f"({', '.join(surface.LITE_TOOLS)}). Restart without --profile lite.")
    text = None   # format: text / view: lite answer as plain text (#60)
    extra = None  # a second text block after an empty JSON list: what to try
    try:
        if name in ("search", "query", "list_notes"):
            as_text = textout.check(args, "format", textout.FORMATS) == "text"
        if name == "switch_vault":
            vault_path = Path(args["vault_path"])
            count = state.load_vault(vault_path)
            result = {
                "vault": str(state.vault_path),
                "notes_indexed": count,
                "writable": state.writable,
            }
        elif name == "reindex":
            if state.vault_path is None:
                raise _ToolError("No vault loaded. Call switch_vault first with the path to your vault.")
            count = state.load_vault(state.vault_path)
            result = {"vault": str(state.vault_path), "notes_indexed": count, "reindexed": True}
        elif name == "history":
            index = state.require_index()
            result = index.history(args["path"])
        elif name == "read_note":
            index = state.require_index()
            if textout.check(args, "view", textout.VIEWS) == "lite":
                note = index.read_note(args["path"])
                lite = textout.lite_note(_read_lib(), _qvault(state, _query_engine()), note["path"])
                capped = surface.cap_text(name, {"body": lite}, "body", args)
                text = capped["body"]
                if capped.get("truncated"):
                    text += f"\n[{capped['total_chars']} characters; more with offset {capped['next_offset']}]"
                text += f"\nversion {note['version']}"   # what write_note takes as if_version
            else:
                result = surface.cap_text(name, index.read_note(args["path"]), "body", args)
        elif name == "write_note":
            if not state.writable:
                raise _ToolError("Server is read-only. Restart with --writable to enable writes.")
            index = state.require_index()
            result = index.write_note(args["path"], args["frontmatter"], args["body"],
                                      supersede=args.get("supersede", True),
                                      if_version=args.get("if_version"),
                                      allow_unresolved_links=bool(args.get("allow_unresolved_links", False)))
        elif name == "move_note":
            if not state.writable:
                raise _ToolError("Server is read-only. Restart with --writable to enable writes.")
            index = state.require_index()
            result = _confirmed(name, args, lambda dry: index.move_note(
                args["from"], args["to"], if_version=args.get("if_version"), dry_run=dry))
        elif name == "delete_note":
            if not state.writable:
                raise _ToolError("Server is read-only. Restart with --writable to enable writes.")
            index = state.require_index()
            result = _confirmed(name, args, lambda dry: index.delete_note(
                args["path"], force=bool(args.get("force", False)), if_version=args.get("if_version"),
                dry_run=dry))
        elif name == "search":
            index = state.require_index()
            result = surface.paginate(name, index.search(
                args["query"], field=args.get("field"),
                include_superseded=bool(args.get("include_superseded", False))), args)
            hints = []
            if not (result["items"] if isinstance(result, dict) else result) and not args.get("cursor"):
                hints = _search_hints(state, args["query"])
                if hints and isinstance(result, dict):
                    result["suggestions"] = hints
            if as_text:
                text = textout.listing(_read_lib(), result, exact=args["query"])
                text = "\n".join([text] + [f"try: {h}" for h in hints])
            elif hints and not isinstance(result, dict):
                # a bare list stays a bare list for clients that parse it: the hints follow as text
                extra = "No notes found. " + " ".join(f"Try: {h}." for h in hints)
        elif name == "compose":
            index = state.require_index()
            mode = args.get("mode", "text")
            fragments = args.get("fragments")
            result = surface.cap_text(name, index.compose(args["path"], mode, fragments), "composed_text", args)
        elif name == "list_dossiers":
            index = state.require_index()
            result = surface.paginate(name, index.list_dossiers(kind=args.get("kind")), args)
        elif name == "read_dossier":
            index = state.require_index()
            result = index.read_dossier(args["path"])
        elif name == "update_dossier":
            if not state.writable:
                raise _ToolError("Server is read-only. Restart with --writable to enable writes.")
            index = state.require_index()
            result = index.update_dossier(
                args["path"], add=args.get("add"), exclude=args.get("exclude"), members=args.get("members"),
                unexclude=args.get("unexclude"), remove_added=args.get("remove_added"),
                criterion=args.get("criterion"), basis=args.get("basis"),
                supersede=bool(args.get("supersede", True)), recompute=bool(args.get("recompute", False)),
                if_version=args.get("if_version"))
        elif name == "check":
            index = state.require_index()
            result = index.check(args.get("path"), target=args.get("target"))
        elif name == "sql" and not state.allow_sql:
            raise _ToolError("PERMISSION_DENIED: sql is disabled. Restart with --allow-sql.")
        elif name in ("query", "triples", "entities", "neighbours", "sql"):
            state.require_index()
            result = _query_tool(name, args, state)
            if name == "query" and as_text:
                text = textout.query_rows(_read_lib(), result)
        elif name == "list_notes":
            index = state.require_index()
            result = surface.paginate(name, index.list_notes(
                tag=args.get("tag"), note_type=args.get("type"),
                include_superseded=bool(args.get("include_superseded", False))), args)
            if as_text:
                text = textout.listing(_read_lib(), result)
        else:
            raise _ToolError(f"Unknown tool: {name}")
    except _ToolError:
        raise
    except (KeyError, ValueError) as exc:
        raise _ToolError(str(exc)) from exc

    if text is not None:
        return {"content": [{"type": "text", "text": text}]}
    content = [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}]
    if extra:
        content.append({"type": "text", "text": extra})
    return {"content": content}
