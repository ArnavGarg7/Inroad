"""Remembers what was already shown, and keeps recent internships on the page."""
import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Job
from .rank import clean_url


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (url TEXT PRIMARY KEY, title TEXT, at TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS jobs (url TEXT PRIMARY KEY, data TEXT, at TEXT)")

    def seen(self) -> set[str]:
        return {row[0] for row in self.db.execute("SELECT url FROM seen UNION SELECT url FROM jobs")}

    def recent_jobs(self, days: int = 7) -> list[Job]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        rows = self.db.execute("SELECT data FROM jobs WHERE at > ? ORDER BY at DESC", (since,))
        return [Job(**json.loads(r[0])) for r in rows]

    def save(self, brief) -> None:
        now = datetime.now(timezone.utc).isoformat()
        shown = [(s.url, s.headline) for s in brief.stories] + [(c.source_url, c.topic) for c in brief.comments] + [(j.url, j.title) for j in brief.rejected_jobs]
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO seen VALUES (?, ?, ?)", [(clean_url(u), t, now) for u, t in shown])
            self.db.executemany("INSERT OR IGNORE INTO jobs VALUES (?, ?, ?)",
                                [(clean_url(j.url), json.dumps({**asdict(j), "description": ""}), now) for j in brief.jobs])

    def close(self) -> None:
        self.db.close()
