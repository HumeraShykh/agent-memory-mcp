"""Local-first SQLite memory store with FTS5 hybrid search and a knowledge graph."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_memory_mcp.extract import extract_entities, normalize_tags
from agent_memory_mcp.schema import (
    ENTITY_KINDS,
    MEMORY_STATUSES,
    MEMORY_TYPES,
    RELATION_TYPES,
    connect,
    default_db_path,
    initialize_schema,
)

TOKEN_RE = re.compile(r"[A-Za-z0-9_./#-]+")
RECENCY_HALF_LIFE_DAYS = 30.0


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _parse_time(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def fts_match_query(query: str) -> str:
    """Build a safe FTS5 MATCH expression from free text."""
    tokens = [tok for tok in TOKEN_RE.findall(query) if tok]
    if not tokens:
        return ""
    escaped = []
    for tok in tokens[:24]:
        safe = tok.replace('"', "")
        if safe:
            escaped.append(f'"{safe}"')
    return " OR ".join(escaped)


def tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in TOKEN_RE.findall(text) if len(tok) > 1}


def jaccard(a: str, b: str) -> float:
    left, right = tokenize(a), tokenize(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


class MemoryStore:
    """SQLite-backed memory, entity, and relation store."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path).expanduser() if db_path else default_db_path()
        self.conn = connect(self.db_path)
        initialize_schema(self.conn)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> MemoryStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------

    def _require_memory_type(self, memory_type: str) -> str:
        value = (memory_type or "").strip().lower()
        if value not in MEMORY_TYPES:
            raise ValueError(
                f"Unknown memory_type {memory_type!r}. Expected one of: {', '.join(MEMORY_TYPES)}"
            )
        return value

    def _require_status(self, status: str) -> str:
        value = (status or "").strip().lower()
        if value not in MEMORY_STATUSES:
            raise ValueError(
                f"Unknown status {status!r}. Expected one of: {', '.join(MEMORY_STATUSES)}"
            )
        return value

    def _require_kind(self, kind: str) -> str:
        value = (kind or "concept").strip().lower()
        if value not in ENTITY_KINDS:
            raise ValueError(
                f"Unknown entity kind {kind!r}. Expected one of: {', '.join(ENTITY_KINDS)}"
            )
        return value

    def _require_relation(self, relation_type: str) -> str:
        value = (relation_type or "").strip().lower()
        if value not in RELATION_TYPES:
            raise ValueError(
                f"Unknown relation_type {relation_type!r}. Expected one of: {', '.join(RELATION_TYPES)}"
            )
        return value

    # ------------------------------------------------------------------
    # Row mapping
    # ------------------------------------------------------------------

    def _memory_from_row(self, row: sqlite3.Row, *, score: float | None = None) -> dict[str, Any]:
        item = {
            "id": row["id"],
            "memory_type": row["memory_type"],
            "title": row["title"],
            "content": row["content"],
            "project": row["project"],
            "tags": _json_loads(row["tags"], []),
            "importance": row["importance"],
            "status": row["status"],
            "superseded_by": row["superseded_by"],
            "supersede_reason": row["supersede_reason"],
            "source": row["source"],
            "metadata": _json_loads(row["metadata"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "accessed_at": row["accessed_at"],
            "access_count": row["access_count"],
        }
        if score is not None:
            item["score"] = round(float(score), 6)
        return item

    def _entity_from_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "project": row["project"],
            "description": row["description"],
            "created_at": row["created_at"],
        }

    def _relation_from_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "source_id": row["source_id"],
            "target_id": row["target_id"],
            "relation_type": row["relation_type"],
            "weight": row["weight"],
            "project": row["project"],
            "created_at": row["created_at"],
        }

    # ------------------------------------------------------------------
    # Entities and relations
    # ------------------------------------------------------------------

    def upsert_entity(
        self,
        name: str,
        kind: str = "concept",
        project: str = "",
        description: str = "",
    ) -> dict[str, Any]:
        cleaned = (name or "").strip()
        if not cleaned:
            raise ValueError("Entity name is required")
        kind = self._require_kind(kind)
        project = (project or "").strip()
        row = self.conn.execute(
            "SELECT * FROM entities WHERE lower(name) = lower(?) AND kind = ? AND project = ?",
            (cleaned, kind, project),
        ).fetchone()
        if row:
            if description and not row["description"]:
                self.conn.execute(
                    "UPDATE entities SET description = ? WHERE id = ?",
                    (description, row["id"]),
                )
                self.conn.commit()
                row = self.conn.execute(
                    "SELECT * FROM entities WHERE id = ?", (row["id"],)
                ).fetchone()
            return self._entity_from_row(row)
        entity_id = new_id("ent")
        now = utcnow()
        self.conn.execute(
            """
            INSERT INTO entities(id, name, kind, project, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (entity_id, cleaned, kind, project, description or "", now),
        )
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return self._entity_from_row(row)

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return self._entity_from_row(row) if row else None

    def find_entity(
        self,
        name_or_id: str,
        *,
        kind: str | None = None,
        project: str | None = None,
    ) -> dict[str, Any] | None:
        needle = (name_or_id or "").strip()
        if not needle:
            return None
        row = self.conn.execute("SELECT * FROM entities WHERE id = ?", (needle,)).fetchone()
        if row:
            return self._entity_from_row(row)
        clauses = ["lower(name) = lower(?)"]
        params: list[Any] = [needle]
        if kind:
            clauses.append("kind = ?")
            params.append(self._require_kind(kind))
        if project is not None:
            clauses.append("project = ?")
            params.append(project.strip())
        sql = f"SELECT * FROM entities WHERE {' AND '.join(clauses)} ORDER BY created_at ASC LIMIT 1"
        row = self.conn.execute(sql, params).fetchone()
        if row:
            return self._entity_from_row(row)
        like_sql = "SELECT * FROM entities WHERE lower(name) LIKE lower(?) "
        like_params: list[Any] = [f"%{needle}%"]
        if project is not None:
            like_sql += "AND project = ? "
            like_params.append(project.strip())
        like_sql += "ORDER BY length(name) ASC LIMIT 1"
        row = self.conn.execute(like_sql, like_params).fetchone()
        return self._entity_from_row(row) if row else None

    def relate(
        self,
        source: str,
        target: str,
        relation_type: str,
        *,
        source_kind: str = "concept",
        target_kind: str = "concept",
        weight: float = 1.0,
        project: str = "",
    ) -> dict[str, Any]:
        relation_type = self._require_relation(relation_type)
        project = (project or "").strip()
        src = self.find_entity(source, project=project or None) or self.upsert_entity(
            source, source_kind, project
        )
        dst = self.find_entity(target, project=project or None) or self.upsert_entity(
            target, target_kind, project
        )
        existing = self.conn.execute(
            """
            SELECT * FROM relations
            WHERE source_id = ? AND target_id = ? AND relation_type = ?
            """,
            (src["id"], dst["id"], relation_type),
        ).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE relations SET weight = ? WHERE id = ?",
                (_clamp(float(weight), 0.0, 10.0), existing["id"]),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT * FROM relations WHERE id = ?", (existing["id"],)
            ).fetchone()
            result = self._relation_from_row(row)
            result["source"] = src
            result["target"] = dst
            return result
        rel_id = new_id("rel")
        now = utcnow()
        self.conn.execute(
            """
            INSERT INTO relations(id, source_id, target_id, relation_type, weight, project, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rel_id,
                src["id"],
                dst["id"],
                relation_type,
                _clamp(float(weight), 0.0, 10.0),
                project,
                now,
            ),
        )
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM relations WHERE id = ?", (rel_id,)).fetchone()
        result = self._relation_from_row(row)
        result["source"] = src
        result["target"] = dst
        return result

    def attach_entity(self, memory_id: str, entity_id: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO memory_entities(memory_id, entity_id) VALUES (?, ?)",
            (memory_id, entity_id),
        )

    def entities_for_memory(self, memory_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT e.* FROM entities e
            JOIN memory_entities me ON me.entity_id = e.id
            WHERE me.memory_id = ?
            ORDER BY e.kind, e.name
            """,
            (memory_id,),
        ).fetchall()
        return [self._entity_from_row(row) for row in rows]

    def memories_for_entity(self, entity_id: str, *, status: str = "active") -> list[dict[str, Any]]:
        sql = """
            SELECT m.* FROM memories m
            JOIN memory_entities me ON me.memory_id = m.id
            WHERE me.entity_id = ?
        """
        params: list[Any] = [entity_id]
        if status:
            sql += " AND m.status = ?"
            params.append(status)
        sql += " ORDER BY m.importance DESC, m.updated_at DESC"
        rows = self.conn.execute(sql, params).fetchall()
        return [self._memory_from_row(row) for row in rows]

    # ------------------------------------------------------------------
    # Memories
    # ------------------------------------------------------------------

    def store_memory(
        self,
        content: str,
        memory_type: str,
        *,
        title: str = "",
        project: str = "",
        tags: Iterable[str] | str | None = None,
        importance: float = 0.5,
        source: str = "",
        metadata: dict[str, Any] | None = None,
        entities: list[dict[str, str] | str] | None = None,
        relations: list[dict[str, Any]] | None = None,
        auto_extract: bool = True,
        memory_id: str | None = None,
    ) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            raise ValueError("Memory content is required")
        memory_type = self._require_memory_type(memory_type)
        project = (project or "").strip()
        tag_list = normalize_tags(tags)
        title = (title or "").strip() or text.splitlines()[0][:80]
        importance = _clamp(float(importance))
        now = utcnow()
        mid = memory_id or new_id("mem")
        self.conn.execute(
            """
            INSERT INTO memories(
                id, memory_type, title, content, project, tags, importance, status,
                source, metadata, created_at, updated_at, access_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, 0)
            """,
            (
                mid,
                memory_type,
                title,
                text,
                project,
                _json_dumps(tag_list),
                importance,
                source or "",
                _json_dumps(metadata or {}),
                now,
                now,
            ),
        )

        attached: list[dict[str, Any]] = []
        candidates: list[dict[str, str]] = []
        if auto_extract:
            candidates.extend(extract_entities(f"{title}\n{text}"))
        if entities:
            for item in entities:
                if isinstance(item, str):
                    candidates.append({"name": item, "kind": "concept"})
                else:
                    candidates.append(
                        {
                            "name": str(item.get("name", "")).strip(),
                            "kind": str(item.get("kind", "concept")),
                        }
                    )
        seen_names: set[str] = set()
        for candidate in candidates:
            name = candidate.get("name", "").strip()
            if not name or name.lower() in seen_names:
                continue
            seen_names.add(name.lower())
            entity = self.upsert_entity(name, candidate.get("kind", "concept"), project)
            self.attach_entity(mid, entity["id"])
            attached.append(entity)

        created_relations: list[dict[str, Any]] = []
        if relations:
            for rel in relations:
                created_relations.append(
                    self.relate(
                        str(rel.get("source", "")),
                        str(rel.get("target", "")),
                        str(rel.get("relation_type") or rel.get("type") or "related_to"),
                        source_kind=str(rel.get("source_kind", "concept")),
                        target_kind=str(rel.get("target_kind", "concept")),
                        weight=float(rel.get("weight", 1.0)),
                        project=project,
                    )
                )
        elif len(attached) >= 2:
            # Light co-occurrence edges so the graph is useful without extra calls.
            hub = attached[0]
            for other in attached[1:6]:
                created_relations.append(
                    self.relate(
                        hub["name"],
                        other["name"],
                        "related_to",
                        source_kind=hub["kind"],
                        target_kind=other["kind"],
                        weight=0.4,
                        project=project,
                    )
                )

        self.conn.commit()
        memory = self.get_memory(mid, touch=False)
        assert memory is not None
        memory["entities"] = attached
        memory["relations"] = created_relations
        return memory

    def get_memory(self, memory_id: str, *, touch: bool = True) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            return None
        if touch:
            self.conn.execute(
                """
                UPDATE memories
                SET accessed_at = ?, access_count = access_count + 1
                WHERE id = ?
                """,
                (utcnow(), memory_id),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        memory = self._memory_from_row(row)
        memory["entities"] = self.entities_for_memory(memory_id)
        return memory

    def list_memories(
        self,
        *,
        project: str | None = None,
        memory_type: str | None = None,
        status: str | None = "active",
        tags: Iterable[str] | str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project:
            clauses.append("project = ?")
            params.append(project.strip())
        if memory_type:
            clauses.append("memory_type = ?")
            params.append(self._require_memory_type(memory_type))
        if status:
            clauses.append("status = ?")
            params.append(self._require_status(status))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"""
            SELECT * FROM memories
            {where}
            ORDER BY updated_at DESC, importance DESC
            LIMIT ? OFFSET ?
            """,
            [*params, max(1, int(limit)), max(0, int(offset))],
        ).fetchall()
        memories = [self._memory_from_row(row) for row in rows]
        tag_list = [t.lower() for t in normalize_tags(tags)]
        if tag_list:
            memories = [
                mem
                for mem in memories
                if set(tag_list).issubset({t.lower() for t in mem["tags"]})
            ]
        return memories

    def forget(self, memory_id: str, *, mode: str = "archive") -> dict[str, Any]:
        memory = self.get_memory(memory_id, touch=False)
        if not memory:
            raise KeyError(f"Memory not found: {memory_id}")
        mode = (mode or "archive").strip().lower()
        if mode == "delete":
            self.conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self.conn.commit()
            return {"id": memory_id, "mode": "delete", "deleted": True}
        if mode != "archive":
            raise ValueError("mode must be 'archive' or 'delete'")
        self.conn.execute(
            "UPDATE memories SET status = 'archived', updated_at = ? WHERE id = ?",
            (utcnow(), memory_id),
        )
        self.conn.commit()
        updated = self.get_memory(memory_id, touch=False)
        assert updated is not None
        return {"id": memory_id, "mode": "archive", "memory": updated}

    def supersede_memory(
        self,
        old_id: str,
        new_content: str,
        reason: str,
        *,
        title: str | None = None,
        memory_type: str | None = None,
        tags: Iterable[str] | str | None = None,
        importance: float | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        old = self.get_memory(old_id, touch=False)
        if not old:
            raise KeyError(f"Memory not found: {old_id}")
        if old["status"] == "superseded":
            raise ValueError(f"Memory {old_id} is already superseded")
        new_memory = self.store_memory(
            new_content,
            memory_type or old["memory_type"],
            title=title if title is not None else old["title"],
            project=project if project is not None else old["project"],
            tags=tags if tags is not None else old["tags"],
            importance=importance if importance is not None else max(old["importance"], 0.6),
            source=old.get("source") or "",
            metadata={
                **(old.get("metadata") or {}),
                "supersedes": old_id,
                "supersede_reason": reason,
            },
            entities=[{"name": e["name"], "kind": e["kind"]} for e in old.get("entities") or []],
            auto_extract=True,
        )
        now = utcnow()
        self.conn.execute(
            """
            UPDATE memories
            SET status = 'superseded', superseded_by = ?, supersede_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_memory["id"], reason, now, old_id),
        )
        self.conn.commit()
        old_updated = self.get_memory(old_id, touch=False)
        return {
            "old": old_updated,
            "new": new_memory,
            "reason": reason,
        }

    def consolidate(
        self,
        *,
        project: str | None = None,
        similarity: float = 0.86,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Archive near-duplicate active memories, keeping the strongest copy."""
        memories = self.list_memories(project=project, status="active", limit=5000)
        kept: list[dict[str, Any]] = []
        archived: list[dict[str, str]] = []
        for memory in sorted(
            memories,
            key=lambda m: (m["importance"], m["updated_at"], m["access_count"]),
            reverse=True,
        ):
            duplicate_of = None
            for winner in kept:
                same_scope = (
                    winner["project"] == memory["project"]
                    and winner["memory_type"] == memory["memory_type"]
                )
                if not same_scope:
                    continue
                title_close = winner["title"].strip().lower() == memory["title"].strip().lower()
                content_close = jaccard(winner["content"], memory["content"]) >= similarity
                if title_close or content_close:
                    duplicate_of = winner
                    break
            if duplicate_of is None:
                kept.append(memory)
                continue
            archived.append(
                {
                    "id": memory["id"],
                    "kept_id": duplicate_of["id"],
                    "title": memory["title"],
                }
            )
            if not dry_run:
                self.forget(memory["id"], mode="archive")
        return {
            "examined": len(memories),
            "kept": len(kept),
            "archived": archived,
            "dry_run": dry_run,
        }

    # ------------------------------------------------------------------
    # Hybrid search
    # ------------------------------------------------------------------

    def _filter_sql(
        self,
        *,
        project: str | None,
        memory_type: str | None,
        status: str | None,
        alias: str = "m",
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project:
            clauses.append(f"{alias}.project = ?")
            params.append(project.strip())
        if memory_type:
            clauses.append(f"{alias}.memory_type = ?")
            params.append(self._require_memory_type(memory_type))
        if status:
            clauses.append(f"{alias}.status = ?")
            params.append(self._require_status(status))
        sql = (" AND " + " AND ".join(clauses)) if clauses else ""
        return sql, params

    def _recency_score(self, created_at: str, accessed_at: str | None) -> float:
        stamp = _parse_time(accessed_at or created_at)
        age_days = max(
            0.0,
            (datetime.now(timezone.utc) - stamp).total_seconds() / 86400.0,
        )
        return math.exp(-age_days / RECENCY_HALF_LIFE_DAYS)

    def search(
        self,
        query: str = "",
        *,
        project: str | None = None,
        tags: Iterable[str] | str | None = None,
        memory_type: str | None = None,
        status: str | None = "active",
        limit: int = 10,
        graph_expand: bool = True,
        hops: int = 2,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100))
        hops = 1 if int(hops) <= 1 else 2
        tag_list = [t.lower() for t in normalize_tags(tags)]
        filter_sql, filter_params = self._filter_sql(
            project=project, memory_type=memory_type, status=status
        )

        candidates: dict[str, dict[str, Any]] = {}
        bm25_raw: dict[str, float] = {}
        match = fts_match_query(query)

        if match:
            rows = self.conn.execute(
                f"""
                SELECT m.*, bm25(memories_fts) AS rank
                FROM memories_fts
                JOIN memories m ON m.rowid = memories_fts.rowid
                WHERE memories_fts MATCH ?
                {filter_sql}
                ORDER BY rank ASC
                LIMIT ?
                """,
                [match, *filter_params, max(limit * 6, 30)],
            ).fetchall()
            for row in rows:
                memory = self._memory_from_row(row)
                candidates[memory["id"]] = memory
                # bm25() is lower-is-better and typically negative.
                bm25_raw[memory["id"]] = -float(row["rank"])
        else:
            rows = self.conn.execute(
                f"""
                SELECT m.* FROM memories m
                WHERE 1=1
                {filter_sql}
                ORDER BY m.updated_at DESC
                LIMIT ?
                """,
                [*filter_params, max(limit * 4, 20)],
            ).fetchall()
            for row in rows:
                memory = self._memory_from_row(row)
                candidates[memory["id"]] = memory
                bm25_raw[memory["id"]] = 0.35

        seed_ids = list(candidates.keys())
        graph_boost: dict[str, float] = {mid: 0.0 for mid in seed_ids}

        if graph_expand and seed_ids:
            neighbor_memory_ids = self._expand_from_memories(seed_ids, hops=hops, project=project)
            extra_ids = [mid for mid in neighbor_memory_ids if mid not in candidates]
            if extra_ids:
                placeholders = ",".join("?" for _ in extra_ids)
                extra_sql = f"SELECT m.* FROM memories m WHERE m.id IN ({placeholders}) {filter_sql}"
                extra_rows = self.conn.execute(extra_sql, [*extra_ids, *filter_params]).fetchall()
                for row in extra_rows:
                    memory = self._memory_from_row(row)
                    candidates[memory["id"]] = memory
                    bm25_raw.setdefault(memory["id"], 0.05)
                    graph_boost[memory["id"]] = neighbor_memory_ids[memory["id"]]
            for mid, boost in neighbor_memory_ids.items():
                if mid in candidates:
                    graph_boost[mid] = max(graph_boost.get(mid, 0.0), boost)

        if not candidates:
            return []

        max_bm25 = max(bm25_raw.values()) or 1.0
        min_bm25 = min(bm25_raw.values())
        span = (max_bm25 - min_bm25) or 1.0

        scored: list[dict[str, Any]] = []
        for mid, memory in candidates.items():
            if tag_list and not set(tag_list).issubset({t.lower() for t in memory["tags"]}):
                continue
            bm25_norm = (bm25_raw.get(mid, 0.0) - min_bm25) / span if match else 0.4
            recency = self._recency_score(memory["created_at"], memory.get("accessed_at"))
            importance = float(memory["importance"])
            graph = _clamp(graph_boost.get(mid, 0.0))
            score = (0.50 * bm25_norm) + (0.20 * recency) + (0.20 * importance) + (0.10 * graph)
            item = dict(memory)
            item["score"] = round(score, 6)
            item["score_breakdown"] = {
                "bm25": round(bm25_norm, 6),
                "recency": round(recency, 6),
                "importance": round(importance, 6),
                "graph": round(graph, 6),
            }
            item["entities"] = self.entities_for_memory(mid)
            scored.append(item)

        scored.sort(key=lambda m: (m["score"], m["importance"], m["updated_at"]), reverse=True)
        results = scored[:limit]
        now = utcnow()
        for item in results:
            self.conn.execute(
                """
                UPDATE memories
                SET accessed_at = ?, access_count = access_count + 1
                WHERE id = ?
                """,
                (now, item["id"]),
            )
        self.conn.commit()
        return results

    def _expand_from_memories(
        self,
        memory_ids: list[str],
        *,
        hops: int,
        project: str | None,
    ) -> dict[str, float]:
        """Return memory_id -> graph boost after 1-hop / 2-hop expansion."""
        if not memory_ids:
            return {}
        placeholders = ",".join("?" for _ in memory_ids)
        entity_rows = self.conn.execute(
            f"SELECT DISTINCT entity_id FROM memory_entities WHERE memory_id IN ({placeholders})",
            memory_ids,
        ).fetchall()
        seed_entities = {row["entity_id"] for row in entity_rows}
        if not seed_entities:
            return {mid: 0.15 for mid in memory_ids}

        neighborhood = self._entity_neighborhood(seed_entities, hops=hops, project=project)
        boosts: dict[str, float] = {mid: 0.25 for mid in memory_ids}
        if not neighborhood:
            return boosts

        neighbor_ids = list(neighborhood.keys())
        ph = ",".join("?" for _ in neighbor_ids)
        rows = self.conn.execute(
            f"""
            SELECT me.memory_id, me.entity_id
            FROM memory_entities me
            WHERE me.entity_id IN ({ph})
            """,
            neighbor_ids,
        ).fetchall()
        for row in rows:
            hop = neighborhood.get(row["entity_id"], 2)
            boost = 1.0 if hop == 0 else (0.7 if hop == 1 else 0.4)
            boosts[row["memory_id"]] = max(boosts.get(row["memory_id"], 0.0), boost)
        return boosts

    def _entity_neighborhood(
        self,
        seed_ids: set[str],
        *,
        hops: int,
        project: str | None,
    ) -> dict[str, int]:
        found: dict[str, int] = {eid: 0 for eid in seed_ids}
        frontier = set(seed_ids)
        for hop in range(1, hops + 1):
            if not frontier:
                break
            placeholders = ",".join("?" for _ in frontier)
            params: list[Any] = [*frontier, *frontier]
            sql = f"""
                SELECT source_id, target_id FROM relations
                WHERE source_id IN ({placeholders}) OR target_id IN ({placeholders})
            """
            if project:
                sql += " AND (project = ? OR project = '')"
                params.append(project.strip())
            rows = self.conn.execute(sql, params).fetchall()
            nxt: set[str] = set()
            for row in rows:
                for eid in (row["source_id"], row["target_id"]):
                    if eid not in found:
                        found[eid] = hop
                        nxt.add(eid)
            frontier = nxt
        return found

    def graph(
        self,
        entity: str | None = None,
        *,
        hops: int = 1,
        project: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        hops = 1 if int(hops) <= 1 else 2
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []

        if entity:
            seed = self.find_entity(entity, project=project)
            if not seed:
                return {
                    "seed": entity,
                    "hops": hops,
                    "nodes": [],
                    "edges": [],
                    "memories": [],
                    "entities": [],
                    "relations": [],
                }
            neighborhood = self._entity_neighborhood({seed["id"]}, hops=hops, project=project)
        else:
            sql = "SELECT id FROM entities"
            params: list[Any] = []
            if project:
                sql += " WHERE project = ?"
                params.append(project.strip())
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))
            neighborhood = {row["id"]: 0 for row in self.conn.execute(sql, params).fetchall()}

        entity_ids = list(neighborhood.keys())
        entities: list[dict[str, Any]] = []
        if entity_ids:
            ph = ",".join("?" for _ in entity_ids)
            for row in self.conn.execute(
                f"SELECT * FROM entities WHERE id IN ({ph})", entity_ids
            ).fetchall():
                item = self._entity_from_row(row)
                item["hop"] = neighborhood.get(item["id"], 0)
                entities.append(item)
                nodes[item["id"]] = {
                    "id": item["id"],
                    "label": item["name"],
                    "kind": "entity",
                    "entity_kind": item["kind"],
                    "project": item["project"],
                    "hop": item["hop"],
                }

            rel_rows = self.conn.execute(
                f"""
                SELECT * FROM relations
                WHERE source_id IN ({ph}) AND target_id IN ({ph})
                """,
                [*entity_ids, *entity_ids],
            ).fetchall()
            relations = [self._relation_from_row(row) for row in rel_rows]
            for rel in relations:
                edges.append(
                    {
                        "id": rel["id"],
                        "source": rel["source_id"],
                        "target": rel["target_id"],
                        "relation": rel["relation_type"],
                        "weight": rel["weight"],
                    }
                )
        else:
            relations = []

        memories: list[dict[str, Any]] = []
        if entity_ids:
            ph = ",".join("?" for _ in entity_ids)
            mem_rows = self.conn.execute(
                f"""
                SELECT DISTINCT m.* FROM memories m
                JOIN memory_entities me ON me.memory_id = m.id
                WHERE me.entity_id IN ({ph}) AND m.status = 'active'
                ORDER BY m.importance DESC, m.updated_at DESC
                LIMIT ?
                """,
                [*entity_ids, max(1, int(limit))],
            ).fetchall()
            for row in mem_rows:
                memory = self._memory_from_row(row)
                memories.append(memory)
                nodes[memory["id"]] = {
                    "id": memory["id"],
                    "label": memory["title"] or memory["id"],
                    "kind": "memory",
                    "memory_type": memory["memory_type"],
                    "project": memory["project"],
                    "importance": memory["importance"],
                    "status": memory["status"],
                }
            join_rows = self.conn.execute(
                f"""
                SELECT memory_id, entity_id FROM memory_entities
                WHERE entity_id IN ({ph})
                """,
                entity_ids,
            ).fetchall()
            memory_ids = {m["id"] for m in memories}
            for row in join_rows:
                if row["memory_id"] in memory_ids:
                    edges.append(
                        {
                            "id": f"me_{row['memory_id']}_{row['entity_id']}",
                            "source": row["memory_id"],
                            "target": row["entity_id"],
                            "relation": "mentions",
                            "weight": 0.6,
                        }
                    )

        return {
            "seed": entity,
            "hops": hops,
            "project": project or "",
            "nodes": list(nodes.values()),
            "edges": edges,
            "entities": entities,
            "relations": relations,
            "memories": memories,
        }

    # ------------------------------------------------------------------
    # Stats / maintenance
    # ------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        def grouped(sql: str) -> dict[str, int]:
            return {str(row[0] or "(none)"): int(row[1]) for row in self.conn.execute(sql)}

        memory_count = self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        entity_count = self.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        relation_count = self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        db_size = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal = Path(str(self.db_path) + "-wal")
        if wal.exists():
            db_size += wal.stat().st_size
        journal = self.conn.execute("PRAGMA journal_mode").fetchone()[0]
        return {
            "db_path": str(self.db_path),
            "db_size_bytes": db_size,
            "journal_mode": journal,
            "memories": memory_count,
            "entities": entity_count,
            "relations": relation_count,
            "by_type": grouped(
                "SELECT memory_type, COUNT(*) FROM memories GROUP BY memory_type ORDER BY 2 DESC"
            ),
            "by_status": grouped(
                "SELECT status, COUNT(*) FROM memories GROUP BY status ORDER BY 2 DESC"
            ),
            "by_project": grouped(
                "SELECT CASE WHEN project = '' THEN '(none)' ELSE project END, COUNT(*) "
                "FROM memories GROUP BY project ORDER BY 2 DESC"
            ),
            "by_entity_kind": grouped(
                "SELECT kind, COUNT(*) FROM entities GROUP BY kind ORDER BY 2 DESC"
            ),
            "by_relation_type": grouped(
                "SELECT relation_type, COUNT(*) FROM relations GROUP BY relation_type ORDER BY 2 DESC"
            ),
        }

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.list_memories(status="active", limit=limit)

    def export_payload(self) -> dict[str, Any]:
        memories = [
            self._memory_from_row(row)
            for row in self.conn.execute("SELECT * FROM memories ORDER BY created_at ASC")
        ]
        for memory in memories:
            memory["entities"] = self.entities_for_memory(memory["id"])
        entities = [
            self._entity_from_row(row)
            for row in self.conn.execute("SELECT * FROM entities ORDER BY created_at ASC")
        ]
        relations = [
            self._relation_from_row(row)
            for row in self.conn.execute("SELECT * FROM relations ORDER BY created_at ASC")
        ]
        joins = [
            {"memory_id": row["memory_id"], "entity_id": row["entity_id"]}
            for row in self.conn.execute("SELECT memory_id, entity_id FROM memory_entities")
        ]
        return {
            "format": "agent-memory-mcp",
            "version": 1,
            "exported_at": utcnow(),
            "memories": memories,
            "entities": entities,
            "relations": relations,
            "memory_entities": joins,
        }

    def import_payload(self, payload: dict[str, Any], *, replace: bool = False) -> dict[str, int]:
        if replace:
            self.conn.executescript(
                """
                DELETE FROM memory_entities;
                DELETE FROM relations;
                DELETE FROM entities;
                DELETE FROM memories;
                """
            )
            self.conn.commit()
        counts = {"memories": 0, "entities": 0, "relations": 0, "links": 0}
        for entity in payload.get("entities") or []:
            existing = self.get_entity(entity["id"]) if entity.get("id") else None
            if existing:
                continue
            self.conn.execute(
                """
                INSERT OR IGNORE INTO entities(id, name, kind, project, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    entity.get("id") or new_id("ent"),
                    entity["name"],
                    self._require_kind(entity.get("kind", "concept")),
                    entity.get("project") or "",
                    entity.get("description") or "",
                    entity.get("created_at") or utcnow(),
                ),
            )
            counts["entities"] += 1
        for memory in payload.get("memories") or []:
            if self.get_memory(memory["id"], touch=False):
                continue
            self.conn.execute(
                """
                INSERT INTO memories(
                    id, memory_type, title, content, project, tags, importance, status,
                    superseded_by, supersede_reason, source, metadata, created_at, updated_at,
                    accessed_at, access_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory["id"],
                    self._require_memory_type(memory["memory_type"]),
                    memory.get("title") or "",
                    memory["content"],
                    memory.get("project") or "",
                    _json_dumps(memory.get("tags") or []),
                    _clamp(float(memory.get("importance", 0.5))),
                    self._require_status(memory.get("status", "active")),
                    memory.get("superseded_by"),
                    memory.get("supersede_reason"),
                    memory.get("source") or "",
                    _json_dumps(memory.get("metadata") or {}),
                    memory.get("created_at") or utcnow(),
                    memory.get("updated_at") or utcnow(),
                    memory.get("accessed_at"),
                    int(memory.get("access_count") or 0),
                ),
            )
            counts["memories"] += 1
        for rel in payload.get("relations") or []:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO relations(
                    id, source_id, target_id, relation_type, weight, project, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rel.get("id") or new_id("rel"),
                    rel["source_id"],
                    rel["target_id"],
                    self._require_relation(rel["relation_type"]),
                    float(rel.get("weight", 1.0)),
                    rel.get("project") or "",
                    rel.get("created_at") or utcnow(),
                ),
            )
            counts["relations"] += 1
        for join in payload.get("memory_entities") or []:
            self.attach_entity(join["memory_id"], join["entity_id"])
            counts["links"] += 1
        # Also honor nested entities on memories if join table was omitted.
        for memory in payload.get("memories") or []:
            for entity in memory.get("entities") or []:
                if entity.get("id"):
                    self.attach_entity(memory["id"], entity["id"])
        self.conn.commit()
        return counts
