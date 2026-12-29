# agent-memory-mcp

<p align="center">
  <strong>Local-first SQLite + knowledge-graph memory for agentic AI.</strong><br />
  Persistent recall for Cursor, Claude Code, Codex, Gemini CLI, and any MCP client.
</p>

<p align="center">
  <a href="https://github.com/HumeraShykh/agent-memory-mcp/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/HumeraShykh/agent-memory-mcp/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" /></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-green.svg" /></a>
  <img alt="MCP" src="https://img.shields.io/badge/MCP-stdio-7c3aed" />
  <img alt="Local first" src="https://img.shields.io/badge/local--first-SQLite%20%2B%20FTS5-0ea5e9" />
</p>

Coding agents forget. `agent-memory-mcp` gives them a private, on-disk memory: typed notes, a knowledge graph, hybrid search, and a token-budgeted context pack. No cloud account. No mandatory API keys. One SQLite file.

This project is not published on PyPI. The PyPI name `agent-memory-mcp` belongs to an unrelated Telegram memory package, so install from GitHub:

```bash
pip install git+https://github.com/HumeraShykh/agent-memory-mcp.git
# or
uvx --from git+https://github.com/HumeraShykh/agent-memory-mcp.git agent-memory-mcp serve
```

## Why this exists

Agents re-learn the same architecture every morning, revive superseded decisions, and lose bugfix lore between chats. This server stores that lore locally and exposes it over MCP:

- **Typed memories** for how agents actually work: `decision`, `architecture`, `bugfix`, `fact`, `preference`, `episode`, `tool_outcome`, `guardrail`
- **Knowledge graph** of repos, files, services, people, tools, bugs, and concepts
- **Hybrid recall**: FTS5 BM25 + recency decay + importance + 1-hop / 2-hop graph expansion
- **Supersede tracking** so stale decisions stay in history without polluting search
- **Works offline** with Cursor, Claude Code, Codex, Gemini CLI, and any stdio MCP client

## Architecture

```mermaid
flowchart LR
  subgraph clients [MCP clients]
    Cursor[Cursor]
    Claude[Claude Code]
    Codex[Codex]
    Gemini[Gemini CLI]
  end

  subgraph server [agent-memory-mcp]
    MCP[JSON-RPC 2.0 stdio]
    Tools[memory_store / search / graph / context]
    Engine[MemoryStore]
  end

  subgraph disk [Local disk]
    DB[(SQLite WAL)]
    FTS[FTS5 BM25]
    KG[Entities + relations]
  end

  UI[3D graph UI]

  Cursor --> MCP
  Claude --> MCP
  Codex --> MCP
  Gemini --> MCP
  MCP --> Tools --> Engine
  Engine --> DB
  Engine --> FTS
  Engine --> KG
  Engine -->|export --format graph| UI
```

Default database: `~/.agent-memory-mcp/memory.db`  
Override with `--db` or `AGENT_MEMORY_DB`.

## Install

```bash
pip install git+https://github.com/HumeraShykh/agent-memory-mcp.git
agent-memory-mcp init --demo
agent-memory-mcp doctor
```

From a clone:

```bash
git clone https://github.com/HumeraShykh/agent-memory-mcp.git
cd agent-memory-mcp
pip install -e ".[dev]"
agent-memory-mcp init --demo
```

## Client setup

Print ready-to-paste config:

```bash
agent-memory-mcp setup cursor
agent-memory-mcp setup claude-code
agent-memory-mcp setup codex
agent-memory-mcp setup gemini
agent-memory-mcp setup all --write   # writes files in the current project
```

### Cursor

`.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}
```

### Claude Code

`.mcp.json`:

```json
{
  "mcpServers": {
    "agent-memory": {
      "type": "stdio",
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}
```

Or: `claude mcp add agent-memory -- agent-memory-mcp serve`

### Codex

`~/.codex/config.toml`:

```toml
[mcp_servers.agent-memory]
command = "agent-memory-mcp"
args = ["serve"]
```

### Gemini CLI

`.gemini/settings.json`:

```json
{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}
```

## MCP tools

| Tool | What it does |
| --- | --- |
| `memory_store` | Store a typed memory, auto-extract entities, attach graph edges, scope by project |
| `memory_search` | Hybrid FTS5 + recency + importance + graph-aware recall with filters |
| `memory_graph` | Traverse an entity neighborhood and return the connected subgraph |
| `memory_relate` | Link two entities with a typed relation (`depends_on`, `fixes`, `uses`, …) |
| `memory_supersede` | Replace a changed decision or fact while keeping history |
| `memory_context_pack` | Token-budgeted markdown briefing for a repo or task |
| `memory_stats` | Counts by type, project, entities, relations, and DB size |
| `memory_forget` | Archive or delete a memory by id |

Resources: `memory://stats`, `memory://graph`, `memory://recent`.

A good session start:

1. `memory_context_pack` with the current repo and task
2. `memory_search` when a specific past decision is needed
3. `memory_store` / `memory_supersede` before the session ends

## CLI

```bash
agent-memory-mcp init --demo
agent-memory-mcp add "Use WAL mode for concurrent readers." --type decision --project my-repo --tags sqlite
agent-memory-mcp search "WAL readers" --project my-repo
agent-memory-mcp graph SQLite --hops 2
agent-memory-mcp context --project my-repo --query "auth refactor" --budget 1200
agent-memory-mcp stats
agent-memory-mcp export --format markdown -o CONTEXT.md
agent-memory-mcp export --format graph -o graph.json
agent-memory-mcp doctor
agent-memory-mcp serve
```

## 3D knowledge-graph UI

`site/` is a static Three.js app ready for Vercel. It ships with a demo graph and can load your own export:

```bash
agent-memory-mcp export --format graph -o graph.json
```

Drop `graph.json` onto the page to orbit, filter, search, and inspect your agent memory in 3D. Use **Simulate Agent Session** to watch recall of guardrails, architecture, bugfixes, and decisions across a fake multi-step run.

Deploy: set the Vercel project root to `site/`.

## Hybrid ranking

Search score combines:

| Signal | Weight |
| --- | --- |
| FTS5 BM25 | 0.50 |
| Recency decay (30-day half-life) | 0.20 |
| Importance | 0.20 |
| Graph neighborhood boost | 0.10 |

Default search returns `status=active` only. Superseded and archived rows remain exportable.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT © 2026 Humera Shaikh
