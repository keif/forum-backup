import sqlite3
from typing import Optional


class State:
    def __init__(self, db_path: str):
        # check_same_thread=False is safe here: all callers run on the asyncio
        # event loop thread. Do not pass this connection to a thread pool executor.
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._create_schema()

    def _create_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS urls (
                id            INTEGER PRIMARY KEY,
                url           TEXT UNIQUE NOT NULL,
                type          TEXT NOT NULL,
                priority      INTEGER NOT NULL,
                status        TEXT NOT NULL DEFAULT 'pending',
                file_path     TEXT,
                status_code   INTEGER,
                error         TEXT,
                retry_count   INTEGER DEFAULT 0,
                discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                crawled_at    TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_status_priority
                ON urls(status, priority);
        """)
        self._conn.commit()

    def enqueue(self, url: str, type_: str, priority: int) -> bool:
        self._conn.execute(
            "INSERT OR IGNORE INTO urls (url, type, priority) VALUES (?, ?, ?)",
            (url, type_, priority),
        )
        changed = self._conn.execute("SELECT changes()").fetchone()[0]
        self._conn.commit()
        return changed > 0

    def next_pending(self) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            """SELECT * FROM urls
               WHERE status = 'pending'
               ORDER BY priority ASC, discovered_at ASC
               LIMIT 1"""
        ).fetchone()

    def mark_in_progress(self, url: str) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'in_progress' WHERE url = ?", (url,)
        )
        self._conn.commit()

    def mark_done(self, url: str, file_path: str, status_code: int) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'done', file_path = ?, status_code = ?,
                   crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (file_path, status_code, url),
        )
        self._conn.commit()

    def mark_failed(self, url: str, error: str) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'failed', error = ?,
                   retry_count = retry_count + 1,
                   crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (error, url),
        )
        self._conn.commit()

    def mark_skipped(self, url: str) -> None:
        self._conn.execute(
            """UPDATE urls
               SET status = 'skipped', crawled_at = CURRENT_TIMESTAMP
               WHERE url = ?""",
            (url,),
        )
        self._conn.commit()

    def reset_failed(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'pending', error = NULL WHERE status = 'failed'"
        )
        self._conn.commit()

    def reset_in_progress(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'pending' WHERE status = 'in_progress'"
        )
        self._conn.commit()

    def skip_members(self) -> None:
        self._conn.execute(
            "UPDATE urls SET status = 'skipped' WHERE type = 'member' AND status = 'pending'"
        )
        self._conn.commit()

    def get_counts(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT status, type, COUNT(*) as n
               FROM urls
               GROUP BY status, type
               ORDER BY status, type"""
        ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "State":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
