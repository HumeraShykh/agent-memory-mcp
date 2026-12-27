"""SQLite schema, constants, and connection helpers for agent-memory-mcp."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

MEMORY_TYPES = (
    "decision",
    "architecture",
    "bugfix",
    "fact",
    "preference",
    "episode",
    "tool_outcome",
    "guardrail",
)

MEMORY_STATUSES = ("active", "superseded", "archived")

ENTITY_KINDS = (
    "repo",
    "file",
    "service",
    "person",
    "concept",
    "tool",
    "bug",
)

RELATION_TYPES = (
    "depends_on",
    "fixes",
    "uses",
    "decided_in",
    "conflicts_with",
    "owned_by",
    "related_to",
    "supersedes",
)

DEFAULT_DB_DIRNAME = ".agent-memory-mcp"
DEFAULT_DB_FILENAME = "memory.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    memory_type TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    importance REAL NOT NULL DEFAULT 0.5,
    status TEXT NOT NULL DEFAULT 'active',
    superseded_by TEXT,
    supersede_reason TEXT,
    source TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    accessed_at TEXT,
    access_count INTEGER NOT NULL DEFAULT 0,
    CHECK (memory_type IN (
        'decision', 'architecture', 'bugfix', 'fact',
        'preference', 'episode', 'tool_outcome', 'guardrail'
    )),
    CHECK (status IN ('active', 'superseded', 'archived')),
    CHECK (importance >= 0.0 AND importance <= 1.0)
);

CREATE INDEX IF NOT EXISTS idx_memories_project ON memories(project);
CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(memory_type);
CREATE INDEX IF NOT EXISTS idx_memories_status ON memories(status);
CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at);
CREATE INDEX IF NOT EXISTS idx_memories_importance ON memories(importance);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    title,
    content,
    tags,
    project,
    memory_type,
    content = 'memories',
    content_rowid = 'rowid',
    tokenize = 'porter unicode61'
);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (name, kind, project),
    CHECK (kind IN (
        'repo', 'file', 'service', 'person', 'concept', 'tool', 'bug'
    ))
);

CREATE INDEX IF NOT EXISTS idx_entities_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_entities_kind ON entities(kind);
CREATE INDEX IF NOT EXISTS idx_entities_project ON entities(project);

CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    project TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (source_id, target_id, relation_type),
    FOREIGN KEY (source_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id);
CREATE INDEX IF NOT EXISTS idx_relations_type ON relations(relation_type);

CREATE TABLE IF NOT EXISTS memory_entities (
    memory_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    PRIMARY KEY (memory_id, entity_id),
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_memory_entities_entity ON memory_entities(entity_id);

CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, title, content, tags, project, memory_type)
    VALUES (new.rowid, new.title, new.content, new.tags, new.project, new.memory_type);
END;

CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, title, content, tags, project, memory_type)
    VALUES ('delete', old.rowid, old.title, old.content, old.tags, old.project, old.memory_type);
END;

CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, title, content, tags, project, memory_type)
    VALUES ('delete', old.rowid, old.title, old.content, old.tags, old.project, old.memory_type);
    INSERT INTO memories_fts(rowid, title, content, tags, project, memory_type)
    VALUES (new.rowid, new.title, new.content, new.tags, new.project, new.memory_type);
END;
"""


def default_db_path() -> Path:
    """Resolve the database path from AGENT_MEMORY_DB or the user home directory."""
    env = os.environ.get("AGENT_MEMORY_DB")
    if env:
        return Path(env).expanduser()
    return Path.home() / DEFAULT_DB_DIRNAME / DEFAULT_DB_FILENAME


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a WAL-mode SQLite connection with foreign keys enabled."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Create tables, indexes, FTS, and triggers if they do not exist."""
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
        ("schema_version", str(SCHEMA_VERSION)),
    )
    conn.commit()


def fts5_available(conn: sqlite3.Connection | None = None) -> bool:
    """Return True when this SQLite build includes FTS5."""
    owns = conn is None
    if conn is None:
        conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE IF EXISTS _fts5_probe")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        if owns:
            conn.close()
