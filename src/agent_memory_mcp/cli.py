"""Developer CLI for agent-memory-mcp."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from agent_memory_mcp import __version__
from agent_memory_mcp.context import build_context_pack
from agent_memory_mcp.demo import seed_demo
from agent_memory_mcp.export import (
    export_graph,
    export_json,
    export_markdown,
    load_json_file,
    write_export,
)
from agent_memory_mcp.schema import MEMORY_TYPES, default_db_path, fts5_available
from agent_memory_mcp.server import McpServer, run_server
from agent_memory_mcp.store import MemoryStore

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table

    RICH = True
except ImportError:  # pragma: no cover - fallback for minimal installs
    RICH = False
    Console = None  # type: ignore[misc, assignment]


def _console() -> Any:
    if RICH:
        return Console()
    return None


def _print(message: str = "") -> None:
    console = _console()
    if console:
        console.print(message)
    else:
        print(message)


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def client_configs(command: str = "agent-memory-mcp") -> dict[str, str]:
    cursor = {
        "mcpServers": {
            "agent-memory": {
                "command": command,
                "args": ["serve"],
            }
        }
    }
    claude = {
        "mcpServers": {
            "agent-memory": {
                "type": "stdio",
                "command": command,
                "args": ["serve"],
            }
        }
    }
    gemini = {
        "mcpServers": {
            "agent-memory": {
                "command": command,
                "args": ["serve"],
            }
        }
    }
    codex = (
        "[mcp_servers.agent-memory]\n"
        f'command = "{command}"\n'
        'args = ["serve"]\n'
    )
    return {
        "cursor": json.dumps(cursor, indent=2) + "\n",
        "claude-code": json.dumps(claude, indent=2) + "\n",
        "gemini": json.dumps(gemini, indent=2) + "\n",
        "codex": codex,
    }


SETUP_PATHS = {
    "cursor": Path(".cursor") / "mcp.json",
    "claude-code": Path(".mcp.json"),
    "gemini": Path(".gemini") / "settings.json",
    "codex": Path(".codex") / "config.toml",
}


def _merge_json_config(path: Path, snippet: str) -> None:
    incoming = json.loads(snippet)
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    servers = existing.setdefault("mcpServers", {})
    servers.update(incoming.get("mcpServers") or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")


def _write_setup(client: str, snippet: str, root: Path) -> Path:
    path = root / SETUP_PATHS[client]
    path.parent.mkdir(parents=True, exist_ok=True)
    if client == "codex":
        previous = path.read_text(encoding="utf-8") if path.exists() else ""
        if "[mcp_servers.agent-memory]" not in previous:
            text = previous.rstrip() + ("\n\n" if previous.strip() else "") + snippet
            path.write_text(text, encoding="utf-8")
        return path
    _merge_json_config(path, snippet)
    return path


def cmd_init(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    seeded = None
    if args.demo:
        seeded = seed_demo(store)
    stats = store.stats()
    store.close()
    console = _console()
    body = (
        f"Database: {stats['db_path']}\n"
        f"Journal: {stats['journal_mode']}\n"
        f"Memories: {stats['memories']}  Entities: {stats['entities']}  Relations: {stats['relations']}"
    )
    if seeded:
        body += f"\nDemo seed: {seeded}"
    if console:
        console.print(Panel(body, title="agent-memory-mcp init", border_style="cyan"))
    else:
        print(body)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    run_server(args.db)
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    configs = client_configs(args.command_name)
    clients = ["cursor", "claude-code", "codex", "gemini"] if args.client == "all" else [args.client]
    root = Path(args.root).expanduser() if args.root else Path.cwd()
    written: list[str] = []
    for client in clients:
        snippet = configs[client]
        header = {
            "cursor": "Cursor  →  .cursor/mcp.json",
            "claude-code": "Claude Code  →  .mcp.json   or   claude mcp add agent-memory -- agent-memory-mcp serve",
            "codex": "Codex  →  ~/.codex/config.toml   or   .codex/config.toml",
            "gemini": "Gemini CLI  →  .gemini/settings.json   or   ~/.gemini/settings.json",
        }[client]
        # Print raw snippets so they can be copied into client config files.
        print(f"# {header}")
        print(snippet.rstrip())
        print()
        if args.write:
            path = _write_setup(client, snippet, root)
            written.append(str(path))
    if written:
        _print("Wrote:\n- " + "\n- ".join(written))
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    memory = store.store_memory(
        args.content,
        args.type,
        title=args.title or "",
        project=args.project or "",
        tags=args.tags,
        importance=args.importance,
        auto_extract=not args.no_extract,
    )
    store.close()
    _print_json(memory)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    results = store.search(
        args.query or "",
        project=args.project,
        tags=args.tags,
        memory_type=args.type,
        status=args.status,
        limit=args.limit,
        graph_expand=not args.no_graph,
        hops=args.hops,
    )
    store.close()
    if args.json:
        _print_json(results)
        return 0
    console = _console()
    if not console:
        for item in results:
            print(f"{item['score']:.3f}  [{item['memory_type']}] {item['title']}  {item['id']}")
        return 0
    table = Table(title=f"Search: {args.query or '(recent)'}", show_lines=False)
    table.add_column("Score", justify="right", style="cyan")
    table.add_column("Type", style="magenta")
    table.add_column("Title")
    table.add_column("Project", style="dim")
    table.add_column("Id", style="dim")
    for item in results:
        table.add_row(
            f"{item['score']:.3f}",
            item["memory_type"],
            item["title"],
            item["project"] or "—",
            item["id"],
        )
    console.print(table)
    if not results:
        console.print("[dim]No memories matched.[/dim]")
    return 0


def cmd_graph(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    graph = store.graph(args.entity, hops=args.hops, project=args.project, limit=args.limit)
    store.close()
    if args.json:
        _print_json(graph)
        return 0
    console = _console()
    if not console:
        print(json.dumps(graph, indent=2))
        return 0
    table = Table(title=f"Graph neighborhood ({args.hops}-hop)")
    table.add_column("Kind")
    table.add_column("Name / Title")
    table.add_column("Id", style="dim")
    for entity in graph["entities"]:
        table.add_row(entity["kind"], entity["name"], entity["id"])
    for memory in graph["memories"]:
        table.add_row(memory["memory_type"], memory["title"], memory["id"])
    console.print(table)
    rel = Table(title="Relations")
    rel.add_column("Source")
    rel.add_column("Type", style="cyan")
    rel.add_column("Target")
    id_to_name = {e["id"]: e["name"] for e in graph["entities"]}
    for edge in graph["relations"]:
        rel.add_row(
            id_to_name.get(edge["source_id"], edge["source_id"]),
            edge["relation_type"],
            id_to_name.get(edge["target_id"], edge["target_id"]),
        )
    console.print(rel)
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    pack = build_context_pack(
        store,
        project=args.project,
        query=args.query or "",
        token_budget=args.budget,
        limit=args.limit,
    )
    store.close()
    if args.json:
        _print_json(pack)
        return 0
    console = _console()
    if console:
        console.print(
            Panel(
                pack["markdown"],
                title=f"Context pack · ~{pack['token_estimate']} tokens · {pack['memory_count']} memories",
                border_style="green",
            )
        )
    else:
        print(pack["markdown"])
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    stats = store.stats()
    store.close()
    if args.json:
        _print_json(stats)
        return 0
    console = _console()
    if not console:
        print(json.dumps(stats, indent=2))
        return 0
    overview = Table(title="agent-memory-mcp stats")
    overview.add_column("Metric")
    overview.add_column("Value", justify="right")
    overview.add_row("Database", stats["db_path"])
    overview.add_row("Size (bytes)", str(stats["db_size_bytes"]))
    overview.add_row("Journal", str(stats["journal_mode"]))
    overview.add_row("Memories", str(stats["memories"]))
    overview.add_row("Entities", str(stats["entities"]))
    overview.add_row("Relations", str(stats["relations"]))
    console.print(overview)
    for title, mapping in (
        ("By type", stats["by_type"]),
        ("By status", stats["by_status"]),
        ("By project", stats["by_project"]),
        ("Entity kinds", stats["by_entity_kind"]),
    ):
        table = Table(title=title)
        table.add_column("Key")
        table.add_column("Count", justify="right")
        for key, value in mapping.items():
            table.add_row(str(key), str(value))
        console.print(table)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    fmt = args.format
    if args.output:
        path = write_export(store, args.output, fmt=fmt, project=args.project)
        store.close()
        _print(f"Wrote {path}")
        return 0
    if fmt == "json":
        payload = export_json(store)
        store.close()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if fmt == "graph":
        payload = export_graph(store, project=args.project)
        store.close()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    markdown = export_markdown(store, project=args.project)
    store.close()
    print(markdown)
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    payload = load_json_file(args.path)
    counts = store.import_payload(payload, replace=args.replace)
    store.close()
    _print_json(counts)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = []
    py_ok = sys.version_info >= (3, 10)
    checks.append(("Python >= 3.10", py_ok, sys.version.split()[0]))
    fts_ok = fts5_available()
    checks.append(("SQLite FTS5", fts_ok, "available" if fts_ok else "missing"))
    db_path = Path(args.db).expanduser() if args.db else default_db_path()
    try:
        store = MemoryStore(db_path)
        stats = store.stats()
        wal_ok = str(stats["journal_mode"]).lower() == "wal"
        checks.append(("WAL journal", wal_ok, str(stats["journal_mode"])))
        checks.append(("Database writable", True, str(db_path)))
        server = McpServer(store)
        init = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "doctor", "version": "0"},
                },
            }
        )
        handshake_ok = bool(init and init.get("result", {}).get("serverInfo", {}).get("name") == "agent-memory-mcp")
        checks.append(("MCP initialize", handshake_ok, "ok" if handshake_ok else "failed"))
        tools = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tool_count = len((tools or {}).get("result", {}).get("tools") or [])
        checks.append(("MCP tools", tool_count >= 8, f"{tool_count} tools"))
        store.close()
    except Exception as exc:  # noqa: BLE001
        checks.append(("Database writable", False, str(exc)))

    console = _console()
    failed = 0
    if console:
        table = Table(title="agent-memory-mcp doctor")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail")
        for name, ok, detail in checks:
            if not ok:
                failed += 1
            table.add_row(name, "[green]PASS[/green]" if ok else "[red]FAIL[/red]", detail)
        console.print(table)
    else:
        for name, ok, detail in checks:
            if not ok:
                failed += 1
            print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return 1 if failed else 0


def cmd_forget(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    result = store.forget(args.id, mode=args.mode)
    store.close()
    _print_json(result)
    return 0


def cmd_supersede(args: argparse.Namespace) -> int:
    store = MemoryStore(args.db)
    result = store.supersede_memory(args.id, args.content, args.reason, title=args.title)
    store.close()
    _print_json(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-memory-mcp",
        description="Local-first SQLite + knowledge-graph memory for agentic AI.",
    )
    parser.add_argument("--version", action="version", version=f"agent-memory-mcp {__version__}")
    parser.add_argument(
        "--db",
        default=os.environ.get("AGENT_MEMORY_DB"),
        help="SQLite database path (default: $AGENT_MEMORY_DB or ~/.agent-memory-mcp/memory.db)",
    )
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init", help="Initialize the database")
    p_init.add_argument("--demo", action="store_true", help="Seed a demo knowledge graph")
    p_init.set_defaults(func=cmd_init)

    p_serve = sub.add_parser("serve", help="Start the MCP stdio server")
    p_serve.set_defaults(func=cmd_serve)

    p_setup = sub.add_parser("setup", help="Print or write MCP client configuration")
    p_setup.add_argument("client", choices=["cursor", "claude-code", "codex", "gemini", "all"])
    p_setup.add_argument("--write", action="store_true", help="Write config files in --root")
    p_setup.add_argument("--root", default=".", help="Project root for --write")
    p_setup.add_argument(
        "--command-name",
        default="agent-memory-mcp",
        help="Executable name written into client configs",
    )
    p_setup.set_defaults(func=cmd_setup)

    p_add = sub.add_parser("add", help="Store a memory")
    p_add.add_argument("content")
    p_add.add_argument("--type", required=True, choices=list(MEMORY_TYPES))
    p_add.add_argument("--title", default="")
    p_add.add_argument("--project", default="")
    p_add.add_argument("--tags", default="")
    p_add.add_argument("--importance", type=float, default=0.5)
    p_add.add_argument("--no-extract", action="store_true")
    p_add.set_defaults(func=cmd_add)

    p_search = sub.add_parser("search", help="Hybrid search")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--project")
    p_search.add_argument("--tags")
    p_search.add_argument("--type", choices=list(MEMORY_TYPES))
    p_search.add_argument("--status", default="active", choices=["active", "superseded", "archived"])
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument("--hops", type=int, default=2, choices=[1, 2])
    p_search.add_argument("--no-graph", action="store_true")
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=cmd_search)

    p_graph = sub.add_parser("graph", help="Traverse the knowledge graph")
    p_graph.add_argument("entity", nargs="?", default=None)
    p_graph.add_argument("--hops", type=int, default=1, choices=[1, 2])
    p_graph.add_argument("--project")
    p_graph.add_argument("--limit", type=int, default=200)
    p_graph.add_argument("--json", action="store_true")
    p_graph.set_defaults(func=cmd_graph)

    p_ctx = sub.add_parser("context", help="Build a token-budgeted context pack")
    p_ctx.add_argument("--project")
    p_ctx.add_argument("--query", default="")
    p_ctx.add_argument("--budget", type=int, default=1200)
    p_ctx.add_argument("--limit", type=int, default=24)
    p_ctx.add_argument("--json", action="store_true")
    p_ctx.set_defaults(func=cmd_context)

    p_stats = sub.add_parser("stats", help="Show database statistics")
    p_stats.add_argument("--json", action="store_true")
    p_stats.set_defaults(func=cmd_stats)

    p_export = sub.add_parser("export", help="Export JSON, Markdown, or graph JSON")
    p_export.add_argument("--format", default="json", choices=["json", "markdown", "md", "graph"])
    p_export.add_argument("--output", "-o")
    p_export.add_argument("--project")
    p_export.set_defaults(func=cmd_export)

    p_import = sub.add_parser("import", help="Import a JSON export")
    p_import.add_argument("path")
    p_import.add_argument("--replace", action="store_true")
    p_import.set_defaults(func=cmd_import)

    p_doctor = sub.add_parser("doctor", help="Check environment, FTS5, DB, and MCP handshake")
    p_doctor.set_defaults(func=cmd_doctor)

    p_forget = sub.add_parser("forget", help="Archive or delete a memory")
    p_forget.add_argument("id")
    p_forget.add_argument("--mode", default="archive", choices=["archive", "delete"])
    p_forget.set_defaults(func=cmd_forget)

    p_super = sub.add_parser("supersede", help="Supersede a memory with new content")
    p_super.add_argument("id")
    p_super.add_argument("content")
    p_super.add_argument("--reason", required=True)
    p_super.add_argument("--title")
    p_super.set_defaults(func=cmd_supersede)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:  # pragma: no cover
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
