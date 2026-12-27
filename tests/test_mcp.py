"""MCP JSON-RPC protocol tests."""

from __future__ import annotations

import io
import json
from pathlib import Path

from agent_memory_mcp.server import McpServer, serve_stdio
from agent_memory_mcp.store import MemoryStore


def _rpc(server: McpServer, method: str, params: dict | None = None, msg_id: int = 1) -> dict:
    response = server.handle(
        {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}
    )
    assert response is not None
    return response


def test_initialize_handshake(store: MemoryStore) -> None:
    server = McpServer(store)
    response = _rpc(
        server,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0"},
        },
    )
    result = response["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"]["name"] == "agent-memory-mcp"
    assert "tools" in result["capabilities"]
    assert "resources" in result["capabilities"]
    note = server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert note is None
    assert server.initialized is True


def test_tools_list_contains_required_tools(store: MemoryStore) -> None:
    server = McpServer(store)
    tools = _rpc(server, "tools/list")["result"]["tools"]
    names = {tool["name"] for tool in tools}
    required = {
        "memory_store",
        "memory_search",
        "memory_graph",
        "memory_relate",
        "memory_supersede",
        "memory_context_pack",
        "memory_stats",
        "memory_forget",
    }
    assert required <= names
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"


def test_tool_store_and_search(store: MemoryStore) -> None:
    server = McpServer(store)
    stored = _rpc(
        server,
        "tools/call",
        {
            "name": "memory_store",
            "arguments": {
                "content": "Codex uses config.toml for MCP servers.",
                "memory_type": "fact",
                "title": "Codex MCP config",
                "project": "docs",
                "tags": ["codex"],
            },
        },
    )
    assert stored["result"]["isError"] is False
    payload = json.loads(stored["result"]["content"][0]["text"])
    assert payload["id"].startswith("mem_")

    searched = _rpc(
        server,
        "tools/call",
        {"name": "memory_search", "arguments": {"query": "config.toml Codex", "project": "docs"}},
    )
    results = json.loads(searched["result"]["content"][0]["text"])
    assert results["count"] >= 1


def test_tool_graph_relate_supersede_forget_stats_context(store: MemoryStore) -> None:
    server = McpServer(store)
    stored = json.loads(
        _rpc(
            server,
            "tools/call",
            {
                "name": "memory_store",
                "arguments": {
                    "content": "Use HTTP for remote MCP.",
                    "memory_type": "decision",
                    "title": "Remote transport",
                    "project": "docs",
                },
            },
        )["result"]["content"][0]["text"]
    )
    relate = _rpc(
        server,
        "tools/call",
        {
            "name": "memory_relate",
            "arguments": {
                "source": "Codex",
                "target": "MCP",
                "relation_type": "uses",
                "source_kind": "tool",
                "target_kind": "concept",
                "project": "docs",
            },
        },
    )
    assert relate["result"]["isError"] is False
    graph = json.loads(
        _rpc(
            server,
            "tools/call",
            {"name": "memory_graph", "arguments": {"entity": "Codex", "hops": 1}},
        )["result"]["content"][0]["text"]
    )
    assert graph["entities"]
    superseded = json.loads(
        _rpc(
            server,
            "tools/call",
            {
                "name": "memory_supersede",
                "arguments": {
                    "old_id": stored["id"],
                    "new_content": "Use stdio for local MCP servers.",
                    "reason": "Local clients launch a subprocess.",
                },
            },
        )["result"]["content"][0]["text"]
    )
    assert superseded["new"]["status"] == "active"
    stats = json.loads(
        _rpc(server, "tools/call", {"name": "memory_stats", "arguments": {}})["result"]["content"][0][
            "text"
        ]
    )
    assert stats["memories"] >= 2
    pack = json.loads(
        _rpc(
            server,
            "tools/call",
            {"name": "memory_context_pack", "arguments": {"project": "docs", "token_budget": 800}},
        )["result"]["content"][0]["text"]
    )
    assert pack["markdown"]
    forgotten = json.loads(
        _rpc(
            server,
            "tools/call",
            {"name": "memory_forget", "arguments": {"id": superseded["new"]["id"]}},
        )["result"]["content"][0]["text"]
    )
    assert forgotten["mode"] == "archive"


def test_resources_list_and_read(seeded: MemoryStore) -> None:
    server = McpServer(seeded)
    listed = _rpc(server, "resources/list")["result"]["resources"]
    uris = {item["uri"] for item in listed}
    assert uris == {"memory://stats", "memory://graph", "memory://recent"}
    for uri in uris:
        body = _rpc(server, "resources/read", {"uri": uri})["result"]["contents"][0]
        parsed = json.loads(body["text"])
        assert parsed is not None


def test_unknown_method_and_tool_errors(store: MemoryStore) -> None:
    server = McpServer(store)
    missing = _rpc(server, "nope/method")
    assert missing["error"]["code"] == -32601
    bad_tool = _rpc(server, "tools/call", {"name": "memory_store", "arguments": {"content": ""}})
    assert bad_tool["result"]["isError"] is True


def test_stdio_roundtrip(db_path: Path) -> None:
    store = MemoryStore(db_path)
    stdin = io.BytesIO(
        (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "stdio-test", "version": "0"},
                    },
                }
            )
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            + "\n"
        ).encode("utf-8")
    )
    stdout = io.StringIO()
    serve_stdio(store, stdin=stdin, stdout=stdout)
    store.close()
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    assert lines[0]["result"]["serverInfo"]["name"] == "agent-memory-mcp"
    assert len(lines[1]["result"]["tools"]) >= 8


def test_ping(store: MemoryStore) -> None:
    server = McpServer(store)
    response = _rpc(server, "ping")
    assert response["result"] == {}
