# Contributing to agent-memory-mcp

Thanks for helping make local-first agent memory better.

## Development setup

```bash
git clone https://github.com/HumeraShykh/agent-memory-mcp.git
cd agent-memory-mcp
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Checks

```bash
ruff check .
pytest -v
```

Both must pass before you open a pull request. CI runs the same commands on Python 3.10, 3.11, and 3.12.

## Project layout

- `src/agent_memory_mcp/` — store, hybrid search, MCP stdio server, CLI
- `tests/` — unit and protocol tests
- `site/` — static 3D knowledge-graph UI (Vercel-ready)

## Guidelines

- Keep the core engine local-first. Do not add mandatory API keys or cloud services.
- Preserve MCP stdio compatibility: stdout is reserved for JSON-RPC messages.
- Add tests for store, search, graph, supersede, MCP, or CLI behavior you change.
- Prefer small, reviewable pull requests with a clear description of the user-facing effect.

## Reporting issues

Open a GitHub issue with:

1. What you expected
2. What happened
3. Reproduction steps (`agent-memory-mcp doctor` output helps)
4. Python version and OS
