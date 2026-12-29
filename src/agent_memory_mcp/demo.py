"""Optional demo graph so `init --demo` and the 3D UI have something to show."""

from __future__ import annotations

from agent_memory_mcp.store import MemoryStore

DEMO_PROJECT = "agent-memory-mcp"


def seed_demo(store: MemoryStore, *, project: str = DEMO_PROJECT) -> dict[str, int]:
    """Insert a realistic software-project memory graph. Idempotent on titles."""
    existing = store.list_memories(project=project, status=None, limit=5)
    if existing:
        return {"seeded": 0, "skipped": 1}

    records = [
        {
            "memory_type": "guardrail",
            "title": "Never require cloud keys for core memory",
            "content": (
                "agent-memory-mcp must stay local-first. Core store, search, graph, CLI, "
                "and MCP stdio server work with zero API keys and no network. Optional UI "
                "assets may load Three.js from a CDN, but memory never leaves SQLite unless "
                "the user exports it."
            ),
            "tags": ["guardrail", "local-first", "privacy"],
            "importance": 1.0,
            "entities": [
                {"name": "agent-memory-mcp", "kind": "repo"},
                {"name": "SQLite", "kind": "tool"},
            ],
        },
        {
            "memory_type": "architecture",
            "title": "WAL SQLite + FTS5 + entity graph",
            "content": (
                "The engine stores typed memories in SQLite WAL mode at "
                "`~/.agent-memory-mcp/memory.db`. Hybrid recall combines FTS5 BM25, "
                "recency decay, importance weighting, and 1-hop/2-hop graph expansion "
                "over `entities` and `relations`. MCP tools talk to `MemoryStore` directly."
            ),
            "tags": ["architecture", "sqlite", "fts5", "graph"],
            "importance": 0.95,
            "entities": [
                {"name": "MemoryStore", "kind": "concept"},
                {"name": "FTS5", "kind": "concept"},
                {"name": "src/agent_memory_mcp/store.py", "kind": "file"},
            ],
            "relations": [
                {
                    "source": "MemoryStore",
                    "target": "FTS5",
                    "relation_type": "uses",
                    "source_kind": "concept",
                    "target_kind": "concept",
                },
                {
                    "source": "src/agent_memory_mcp/store.py",
                    "target": "MemoryStore",
                    "relation_type": "owned_by",
                    "source_kind": "file",
                    "target_kind": "concept",
                },
            ],
        },
        {
            "memory_type": "decision",
            "title": "Use newline-delimited JSON-RPC for MCP stdio",
            "content": (
                "Decision: implement a zero-bloat MCP JSON-RPC 2.0 stdio server using "
                "newline-delimited messages per the MCP spec. Support Content-Length "
                "framing as a compatibility fallback. No mandatory `mcp` SDK dependency "
                "so installing from GitHub with "
                "`pip install git+https://github.com/HumeraShykh/agent-memory-mcp.git` "
                "works out of the box for Cursor, Claude Code, Codex, and Gemini CLI."
            ),
            "tags": ["decision", "mcp", "stdio"],
            "importance": 0.9,
            "entities": [
                {"name": "MCP", "kind": "concept"},
                {"name": "Cursor", "kind": "tool"},
                {"name": "Claude Code", "kind": "tool"},
            ],
            "relations": [
                {
                    "source": "Cursor",
                    "target": "MCP",
                    "relation_type": "uses",
                    "source_kind": "tool",
                    "target_kind": "concept",
                }
            ],
        },
        {
            "memory_type": "bugfix",
            "title": "Sanitize FTS5 MATCH queries",
            "content": (
                "Bugfix: raw user queries containing quotes or punctuation broke FTS5 MATCH. "
                "Tokenize to alphanumeric terms, wrap each token in quotes, and join with OR. "
                "Empty queries fall back to recency listing instead of raising OperationalError."
            ),
            "tags": ["bugfix", "fts5", "search"],
            "importance": 0.82,
            "entities": [
                {"name": "bug-fts5-match", "kind": "bug"},
                {"name": "FTS5", "kind": "concept"},
            ],
            "relations": [
                {
                    "source": "bug-fts5-match",
                    "target": "FTS5",
                    "relation_type": "fixes",
                    "source_kind": "bug",
                    "target_kind": "concept",
                }
            ],
        },
        {
            "memory_type": "preference",
            "title": "Prefer project-scoped recall",
            "content": (
                "When an agent is working in a repo, pass `project` on every memory_store "
                "and memory_search call. Cross-project leakage creates false recalls. "
                "Tags stay optional but useful for `auth`, `cli`, and `ui` slices."
            ),
            "tags": ["preference", "scoping"],
            "importance": 0.75,
            "entities": [{"name": "project-scope", "kind": "concept"}],
        },
        {
            "memory_type": "tool_outcome",
            "title": "memory_context_pack beat dumping full history",
            "content": (
                "Tool outcome: calling memory_context_pack with a 1200 token budget produced "
                "a usable briefing (guardrails, architecture, latest decisions). Dumping "
                "memory_search limit=50 flooded the prompt and the agent re-litigated a "
                "superseded SQLite journal_mode decision."
            ),
            "tags": ["tool_outcome", "context"],
            "importance": 0.8,
            "entities": [
                {"name": "memory_context_pack", "kind": "tool"},
                {"name": "memory_search", "kind": "tool"},
            ],
            "relations": [
                {
                    "source": "memory_context_pack",
                    "target": "memory_search",
                    "relation_type": "uses",
                    "source_kind": "tool",
                    "target_kind": "tool",
                }
            ],
        },
        {
            "memory_type": "episode",
            "title": "Session: wired Cursor MCP and verified recall",
            "content": (
                "Episode: initialized the DB, ran `agent-memory-mcp setup cursor --write`, "
                "restarted Cursor, stored an architecture memory, then opened a new chat. "
                "memory_search recalled the WAL + FTS5 decision without the user restating it."
            ),
            "tags": ["episode", "cursor", "session"],
            "importance": 0.7,
            "entities": [
                {"name": "Cursor", "kind": "tool"},
                {"name": "agent-memory-mcp", "kind": "repo"},
            ],
        },
        {
            "memory_type": "fact",
            "title": "Default database path",
            "content": (
                "Fact: the default database is `~/.agent-memory-mcp/memory.db`. Override with "
                "`--db` or the `AGENT_MEMORY_DB` environment variable. The parent directory "
                "is created on first connect."
            ),
            "tags": ["fact", "config"],
            "importance": 0.65,
            "entities": [{"name": "AGENT_MEMORY_DB", "kind": "concept"}],
        },
        {
            "memory_type": "decision",
            "title": "Supersede stale decisions instead of deleting them",
            "content": (
                "Decision: when a fact or architecture choice changes, call memory_supersede "
                "with a reason. The old row stays as status=superseded with superseded_by set, "
                "and default search only returns active memories. History remains exportable."
            ),
            "tags": ["decision", "supersede"],
            "importance": 0.88,
            "entities": [
                {"name": "memory_supersede", "kind": "tool"},
                {"name": "MemoryStore", "kind": "concept"},
            ],
            "relations": [
                {
                    "source": "memory_supersede",
                    "target": "MemoryStore",
                    "relation_type": "uses",
                    "source_kind": "tool",
                    "target_kind": "concept",
                }
            ],
        },
        {
            "memory_type": "architecture",
            "title": "3D graph UI reads exported graph JSON",
            "content": (
                "The static site in `site/` renders a Three.js knowledge graph. Users can "
                "drop `agent-memory-mcp export --format graph` JSON into the browser. Nodes "
                "are memories and entities; edges are typed relations plus mention links."
            ),
            "tags": ["architecture", "ui", "threejs"],
            "importance": 0.72,
            "entities": [
                {"name": "site/app.js", "kind": "file"},
                {"name": "Three.js", "kind": "tool"},
            ],
            "relations": [
                {
                    "source": "site/app.js",
                    "target": "Three.js",
                    "relation_type": "uses",
                    "source_kind": "file",
                    "target_kind": "tool",
                }
            ],
        },
    ]

    for record in records:
        store.store_memory(
            record["content"],
            record["memory_type"],
            title=record["title"],
            project=project,
            tags=record.get("tags"),
            importance=record.get("importance", 0.5),
            entities=record.get("entities"),
            relations=record.get("relations"),
            source="demo",
        )

    # Cross-cutting relations that make 2-hop traversal interesting.
    store.relate("agent-memory-mcp", "SQLite", "depends_on", source_kind="repo", target_kind="tool", project=project)
    store.relate("agent-memory-mcp", "MCP", "uses", source_kind="repo", target_kind="concept", project=project)
    store.relate("Claude Code", "MCP", "uses", source_kind="tool", target_kind="concept", project=project)
    store.relate("MemoryStore", "agent-memory-mcp", "owned_by", source_kind="concept", target_kind="repo", project=project)

    stats = store.stats()
    return {
        "seeded": len(records),
        "memories": stats["memories"],
        "entities": stats["entities"],
        "relations": stats["relations"],
    }
