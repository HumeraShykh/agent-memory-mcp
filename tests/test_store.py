"""Store, schema, entity, and stats tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_memory_mcp.extract import extract_entities, infer_kind
from agent_memory_mcp.schema import default_db_path, fts5_available
from agent_memory_mcp.store import MemoryStore, fts_match_query


def test_fts5_available() -> None:
    assert fts5_available() is True


def test_init_creates_wal_database(store: MemoryStore, db_path: Path) -> None:
    assert db_path.exists()
    mode = store.conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() == "wal"
    tables = {
        row[0]
        for row in store.conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
    }
    assert "memories" in tables
    assert "entities" in tables
    assert "relations" in tables
    assert "memory_entities" in tables


def test_store_typed_memory(store: MemoryStore) -> None:
    memory = store.store_memory(
        "Adopt hybrid search for recall.",
        "architecture",
        title="Hybrid search",
        project="alpha",
        tags=["search", "fts5"],
        importance=0.77,
    )
    assert memory["id"].startswith("mem_")
    assert memory["memory_type"] == "architecture"
    assert memory["status"] == "active"
    assert memory["tags"] == ["search", "fts5"]
    loaded = store.get_memory(memory["id"], touch=False)
    assert loaded is not None
    assert loaded["content"].startswith("Adopt hybrid")


def test_rejects_unknown_memory_type(store: MemoryStore) -> None:
    with pytest.raises(ValueError, match="Unknown memory_type"):
        store.store_memory("nope", "wishlist")


def test_auto_extracts_entities(store: MemoryStore) -> None:
    memory = store.store_memory(
        "Fixed `MemoryStore` in src/agent_memory_mcp/store.py after bug-42.",
        "bugfix",
        title="Store path bug",
        project="alpha",
    )
    names = {entity["name"] for entity in memory["entities"]}
    assert "MemoryStore" in names
    assert any(name.endswith("store.py") for name in names)


def test_explicit_entities_and_relations(store: MemoryStore) -> None:
    memory = store.store_memory(
        "Cursor talks MCP over stdio.",
        "fact",
        title="Cursor MCP transport",
        project="alpha",
        entities=[{"name": "Cursor", "kind": "tool"}, {"name": "MCP", "kind": "concept"}],
        relations=[
            {
                "source": "Cursor",
                "target": "MCP",
                "relation_type": "uses",
                "source_kind": "tool",
                "target_kind": "concept",
            }
        ],
        auto_extract=False,
    )
    assert {e["name"] for e in memory["entities"]} == {"Cursor", "MCP"}
    graph = store.graph("Cursor", hops=1, project="alpha")
    rel_types = {rel["relation_type"] for rel in graph["relations"]}
    assert "uses" in rel_types


def test_upsert_entity_is_idempotent(store: MemoryStore) -> None:
    first = store.upsert_entity("SQLite", "tool", "alpha")
    second = store.upsert_entity("sqlite", "tool", "alpha")
    assert first["id"] == second["id"]


def test_forget_archive_and_delete(store: MemoryStore) -> None:
    memory = store.store_memory("temporary note", "fact", title="temp")
    archived = store.forget(memory["id"], mode="archive")
    assert archived["memory"]["status"] == "archived"
    gone = store.store_memory("delete me", "fact", title="gone")
    result = store.forget(gone["id"], mode="delete")
    assert result["deleted"] is True
    assert store.get_memory(gone["id"], touch=False) is None


def test_stats_counts(seeded: MemoryStore) -> None:
    stats = seeded.stats()
    assert stats["memories"] >= 4
    assert stats["entities"] >= 3
    assert stats["relations"] >= 2
    assert stats["by_type"]["decision"] >= 1
    assert stats["by_project"]["alpha"] >= 3
    assert stats["db_size_bytes"] > 0


def test_default_db_path_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target = tmp_path / "custom.db"
    monkeypatch.setenv("AGENT_MEMORY_DB", str(target))
    assert default_db_path() == target


def test_extract_helpers() -> None:
    entities = extract_entities("Use `Claude Code` with src/app.py and MemoryStore")
    names = {item["name"] for item in entities}
    assert "Claude Code" in names
    assert infer_kind("src/app.py") == "file"
    assert infer_kind("bug-12") == "bug"


def test_fts_match_query_quotes_tokens() -> None:
    expr = fts_match_query('WAL "mode" sqlite')
    assert '"WAL"' in expr
    assert "OR" in expr
    assert fts_match_query("???") == ""
