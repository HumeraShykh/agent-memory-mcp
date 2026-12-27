"""Token-budgeted context packs for agent prompts."""

from __future__ import annotations

from typing import Any

from agent_memory_mcp.store import MemoryStore

TYPE_PRIORITY = {
    "guardrail": 0,
    "preference": 1,
    "architecture": 2,
    "decision": 3,
    "bugfix": 4,
    "tool_outcome": 5,
    "fact": 6,
    "episode": 7,
}


def estimate_tokens(text: str) -> int:
    """Cheap token estimate: ~4 characters per token, minimum 1."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _render_memory(memory: dict[str, Any]) -> str:
    tags = ", ".join(memory.get("tags") or [])
    header = f"- **[{memory['memory_type']}] {memory['title']}** (`{memory['id']}`)"
    meta = f"  importance={memory['importance']:.2f}"
    if memory.get("project"):
        meta += f" project={memory['project']}"
    if tags:
        meta += f" tags={tags}"
    body = "  " + memory["content"].strip().replace("\n", "\n  ")
    return f"{header}\n{meta}\n{body}"


def build_context_pack(
    store: MemoryStore,
    *,
    project: str | None = None,
    query: str = "",
    token_budget: int = 1200,
    limit: int = 24,
) -> dict[str, Any]:
    """Assemble a compact briefing an agent can paste into its prompt."""
    token_budget = max(128, int(token_budget))
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def take(memories: list[dict[str, Any]]) -> None:
        for memory in memories:
            if memory["id"] in seen:
                continue
            seen.add(memory["id"])
            selected.append(memory)

    # Always surface standing constraints first.
    take(store.list_memories(project=project, memory_type="guardrail", status="active", limit=8))
    take(store.list_memories(project=project, memory_type="preference", status="active", limit=6))

    if query.strip():
        take(
            store.search(
                query,
                project=project,
                status="active",
                limit=limit,
                graph_expand=True,
                hops=2,
            )
        )
    else:
        take(
            store.search(
                "",
                project=project,
                status="active",
                limit=limit,
                graph_expand=True,
            )
        )

    selected.sort(
        key=lambda m: (
            TYPE_PRIORITY.get(m["memory_type"], 99),
            -float(m.get("score") or m.get("importance") or 0),
        )
    )

    header_lines = [
        "# Agent context pack",
        "",
        f"Project: {project or '(all)'}",
        f"Query: {query or '(recent + standing rules)'}",
        "",
        "Use these memories as ground truth for this session. Prefer newer active decisions over superseded history.",
        "",
    ]
    header = "\n".join(header_lines)
    used = estimate_tokens(header)
    included: list[dict[str, Any]] = []
    blocks: list[str] = []

    for memory in selected:
        block = _render_memory(memory)
        cost = estimate_tokens(block) + 1
        if included and used + cost > token_budget:
            continue
        if not included and used + cost > token_budget:
            # Always include at least a truncated first item if the budget is tiny.
            trimmed = block[: max(32, token_budget * 4)]
            blocks.append(trimmed)
            included.append(memory)
            used += estimate_tokens(trimmed)
            break
        blocks.append(block)
        included.append(memory)
        used += cost
        if len(included) >= limit:
            break

    markdown = header + "\n\n".join(blocks) + ("\n" if blocks else "\n_No memories available._\n")
    return {
        "project": project or "",
        "query": query,
        "token_budget": token_budget,
        "token_estimate": estimate_tokens(markdown),
        "memory_count": len(included),
        "memory_ids": [m["id"] for m in included],
        "markdown": markdown,
        "memories": included,
    }
