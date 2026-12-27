"""Deterministic entity extraction from memory text."""

from __future__ import annotations

import re
from collections.abc import Iterable

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "into",
    "over",
    "after",
    "before",
    "about",
    "using",
    "used",
    "use",
    "was",
    "were",
    "are",
    "been",
    "have",
    "has",
    "had",
    "not",
    "but",
    "you",
    "your",
    "our",
    "their",
    "they",
    "them",
    "then",
    "than",
    "when",
    "what",
    "which",
    "while",
    "where",
    "will",
    "would",
    "should",
    "could",
    "can",
    "may",
    "might",
    "must",
    "also",
    "just",
    "only",
    "more",
    "most",
    "some",
    "any",
    "all",
    "each",
    "other",
    "such",
    "via",
    "per",
    "new",
    "old",
    "now",
    "how",
    "why",
    "who",
    "did",
    "does",
    "done",
    "make",
    "made",
    "need",
    "needs",
    "agent",
    "memory",
    "session",
    "task",
    "project",
}

BACKTICK_RE = re.compile(r"`([^`]{2,80})`")
PATH_RE = re.compile(
    r"(?<![\w./-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,8}|[\w.-]+\.(?:py|ts|tsx|js|jsx|go|rs|md|toml|json|yml|yaml|sql|css|html))"
)
CAMEL_RE = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)\b")
SNAKE_RE = re.compile(r"\b([a-z][a-z0-9]+(?:_[a-z0-9]+)+)\b")
ISSUE_RE = re.compile(r"\b((?:bug|issue|fix)[-_ ]?#?\d+)\b", re.IGNORECASE)


def infer_kind(name: str) -> str:
    """Guess an entity kind from a surface form."""
    lowered = name.lower()
    if "/" in name or re.search(r"\.[A-Za-z0-9]{1,8}$", name):
        return "file"
    if lowered.endswith(("-mcp", "_mcp")) or lowered in {"cursor", "codex", "gemini"}:
        return "tool"
    if lowered.startswith(("bug", "issue", "fix-")) or ISSUE_RE.fullmatch(name):
        return "bug"
    if lowered.endswith(("service", "api", "server", "worker", "gateway")):
        return "service"
    if lowered.endswith(("repo", "repository")):
        return "repo"
    return "concept"


def extract_entities(text: str, *, limit: int = 16) -> list[dict[str, str]]:
    """Extract candidate entities from free text.

    Returns a list of ``{"name": ..., "kind": ...}`` dicts, de-duplicated
    while preserving first-seen order.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(name: str, kind: str | None = None) -> None:
        cleaned = name.strip().strip(".,;:()[]{}<>\"'")
        if len(cleaned) < 2 or len(cleaned) > 80:
            return
        key = cleaned.lower()
        if key in STOPWORDS or key in seen:
            return
        seen.add(key)
        found.append((cleaned, kind or infer_kind(cleaned)))

    for match in BACKTICK_RE.finditer(text):
        add(match.group(1))
    for match in PATH_RE.finditer(text):
        add(match.group(1), "file")
    for match in ISSUE_RE.finditer(text):
        add(match.group(1), "bug")
    for match in CAMEL_RE.finditer(text):
        add(match.group(1))
    for match in SNAKE_RE.finditer(text):
        add(match.group(1))

    return [{"name": name, "kind": kind} for name, kind in found[:limit]]


def normalize_tags(tags: Iterable[str] | str | None) -> list[str]:
    """Normalize tags from a list or comma-separated string."""
    if tags is None:
        return []
    if isinstance(tags, str):
        parts = [part.strip() for part in tags.split(",")]
    else:
        parts = [str(part).strip() for part in tags]
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        key = part.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(part)
    return out
