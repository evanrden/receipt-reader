"""
SQLite storage for uploaded receipts and their readings.

One short-lived connection per call: the web requests and the background
reader thread both use the database.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .schema import Receipt

QUEUED, READING, DONE, FAILED = "queued", "reading", "done", "failed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    pages       INTEGER NOT NULL DEFAULT 1,
    sha256      TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    status      TEXT NOT NULL,
    error       TEXT,
    engine      TEXT,
    seconds     REAL,
    data        TEXT,              -- the Receipt as JSON, once read
    reviewed    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


@dataclass
class Row:
    id: int
    filename: str
    kind: str
    pages: int
    sha256: str
    created_at: str
    status: str
    error: str | None
    engine: str | None
    seconds: float | None
    receipt: Receipt | None
    reviewed: bool


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ── receipts ───────────────────────────────────────────

    def add(self, filename: str, kind: str, pages: int, sha256: str) -> int | None:
        """The new id, or None when this exact file is already stored (also when two uploads race)."""
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO receipts (filename, kind, pages, sha256, status) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(sha256) DO NOTHING",
                (filename, kind, pages, sha256, QUEUED),
            )
            return int(cur.lastrowid) if cur.rowcount else None

    def find_by_hash(self, sha256: str) -> Row | None:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM receipts WHERE sha256 = ?", (sha256,)).fetchone()
            return _row(r) if r else None

    def get(self, receipt_id: int) -> Row | None:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
            return _row(r) if r else None

    def all(self) -> list[Row]:
        with self._connect() as conn:
            return [_row(r) for r in conn.execute("SELECT * FROM receipts ORDER BY id")]

    def with_status(self, *statuses: str) -> list[Row]:
        marks = ",".join("?" * len(statuses))
        with self._connect() as conn:
            return [_row(r) for r in conn.execute(
                f"SELECT * FROM receipts WHERE status IN ({marks}) ORDER BY id", statuses)]

    def set_status(self, receipt_id: int, status: str, error: str | None = None):
        with self._connect() as conn:
            conn.execute("UPDATE receipts SET status = ?, error = ? WHERE id = ?", (status, error, receipt_id))

    def save_reading(self, receipt_id: int, receipt: Receipt, engine: str, seconds: float):
        with self._connect() as conn:
            conn.execute(
                "UPDATE receipts SET status = ?, error = NULL, engine = ?, seconds = ?, data = ?, reviewed = 0 "
                "WHERE id = ?",
                (DONE, engine, round(seconds, 2), receipt.model_dump_json(), receipt_id),
            )

    def save_review(self, receipt_id: int, receipt: Receipt):
        with self._connect() as conn:
            conn.execute("UPDATE receipts SET data = ?, reviewed = 1 WHERE id = ?",
                         (receipt.model_dump_json(), receipt_id))

    def delete(self, receipt_id: int) -> bool:
        with self._connect() as conn:
            return conn.execute("DELETE FROM receipts WHERE id = ?", (receipt_id,)).rowcount > 0

    # ── settings ───────────────────────────────────────────

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return r["value"] if r else default

    def set_setting(self, key: str, value: str):
        with self._connect() as conn:
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def _row(r: sqlite3.Row) -> Row:
    return Row(
        id=r["id"], filename=r["filename"], kind=r["kind"], pages=r["pages"], sha256=r["sha256"],
        created_at=r["created_at"], status=r["status"], error=r["error"], engine=r["engine"],
        seconds=r["seconds"], receipt=Receipt.model_validate(json.loads(r["data"])) if r["data"] else None,
        reviewed=bool(r["reviewed"]),
    )
