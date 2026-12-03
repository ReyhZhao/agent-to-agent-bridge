"""SQLite persistence. Small, synchronous queries; one connection guarded by a lock."""

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bridge.models import Agent, Message, MessageKind, Thread, ThreadStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    name        TEXT PRIMARY KEY,
    description TEXT NOT NULL DEFAULT '',
    status_note TEXT NOT NULL DEFAULT '',
    last_seen   TEXT
);
CREATE TABLE IF NOT EXISTS threads (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    subject    TEXT NOT NULL,
    asker      TEXT NOT NULL REFERENCES agents(name),
    target     TEXT NOT NULL REFERENCES agents(name),
    status     TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id  INTEGER NOT NULL REFERENCES threads(id),
    sender     TEXT NOT NULL,
    recipient  TEXT NOT NULL,
    kind       TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    read_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_unread ON messages(recipient, read_at);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
"""


def now() -> datetime:
    return datetime.now(UTC)


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return cur.lastrowid or 0

    # --- agents -----------------------------------------------------------

    def upsert_agent(self, name: str, description: str) -> None:
        """Create the agent; keep an existing (possibly self-edited) description."""
        self._execute(
            "INSERT INTO agents(name, description) VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
            (name, description),
        )

    def get_agent(self, name: str) -> Agent | None:
        rows = self._query("SELECT * FROM agents WHERE name = ?", (name,))
        return _agent(rows[0]) if rows else None

    def list_agents(self) -> list[Agent]:
        return [_agent(r) for r in self._query("SELECT * FROM agents ORDER BY name")]

    def update_agent(self, name: str, *, description: str | None, status_note: str | None) -> None:
        if description is not None:
            self._execute("UPDATE agents SET description = ? WHERE name = ?", (description, name))
        if status_note is not None:
            self._execute("UPDATE agents SET status_note = ? WHERE name = ?", (status_note, name))

    def touch_agent(self, name: str) -> None:
        self._execute("UPDATE agents SET last_seen = ? WHERE name = ?", (now().isoformat(), name))

    # --- threads ----------------------------------------------------------

    def create_thread(self, subject: str, asker: str, target: str) -> int:
        ts = now().isoformat()
        return self._execute(
            "INSERT INTO threads(subject, asker, target, status, created_at, updated_at) VALUES (?, ?, ?, 'open', ?, ?)",
            (subject, asker, target, ts, ts),
        )

    def get_thread(self, thread_id: int) -> Thread | None:
        rows = self._query("SELECT * FROM threads WHERE id = ?", (thread_id,))
        return _thread(rows[0]) if rows else None

    def list_threads(
        self, agent: str, *, status: ThreadStatus | None, with_agent: str | None, limit: int
    ) -> list[Thread]:
        sql = "SELECT * FROM threads WHERE (asker = ? OR target = ?)"
        params: list[Any] = [agent, agent]
        if status:
            sql += " AND status = ?"
            params.append(status)
        if with_agent:
            sql += " AND (asker = ? OR target = ?)"
            params += [with_agent, with_agent]
        sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [_thread(r) for r in self._query(sql, tuple(params))]

    def set_thread_status(self, thread_id: int, status: ThreadStatus) -> None:
        self._execute(
            "UPDATE threads SET status = ?, updated_at = ? WHERE id = ?", (status, now().isoformat(), thread_id)
        )

    # --- messages ---------------------------------------------------------

    def add_message(self, thread_id: int, sender: str, recipient: str, kind: MessageKind, body: str) -> int:
        return self._execute(
            "INSERT INTO messages(thread_id, sender, recipient, kind, body, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, sender, recipient, kind, body, now().isoformat()),
        )

    def get_message(self, message_id: int) -> Message:
        return _message(self._query("SELECT * FROM messages WHERE id = ?", (message_id,))[0])

    def thread_messages(self, thread_id: int, after: int = 0) -> list[Message]:
        rows = self._query("SELECT * FROM messages WHERE thread_id = ? AND id > ? ORDER BY id", (thread_id, after))
        return [_message(r) for r in rows]

    def unread_messages(self, recipient: str) -> list[Message]:
        rows = self._query("SELECT * FROM messages WHERE recipient = ? AND read_at IS NULL ORDER BY id", (recipient,))
        return [_message(r) for r in rows]

    def count_unread(self, recipient: str) -> int:
        rows = self._query("SELECT COUNT(*) FROM messages WHERE recipient = ? AND read_at IS NULL", (recipient,))
        return int(rows[0][0])

    def mark_read(self, message_ids: list[int]) -> None:
        if not message_ids:
            return
        marks = ",".join("?" * len(message_ids))
        self._execute(
            f"UPDATE messages SET read_at = ? WHERE id IN ({marks}) AND read_at IS NULL",
            (now().isoformat(), *message_ids),
        )


def _agent(row: sqlite3.Row) -> Agent:
    return Agent.model_validate(dict(row))


def _thread(row: sqlite3.Row) -> Thread:
    return Thread.model_validate(dict(row))


def _message(row: sqlite3.Row) -> Message:
    return Message.model_validate(dict(row))
