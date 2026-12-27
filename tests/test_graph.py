"""Knowledge-graph traversal tests."""

from __future__ import annotations

from agent_memory_mcp.store import MemoryStore


def test_one_hop_neighborhood(seeded: MemoryStore) -> None:
    graph = seeded.graph("SQLite", hops=1, project="alpha")
    names = {entity["name"] for entity in graph["entities"]}
    assert "SQLite" in names
    assert "FTS5" in names or "alpha" in names
    assert graph["nodes"]
    assert graph["edges"]


def test_two_hop_expands_further(seeded: MemoryStore) -> None:
    one = seeded.graph("alpha", hops=1, project="alpha")
    two = seeded.graph("alpha", hops=2, project="alpha")
    assert len(two["entities"]) >= len(one["entities"])
    hops = {entity["hop"] for entity in two["entities"]}
    assert 0 in hops


def test_unknown_entity_returns_empty_graph(store: MemoryStore) -> None:
    graph = store.graph("does-not-exist", hops=1)
    assert graph["nodes"] == []
    assert graph["edges"] == []


def test_project_wide_graph(seeded: MemoryStore) -> None:
    graph = seeded.graph(project="alpha", hops=2)
    assert graph["entities"]
    memory_nodes = [node for node in graph["nodes"] if node["kind"] == "memory"]
    assert memory_nodes


def test_relate_updates_weight(store: MemoryStore) -> None:
    first = store.relate("A", "B", "uses", weight=0.2)
    second = store.relate("A", "B", "uses", weight=0.9)
    assert first["id"] == second["id"]
    assert second["weight"] == 0.9
