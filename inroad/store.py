"""Remembers which stories were already reported."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .rank import clean_url


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY, title TEXT, at TEXT)")

    def seen(self) -> set[str]:
        return {row[0] for row in self.db.execute("SELECT url FROM seen")}

    def mark(self, stories) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO seen VALUES (?, ?, ?)",
                                [(clean_url(s.url), s.title, now) for s in stories])

    def close(self) -> None:
        self.db.close()
