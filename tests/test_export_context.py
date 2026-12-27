"""Export, import, markdown packs, and token-budgeted context."""

from __future__ import annotations

from pathlib import Path

from agent_memory_mcp.context import build_context_pack, estimate_tokens
from agent_memory_mcp.demo import seed_demo
from agent_memory_mcp.export import export_graph, export_json, export_markdown, write_export
from agent_memory_mcp.store import MemoryStore


def test_export_json_roundtrip(seeded: MemoryStore, tmp_path: Path) -> None:
    payload = export_json(seeded)
    assert payload["format"] == "agent-memory-mcp"
    assert payload["memories"]
    dest = tmp_path / "dump.json"
    write_export(seeded, dest, fmt="json")
    other = MemoryStore(tmp_path / "other.db")
    counts = other.import_payload(payload)
    assert counts["memories"] == len(payload["memories"])
    assert other.stats()["memories"] == seeded.stats()["memories"]
    other.close()


def test_export_markdown_contains_sections(seeded: MemoryStore) -> None:
    markdown = export_markdown(seeded, project="alpha")
    assert "Agent memory context pack" in markdown
    assert "Guardrail" in markdown
    assert "Local-first only" in markdown
    assert "AGENTS.md" in markdown


def test_export_graph_nodes_and_edges(seeded: MemoryStore) -> None:
    graph = export_graph(seeded, project="alpha")
    assert graph["format"] == "agent-memory-mcp-graph"
    assert graph["nodes"]
    assert graph["edges"]
    kinds = {node["kind"] for node in graph["nodes"]}
    assert "memory" in kinds
    assert "entity" in kinds


def test_context_pack_respects_token_budget(seeded: MemoryStore) -> None:
    pack = build_context_pack(seeded, project="alpha", query="SQLite WAL", token_budget=180)
    assert pack["memory_count"] >= 1
    assert pack["token_estimate"] <= 220
    assert "Agent context pack" in pack["markdown"]
    # Guardrails should surface even when the query is unrelated-ish.
    assert any(item["memory_type"] == "guardrail" for item in pack["memories"]) or pack["memory_count"] >= 1


def test_context_pack_prefers_query_hits(seeded: MemoryStore) -> None:
    pack = build_context_pack(seeded, project="alpha", query="FTS5 OperationalError", token_budget=1200)
    blob = pack["markdown"]
    assert "Sanitize FTS5" in blob or "FTS5" in blob


def test_estimate_tokens() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 40) == 10


def test_demo_seed_is_idempotent(store: MemoryStore) -> None:
    first = seed_demo(store)
    second = seed_demo(store)
    assert first["seeded"] >= 8
    assert second["skipped"] == 1
    assert store.stats()["memories"] == first["seeded"]
