"""CLI command tests."""

from __future__ import annotations

import json
from pathlib import Path

from agent_memory_mcp.cli import client_configs, main


def test_cli_init_and_stats(tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.db"
    assert main(["--db", str(db), "init", "--demo"]) == 0
    assert db.exists()
    capsys.readouterr()
    assert main(["--db", str(db), "stats", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["memories"] >= 8
    assert payload["entities"] >= 1


def test_cli_add_search_graph_context(tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.db"
    assert (
        main(
            [
                "--db",
                str(db),
                "add",
                "Gemini CLI reads mcpServers from settings.json",
                "--type",
                "fact",
                "--title",
                "Gemini MCP settings",
                "--project",
                "docs",
                "--tags",
                "gemini,mcp",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["--db", str(db), "search", "Gemini settings", "--project", "docs", "--json"]) == 0
    search_out = capsys.readouterr().out
    assert "Gemini MCP settings" in search_out
    assert main(["--db", str(db), "graph", "--project", "docs", "--json"]) == 0
    graph_out = capsys.readouterr().out
    assert "nodes" in graph_out
    assert main(["--db", str(db), "context", "--project", "docs", "--query", "Gemini", "--json"]) == 0
    ctx_out = capsys.readouterr().out
    assert "markdown" in ctx_out


def test_cli_export_and_doctor(tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.db"
    main(["--db", str(db), "init", "--demo"])
    capsys.readouterr()
    out_path = tmp_path / "graph.json"
    assert main(["--db", str(db), "export", "--format", "graph", "-o", str(out_path)]) == 0
    graph = json.loads(out_path.read_text(encoding="utf-8"))
    assert graph["nodes"]
    assert main(["--db", str(db), "doctor"]) == 0
    doctor_out = capsys.readouterr().out
    assert "PASS" in doctor_out or "FTS5" in doctor_out


def test_cli_setup_prints_clients(capsys) -> None:
    assert main(["setup", "all"]) == 0
    out = capsys.readouterr().out
    assert "mcpServers" in out
    assert "mcp_servers.agent-memory" in out
    configs = client_configs()
    assert "command" in configs["cursor"]
    assert "stdio" in configs["claude-code"]


def test_cli_setup_write(tmp_path: Path) -> None:
    assert main(["setup", "cursor", "--write", "--root", str(tmp_path)]) == 0
    written = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert written["mcpServers"]["agent-memory"]["args"] == ["serve"]
    assert main(["setup", "codex", "--write", "--root", str(tmp_path)]) == 0
    toml = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.agent-memory]" in toml


def test_cli_help_without_command(capsys) -> None:
    assert main([]) == 0
    assert "agent-memory-mcp" in capsys.readouterr().out


def test_cli_supersede_and_forget(tmp_path: Path, capsys) -> None:
    db = tmp_path / "cli.db"
    main(
        [
            "--db",
            str(db),
            "add",
            "old decision",
            "--type",
            "decision",
            "--title",
            "Old",
        ]
    )
    added = json.loads(capsys.readouterr().out)
    memory_id = added["id"]
    assert (
        main(
            [
                "--db",
                str(db),
                "supersede",
                memory_id,
                "new decision",
                "--reason",
                "changed",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["--db", str(db), "forget", memory_id, "--mode", "archive"]) == 0
