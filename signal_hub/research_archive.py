from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class ResearchArchive:
    """Separate SQLite archive; research-only rows never enter signal scoring."""

    def __init__(self, path: str | Path = "data/source_research.sqlite3"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS research_ideas (
                idea_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                source_url TEXT NOT NULL,
                author TEXT,
                published_at TEXT,
                instrument TEXT,
                direction TEXT,
                horizon TEXT,
                raw_text TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                metadata TEXT NOT NULL
            )
            """
        )
        self.db.commit()

    def save(self, item: dict[str, Any]) -> bool:
        cursor = self.db.execute(
            """
            INSERT OR IGNORE INTO research_ideas
            (idea_id,source,source_url,author,published_at,instrument,direction,
             horizon,raw_text,collected_at,metadata)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item["idea_id"], item["source"], item["source_url"],
                item.get("author"), item.get("published_at"),
                item.get("instrument"), item.get("direction"),
                item.get("horizon"), item["raw_text"], item["collected_at"],
                json.dumps(item.get("metadata") or {}, ensure_ascii=False),
            ),
        )
        self.db.commit()
        return cursor.rowcount == 1

    def close(self) -> None:
        self.db.close()
