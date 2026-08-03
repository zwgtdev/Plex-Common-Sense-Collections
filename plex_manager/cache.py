from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path

from .models import CommonSenseRating, LibraryItem

LOG = logging.getLogger(__name__)
CACHE_VERSION = 2


class RatingCache:
    """Small persistent cache; misses are cached too to avoid repeated scraping."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ratings (
                cache_key TEXT PRIMARY KEY,
                age INTEGER,
                raw_age TEXT,
                source_url TEXT,
                status TEXT NOT NULL,
                fetched_at INTEGER NOT NULL
            )
            """
        )
        if self.connection.execute("PRAGMA user_version").fetchone()[0] < CACHE_VERSION:
            # Misses created before sitemap discovery could be false negatives.
            self.connection.execute("DELETE FROM ratings WHERE status = 'not_found'")
            self.connection.execute(f"PRAGMA user_version = {CACHE_VERSION}")
        self.connection.commit()

    def close(self) -> None:
        with self._lock:
            self.connection.close()

    @staticmethod
    def keys_for(item: LibraryItem) -> tuple[str, ...]:
        keys: list[str] = []
        for guid in item.guids:
            if "://" in guid:
                scheme, value = guid.split("://", 1)
                if scheme.lower() in {"imdb", "tmdb", "tvdb"} and value:
                    keys.append(f"{scheme.lower()}:{value}")
        normalized = " ".join(item.title.casefold().split())
        keys.append(f"title:{item.item_type}:{normalized}:{item.year or ''}")
        return tuple(dict.fromkeys(keys))

    def get(self, item: LibraryItem, miss_retry_days: int) -> CommonSenseRating | None | bool:
        """Return a rating, False for a fresh cached miss, or None for no cache."""
        with self._lock:
            now = int(time.time())
            stale_before = now - miss_retry_days * 86400
            keys = self.keys_for(item)
            rows = self.connection.execute(
                f"SELECT age, raw_age, source_url, status, fetched_at FROM ratings "
                f"WHERE cache_key IN ({','.join('?' for _ in keys)}) "
                "ORDER BY fetched_at DESC",
                keys,
            ).fetchall()
            for age, raw_age, source_url, status, fetched_at in rows:
                if status == "found" and age is not None:
                    LOG.debug("Cache hit for %s: age %s", item.title, age)
                    return CommonSenseRating(age, "cache", source_url, raw_age)
                if status == "not_found" and fetched_at >= stale_before:
                    LOG.debug("Cached CSM miss for %s", item.title)
                    return False
            LOG.debug("No cache entry for %s", item.title)
            return None

    def put(self, item: LibraryItem, rating: CommonSenseRating | None) -> None:
        with self._lock:
            now = int(time.time())
            values = (
                rating.age if rating else None,
                rating.raw_age if rating else None,
                rating.url if rating else None,
                "found" if rating else "not_found",
                now,
            )
            self.connection.executemany(
                """
                INSERT INTO ratings(cache_key, age, raw_age, source_url, status, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET age=excluded.age,
                    raw_age=excluded.raw_age, source_url=excluded.source_url,
                    status=excluded.status, fetched_at=excluded.fetched_at
                """,
                [(key, *values) for key in self.keys_for(item)],
            )
            self.connection.commit()
            LOG.debug("Cached CSM %s for %s", "age " + str(rating.age) if rating else "miss", item.title)
