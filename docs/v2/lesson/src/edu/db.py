"""SQLite storage (stdlib sqlite3, WAL). Node state and mastery are derived from the append-only events table.

Node ids use AUTOINCREMENT so a deleted node's id (and therefore its events) is never reused.
checkpoint_answered events are unique per (lesson_id, cid): INSERT OR IGNORE keeps only the first attempt.
"""

import sqlite3

from edu import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    learning_goals TEXT NOT NULL DEFAULT '[]',
    primary_parent_id INTEGER REFERENCES nodes(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('user', 'suggested')),
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY,
    src INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    dst INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    UNIQUE (src, dst),
    CHECK (src <> dst)
);
CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst);
CREATE TABLE IF NOT EXISTS lessons (
    id TEXT PRIMARY KEY,
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    stage TEXT,
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lessons_node ON lessons(node_id);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    type TEXT NOT NULL,
    node_id INTEGER NOT NULL,
    lesson_id TEXT,
    payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_node ON events(node_id, type);
CREATE UNIQUE INDEX IF NOT EXISTS events_first_checkpoint
    ON events(lesson_id, json_extract(payload, '$.cid')) WHERE type = 'checkpoint_answered';
"""


def connect() -> sqlite3.Connection:
    """Open config.DB_PATH (creating the data dir and schema if needed); use `with conn:` for transactions."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn
