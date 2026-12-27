"""Supersede, consolidate, and history tests."""

from __future__ import annotations

import pytest

from agent_memory_mcp.store import MemoryStore


def test_supersede_preserves_history(store: MemoryStore) -> None:
    old = store.store_memory(
        "Use DELETE journal mode.",
        "decision",
        title="Journal mode",
        project="alpha",
        importance=0.7,
    )
    result = store.supersede_memory(
        old["id"],
        "Use WAL journal mode for concurrent readers.",
        "DELETE mode blocked readers during writes.",
    )
    assert result["old"]["status"] == "superseded"
    assert result["old"]["superseded_by"] == result["new"]["id"]
    assert result["new"]["status"] == "active"
    assert "WAL" in result["new"]["content"]
    active = store.search("journal mode", project="alpha")
    assert all(item["id"] != old["id"] for item in active)
    superseded = store.list_memories(project="alpha", status="superseded")
    assert any(item["id"] == old["id"] for item in superseded)


def test_cannot_supersede_twice(store: MemoryStore) -> None:
    old = store.store_memory("v1", "fact", title="versioned")
    store.supersede_memory(old["id"], "v2", "updated")
    with pytest.raises(ValueError, match="already superseded"):
        store.supersede_memory(old["id"], "v3", "again")


def test_supersede_missing_id(store: MemoryStore) -> None:
    with pytest.raises(KeyError):
        store.supersede_memory("mem_missing", "x", "nope")


def test_consolidate_archives_duplicates(store: MemoryStore) -> None:
    store.store_memory(
        "Always quote FTS5 tokens before MATCH.",
        "bugfix",
        title="Quote FTS tokens",
        project="alpha",
        importance=0.9,
        auto_extract=False,
    )
    store.store_memory(
        "Always quote FTS5 tokens before MATCH.",
        "bugfix",
        title="Quote FTS tokens",
        project="alpha",
        importance=0.4,
        auto_extract=False,
    )
    report = store.consolidate(project="alpha")
    assert report["examined"] >= 2
    assert report["archived"]
    active = store.list_memories(project="alpha", status="active")
    titles = [item["title"] for item in active]
    assert titles.count("Quote FTS tokens") == 1


def test_consolidate_dry_run_does_not_archive(store: MemoryStore) -> None:
    store.store_memory("dup content here", "fact", title="Dup", auto_extract=False)
    store.store_memory("dup content here", "fact", title="Dup", auto_extract=False)
    report = store.consolidate(dry_run=True)
    assert report["dry_run"] is True
    assert report["archived"]
    assert len(store.list_memories(status="active", limit=10)) == 2
