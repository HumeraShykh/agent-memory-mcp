"""MCP JSON-RPC 2.0 stdio server for agent-memory-mcp.

Implements the Model Context Protocol over newline-delimited JSON (the stdio
transport in the MCP spec). Content-Length framing is accepted as a fallback
for clients that still speak LSP-style headers.
"""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any, BinaryIO, TextIO

from agent_memory_mcp import __version__
from agent_memory_mcp.context import build_context_pack
from agent_memory_mcp.export import export_graph
from agent_memory_mcp.schema import ENTITY_KINDS, MEMORY_TYPES, RELATION_TYPES
from agent_memory_mcp.store import MemoryStore

PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

SERVER_INFO = {
    "name": "agent-memory-mcp",
    "title": "Agent Memory MCP",
    "version": __version__,
}

INSTRUCTIONS = (
    "Local-first persistent memory for coding agents. Store typed memories "
    "(decision, architecture, bugfix, fact, preference, episode, tool_outcome, "
    "guardrail), search with hybrid FTS5 + graph recall, supersede stale "
    "decisions, and request a token-budgeted context pack at the start of a session."
)


def _tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


TOOLS: list[dict[str, Any]] = [
    _tool(
        "memory_store",
        "Store a typed memory. Auto-extracts entities, attaches them to the knowledge graph, and scopes by project.",
        {
            "content": {"type": "string", "description": "Memory body. Be specific and self-contained."},
            "memory_type": {
                "type": "string",
                "enum": list(MEMORY_TYPES),
                "description": "Structured memory type.",
            },
            "title": {"type": "string", "description": "Short title. Defaults to the first line of content."},
            "project": {"type": "string", "description": "Project or repo namespace."},
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional tags.",
            },
            "importance": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "0-1 importance weight used in hybrid ranking.",
            },
            "entities": {
                "type": "array",
                "description": "Optional entities to attach. Strings or {name, kind} objects.",
                "items": {},
            },
            "relations": {
                "type": "array",
                "description": "Optional relations: {source, target, relation_type, weight}.",
                "items": {"type": "object"},
            },
            "auto_extract": {
                "type": "boolean",
                "description": "Extract entities from title/content. Default true.",
            },
        },
        ["content", "memory_type"],
    ),
    _tool(
        "memory_search",
        "Hybrid recall: FTS5 BM25 + recency decay + importance + 1-hop/2-hop graph expansion.",
        {
            "query": {"type": "string", "description": "Free-text query. Empty lists recent memories."},
            "project": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "memory_type": {"type": "string", "enum": list(MEMORY_TYPES)},
            "status": {"type": "string", "enum": ["active", "superseded", "archived"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            "graph_expand": {"type": "boolean"},
            "hops": {"type": "integer", "enum": [1, 2]},
        },
    ),
    _tool(
        "memory_graph",
        "Traverse an entity neighborhood and return the connected subgraph (entities, relations, memories).",
        {
            "entity": {"type": "string", "description": "Entity name or id. Omit for a project-wide graph."},
            "hops": {"type": "integer", "enum": [1, 2]},
            "project": {"type": "string"},
            "limit": {"type": "integer"},
        },
    ),
    _tool(
        "memory_relate",
        "Link two entities with a typed relation, creating entities if needed.",
        {
            "source": {"type": "string"},
            "target": {"type": "string"},
            "relation_type": {"type": "string", "enum": list(RELATION_TYPES)},
            "source_kind": {"type": "string", "enum": list(ENTITY_KINDS)},
            "target_kind": {"type": "string", "enum": list(ENTITY_KINDS)},
            "weight": {"type": "number"},
            "project": {"type": "string"},
        },
        ["source", "target", "relation_type"],
    ),
    _tool(
        "memory_supersede",
        "Replace a changed decision or fact while preserving history. Old memory becomes superseded.",
        {
            "old_id": {"type": "string"},
            "new_content": {"type": "string"},
            "reason": {"type": "string"},
            "title": {"type": "string"},
            "memory_type": {"type": "string", "enum": list(MEMORY_TYPES)},
            "importance": {"type": "number"},
        },
        ["old_id", "new_content", "reason"],
    ),
    _tool(
        "memory_context_pack",
        "Generate a compact, token-budgeted markdown briefing for a repo or task.",
        {
            "project": {"type": "string"},
            "query": {"type": "string", "description": "Current task or question."},
            "token_budget": {"type": "integer", "minimum": 128},
            "limit": {"type": "integer"},
        },
    ),
    _tool(
        "memory_stats",
        "Counts by type, project, entities, relations, and database size.",
        {},
    ),
    _tool(
        "memory_forget",
        "Archive (default) or permanently delete a memory by id.",
        {
            "id": {"type": "string"},
            "mode": {"type": "string", "enum": ["archive", "delete"]},
        },
        ["id"],
    ),
]

RESOURCES = [
    {
        "uri": "memory://stats",
        "name": "Memory stats",
        "description": "Counts by type, project, entities, relations, and DB size.",
        "mimeType": "application/json",
    },
    {
        "uri": "memory://graph",
        "name": "Knowledge graph",
        "description": "Full graph JSON with memory and entity nodes plus edges.",
        "mimeType": "application/json",
    },
    {
        "uri": "memory://recent",
        "name": "Recent memories",
        "description": "Most recently updated active memories.",
        "mimeType": "application/json",
    },
]


class McpServer:
    """Stateful MCP server bound to a MemoryStore."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store
        self.initialized = False
        self.client_protocol = PROTOCOL_VERSION

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return _error(None, -32600, "Invalid Request")
        msg_id = message.get("id")
        method = message.get("method")
        if message.get("jsonrpc") != "2.0" or not method:
            if msg_id is None:
                return None
            return _error(msg_id, -32600, "Invalid Request")

        # Notifications have no id.
        is_notification = "id" not in message
        try:
            result = self._dispatch(method, message.get("params") or {})
        except KeyError as exc:
            if is_notification:
                return None
            return _error(msg_id, -32004, str(exc))
        except LookupError as exc:
            if is_notification:
                return None
            return _error(msg_id, -32601, str(exc))
        except ValueError as exc:
            if is_notification:
                return None
            return _error(msg_id, -32602, str(exc))
        except Exception as exc:  # noqa: BLE001 — protocol boundary
            traceback.print_exc(file=sys.stderr)
            if is_notification:
                return None
            return _error(msg_id, -32603, f"Internal error: {exc}")

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if method == "initialize":
            requested = str(params.get("protocolVersion") or PROTOCOL_VERSION)
            self.client_protocol = requested if requested in SUPPORTED_PROTOCOLS else PROTOCOL_VERSION
            return {
                "protocolVersion": self.client_protocol,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "logging": {},
                },
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            }
        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method == "notifications/cancelled":
            return None
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return self._call_tool(params)
        if method == "resources/list":
            return {"resources": RESOURCES}
        if method == "resources/read":
            return self._read_resource(params)
        if method == "resources/templates/list":
            return {"resourceTemplates": []}
        if method == "prompts/list":
            return {"prompts": []}
        raise LookupError(f"Method not found: {method}")

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not name:
            raise ValueError("tools/call requires params.name")
        try:
            payload = self._invoke_tool(str(name), arguments)
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            return {"content": [{"type": "text", "text": text}], "isError": False}
        except (ValueError, KeyError) as exc:
            return {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            }

    def _invoke_tool(self, name: str, args: dict[str, Any]) -> Any:
        if name == "memory_store":
            return self.store.store_memory(
                args.get("content", ""),
                args.get("memory_type", ""),
                title=args.get("title") or "",
                project=args.get("project") or "",
                tags=args.get("tags"),
                importance=float(args.get("importance", 0.5)),
                entities=args.get("entities"),
                relations=args.get("relations"),
                auto_extract=bool(args.get("auto_extract", True)),
            )
        if name == "memory_search":
            results = self.store.search(
                args.get("query") or "",
                project=args.get("project"),
                tags=args.get("tags"),
                memory_type=args.get("memory_type"),
                status=args.get("status", "active"),
                limit=int(args.get("limit", 10)),
                graph_expand=bool(args.get("graph_expand", True)),
                hops=int(args.get("hops", 2)),
            )
            return {"query": args.get("query") or "", "count": len(results), "results": results}
        if name == "memory_graph":
            return self.store.graph(
                args.get("entity"),
                hops=int(args.get("hops", 1)),
                project=args.get("project"),
                limit=int(args.get("limit", 200)),
            )
        if name == "memory_relate":
            return self.store.relate(
                args.get("source", ""),
                args.get("target", ""),
                args.get("relation_type", ""),
                source_kind=args.get("source_kind") or "concept",
                target_kind=args.get("target_kind") or "concept",
                weight=float(args.get("weight", 1.0)),
                project=args.get("project") or "",
            )
        if name == "memory_supersede":
            return self.store.supersede_memory(
                args.get("old_id", ""),
                args.get("new_content", ""),
                args.get("reason", ""),
                title=args.get("title"),
                memory_type=args.get("memory_type"),
                importance=args.get("importance"),
            )
        if name == "memory_context_pack":
            return build_context_pack(
                self.store,
                project=args.get("project"),
                query=args.get("query") or "",
                token_budget=int(args.get("token_budget", 1200)),
                limit=int(args.get("limit", 24)),
            )
        if name == "memory_stats":
            return self.store.stats()
        if name == "memory_forget":
            return self.store.forget(args.get("id", ""), mode=args.get("mode") or "archive")
        raise ValueError(f"Unknown tool: {name}")

    def _read_resource(self, params: dict[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if uri == "memory://stats":
            text = json.dumps(self.store.stats(), ensure_ascii=False, indent=2)
        elif uri == "memory://graph":
            text = json.dumps(export_graph(self.store), ensure_ascii=False, indent=2)
        elif uri == "memory://recent":
            text = json.dumps(self.store.recent(20), ensure_ascii=False, indent=2)
        else:
            raise ValueError(f"Unknown resource: {uri}")
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": text}]}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _read_message(stdin: BinaryIO) -> dict[str, Any] | None:
    """Read one JSON-RPC message from stdin, supporting NDJSON and Content-Length."""
    header_buf = b""
    while True:
        ch = stdin.read(1)
        if not ch:
            return None
        header_buf += ch
        if header_buf.endswith(b"\n"):
            break
        # Content-Length framing starts with 'C' and uses blank-line termination.
        if len(header_buf) > 65536:
            raise ValueError("Header too large")

    first = header_buf.decode("utf-8", errors="replace")
    if first.lower().startswith("content-length:"):
        headers = { "content-length": first.split(":", 1)[1].strip() }
        while True:
            line = b""
            while True:
                ch = stdin.read(1)
                if not ch:
                    return None
                line += ch
                if line.endswith(b"\n"):
                    break
            decoded = line.decode("utf-8", errors="replace").strip()
            if decoded == "":
                break
            if ":" in decoded:
                key, value = decoded.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        length = int(headers.get("content-length") or "0")
        body = stdin.read(length)
        if not body:
            return None
        return json.loads(body.decode("utf-8"))

    line = first.strip()
    if not line:
        return _read_message(stdin)
    return json.loads(line)


def _write_message(stdout: TextIO, message: Any) -> None:
    stdout.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    stdout.flush()


def serve_stdio(store: MemoryStore, stdin: BinaryIO | None = None, stdout: TextIO | None = None) -> None:
    """Run the MCP server on stdio until EOF."""
    server = McpServer(store)
    instream = stdin or sys.stdin.buffer
    outstream = stdout or sys.stdout
    # MCP requires stdout to carry only protocol messages.
    while True:
        try:
            message = _read_message(instream)
        except json.JSONDecodeError as exc:
            _write_message(outstream, _error(None, -32700, f"Parse error: {exc}"))
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"agent-memory-mcp: read error: {exc}", file=sys.stderr)
            break
        if message is None:
            break
        # JSON-RPC batch
        if isinstance(message, list):
            responses = []
            for item in message:
                response = server.handle(item)
                if response is not None:
                    responses.append(response)
            if responses:
                _write_message(outstream, responses)
            continue
        response = server.handle(message)
        if response is not None:
            _write_message(outstream, response)


def run_server(db_path: str | None = None) -> None:
    store = MemoryStore(db_path)
    try:
        serve_stdio(store)
    finally:
        store.close()
