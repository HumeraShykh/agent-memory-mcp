"""Shared fixtures for agent-memory-mcp tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_memory_mcp.store import MemoryStore


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "memory.db"


@pytest.fixture()
def store(db_path: Path) -> MemoryStore:
    memory = MemoryStore(db_path)
    yield memory
    memory.close()


@pytest.fixture()
def seeded(store: MemoryStore) -> MemoryStore:
    store.store_memory(
        "Use SQLite WAL mode for concurrent agent readers.",
        "decision",
        title="SQLite WAL mode",
        project="alpha",
        tags=["sqlite", "storage"],
        importance=0.9,
        entities=[{"name": "SQLite", "kind": "tool"}, {"name": "alpha", "kind": "repo"}],
        relations=[
            {
                "source": "alpha",
                "target": "SQLite",
                "relation_type": "depends_on",
                "source_kind": "repo",
                "target_kind": "tool",
            }
        ],
    )
    store.store_memory(
        "FTS5 MATCH queries must quote tokens or punctuation raises OperationalError.",
        "bugfix",
        title="Sanitize FTS5 queries",
        project="alpha",
        tags=["fts5", "search"],
        importance=0.8,
        entities=[{"name": "FTS5", "kind": "concept"}, {"name": "bug-fts5", "kind": "bug"}],
        relations=[
            {
                "source": "bug-fts5",
                "target": "FTS5",
                "relation_type": "fixes",
                "source_kind": "bug",
                "target_kind": "concept",
            }
        ],
    )
    store.store_memory(
        "Never send memory off-device. Local-first is a hard guardrail.",
        "guardrail",
        title="Local-first only",
        project="alpha",
        tags=["privacy"],
        importance=1.0,
        entities=[{"name": "alpha", "kind": "repo"}],
    )
    store.store_memory(
        "Prefer dark UI chrome in the 3D graph.",
        "preference",
        title="Dark graph UI",
        project="beta",
        tags=["ui"],
        importance=0.4,
    )
    store.relate("SQLite", "FTS5", "uses", source_kind="tool", target_kind="concept", project="alpha")
    return store
