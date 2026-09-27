"""edu.db.connect(): a fresh v2 database, and the refusal of a v1 one (which must not be touched)."""

import sqlite3

import pytest

from edu import config, db

# The v1 schema's tables as v1's edu.db created them (a real v1 file also has data and indexes).
V1_SCHEMA = """
CREATE TABLE nodes (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
    learning_goals TEXT NOT NULL DEFAULT '[]', primary_parent_id INTEGER REFERENCES nodes(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('user', 'suggested')), created_at REAL NOT NULL);
CREATE TABLE edges (id INTEGER PRIMARY KEY, src INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    dst INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE, UNIQUE (src, dst), CHECK (src <> dst));
CREATE TABLE lessons (id TEXT PRIMARY KEY, node_id INTEGER NOT NULL, status TEXT NOT NULL, stage TEXT, error TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, type TEXT NOT NULL,
    node_id INTEGER NOT NULL, lesson_id TEXT, payload TEXT NOT NULL DEFAULT '{}');
INSERT INTO nodes (title, origin, created_at) VALUES ('Perpendicular Bisectors', 'user', 0);
"""


def test_connect_creates_the_v2_schema_the_local_user_and_the_pragmas(data_dir):
    conn = db.connect()
    assert config.DB_PATH.parent == data_dir and config.DB_PATH.is_file()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert [tuple(r) for r in conn.execute("SELECT id, handle FROM users")] == [(1, "local")]
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"users", "placements", "nodes", "links", "lessons", "practice_sets", "practice_items", "uploads",
            "attempts", "set_results", "reveals", "tutor_qa"} <= tables
    assert all("STRICT" in r[0] for r in conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"))
    conn.close()
    again = db.connect()  # reopening keeps the data and the single user
    assert again.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    again.close()


def test_connect_refuses_a_v1_database_without_writing_to_it(tmp_path):
    path = tmp_path / "data" / "edu.sqlite"
    path.parent.mkdir()
    v1 = sqlite3.connect(path)
    v1.executescript(V1_SCHEMA)
    v1.close()
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match=r"v1 ed-u database.*mv .*data .*data\.v1"):
        db.connect(path)
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["edu.sqlite"]  # no -wal/-shm: never opened for writing
