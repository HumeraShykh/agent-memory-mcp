"""Export and import helpers: JSON, Markdown context packs, and graph JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_memory_mcp.store import MemoryStore, utcnow


def to_json(payload: dict[str, Any], *, indent: int = 2) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"


def export_json(store: MemoryStore) -> dict[str, Any]:
    return store.export_payload()


def export_graph(store: MemoryStore, *, project: str | None = None) -> dict[str, Any]:
    graph = store.graph(project=project, hops=2, limit=1000)
    return {
        "format": "agent-memory-mcp-graph",
        "version": 1,
        "exported_at": utcnow(),
        "project": project or "",
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "memories": graph["memories"],
        "entities": graph["entities"],
        "stats": {
            "nodes": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "memories": len(graph["memories"]),
            "entities": len(graph["entities"]),
        },
    }


def export_markdown(
    store: MemoryStore,
    *,
    project: str | None = None,
    title: str | None = None,
) -> str:
    stats = store.stats()
    memories = store.list_memories(project=project, status="active", limit=500)
    heading = title or (
        f"Agent memory context pack — {project}" if project else "Agent memory context pack"
    )
    lines = [
        f"# {heading}",
        "",
        f"_Exported {utcnow()} from `{stats['db_path']}`._",
        "",
        f"- Active memories in this pack: **{len(memories)}**",
        f"- Entities: **{stats['entities']}** · Relations: **{stats['relations']}**",
        "",
    ]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for memory in memories:
        by_type.setdefault(memory["memory_type"], []).append(memory)

    order = [
        "guardrail",
        "preference",
        "architecture",
        "decision",
        "bugfix",
        "tool_outcome",
        "fact",
        "episode",
    ]
    for memory_type in order:
        group = by_type.get(memory_type) or []
        if not group:
            continue
        lines.append(f"## {memory_type.replace('_', ' ').title()}")
        lines.append("")
        for memory in group:
            tags = ", ".join(memory["tags"]) if memory["tags"] else "—"
            lines.append(f"### {memory['title']}")
            lines.append("")
            lines.append(
                f"- id: `{memory['id']}` · importance: {memory['importance']:.2f} · tags: {tags}"
            )
            if memory["project"]:
                lines.append(f"- project: `{memory['project']}`")
            lines.append("")
            lines.append(memory["content"].rstrip())
            lines.append("")
    if not memories:
        lines.append("_No active memories matched this export._")
        lines.append("")
    lines.append("---")
    lines.append("Paste this pack into an agent prompt or `AGENTS.md` to restore session context.")
    lines.append("")
    return "\n".join(lines)


def write_export(
    store: MemoryStore,
    destination: str | Path,
    *,
    fmt: str = "json",
    project: str | None = None,
) -> Path:
    path = Path(destination).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = fmt.lower()
    if fmt == "json":
        path.write_text(to_json(export_json(store)), encoding="utf-8")
    elif fmt in {"md", "markdown"}:
        path.write_text(export_markdown(store, project=project), encoding="utf-8")
    elif fmt == "graph":
        path.write_text(to_json(export_graph(store, project=project)), encoding="utf-8")
    else:
        raise ValueError("format must be json, markdown, or graph")
    return path


def load_json_file(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
