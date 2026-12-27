"""Hybrid FTS5 search, filters, ranking, and graph expansion."""

from __future__ import annotations

from agent_memory_mcp.store import MemoryStore


def test_fts_finds_bugfix(seeded: MemoryStore) -> None:
    results = seeded.search("OperationalError FTS5", project="alpha", graph_expand=False)
    assert results
    assert any(item["memory_type"] == "bugfix" for item in results)
    assert results[0]["score"] > 0


def test_search_project_filter(seeded: MemoryStore) -> None:
    results = seeded.search("dark UI", project="alpha")
    assert all(item["project"] == "alpha" for item in results)
    beta = seeded.search("dark UI", project="beta")
    assert any(item["project"] == "beta" for item in beta)


def test_search_type_and_tag_filters(seeded: MemoryStore) -> None:
    results = seeded.search("SQLite", memory_type="decision", tags=["sqlite"])
    assert results
    assert all(item["memory_type"] == "decision" for item in results)
    assert all("sqlite" in [t.lower() for t in item["tags"]] for item in results)


def test_search_excludes_archived_by_default(seeded: MemoryStore) -> None:
    target = seeded.search("Local-first", project="alpha")[0]
    seeded.forget(target["id"], mode="archive")
    results = seeded.search("Local-first", project="alpha")
    assert all(item["id"] != target["id"] for item in results)
    archived = seeded.search("Local-first", project="alpha", status="archived")
    assert any(item["id"] == target["id"] for item in archived)


def test_empty_query_returns_recent(seeded: MemoryStore) -> None:
    results = seeded.search("", project="alpha", limit=5)
    assert results
    assert all(item["status"] == "active" for item in results)


def test_importance_influences_ranking(store: MemoryStore) -> None:
    store.store_memory(
        "shared keyword pineapple ranking",
        "fact",
        title="low importance pineapple",
        importance=0.1,
        auto_extract=False,
    )
    store.store_memory(
        "shared keyword pineapple ranking",
        "fact",
        title="high importance pineapple",
        importance=0.99,
        auto_extract=False,
    )
    results = store.search("pineapple ranking", graph_expand=False, limit=2)
    assert results[0]["title"] == "high importance pineapple"


def test_graph_expansion_pulls_neighbor_memory(seeded: MemoryStore) -> None:
    # Query matches the WAL decision; FTS5 bugfix is linked SQLite -> FTS5.
    results = seeded.search("WAL concurrent readers", project="alpha", graph_expand=True, hops=2, limit=10)
    types = {item["memory_type"] for item in results}
    assert "decision" in types
    # Neighbor expansion should be able to surface the related bugfix.
    assert "bugfix" in types or any("FTS5" in item["content"] for item in results)


def test_score_breakdown_present(seeded: MemoryStore) -> None:
    results = seeded.search("SQLite WAL", project="alpha", limit=1)
    breakdown = results[0]["score_breakdown"]
    assert set(breakdown) == {"bm25", "recency", "importance", "graph"}


def test_punctuation_query_does_not_crash(seeded: MemoryStore) -> None:
    results = seeded.search('WAL: "mode"?', project="alpha")
    assert isinstance(results, list)
