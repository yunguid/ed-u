"""SQLite storage (stdlib sqlite3, WAL, STRICT tables), schema version 2.

Ownership: content hangs off nodes.user_id (the library's owner); learner activity carries user_id directly.
Until accounts exist there is exactly one users row (LOCAL_USER, handle 'local').

Every foreign-key child column whose parent rows get deleted (nodes, lessons, sets, items) leads an index, so a
cascaded subtree delete never scans a table. users, placements and uploads are never deleted.
Derived, never stored: depth (from parent_id), stage per node (from lessons/practice_sets/set_results), rollups.

A v1 database (user_version 0 with an `edges` table) is refused before anything is written to it; v1 data is
test-only, so the migration is `mv data data.v1` and a fresh v2 database.
"""

import sqlite3
import time
from pathlib import Path

from edu import config

SCHEMA_VERSION = 2
LOCAL_USER = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    handle     TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
) STRICT;

-- One "add a topic" request (kind 'topic') or one expand click (kind 'expand') and what was done with it.
CREATE TABLE IF NOT EXISTS placements (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    kind       TEXT NOT NULL CHECK (kind IN ('topic', 'expand')),
    text       TEXT NOT NULL,                        -- the learner's words, verbatim ('' for a plain expand)
    anchor_id  INTEGER,                              -- expand: the node clicked (a log; may dangle after a delete)
    status     TEXT NOT NULL CHECK (status IN ('locating', 'awaiting_choice', 'generating', 'applied', 'failed',
                                               'cancelled', 'undone')),
    decision   TEXT,                                 -- JSON: Locate output after code policies (+ alternatives)
    ops        TEXT,                                 -- JSON: ops as applied, ids resolved; undo replays them backwards
    focus_id   INTEGER,                              -- where the galaxy flies afterwards (may dangle)
    error      TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS placements_user ON placements(user_id, id);
CREATE INDEX IF NOT EXISTS placements_status ON placements(status);

-- The library: a forest (parent_id NULL = subject). Containment only; "builds on" lives in links.
CREATE TABLE IF NOT EXISTS nodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,   -- never reused
    user_id         INTEGER NOT NULL REFERENCES users(id),
    parent_id       INTEGER,
    ord             INTEGER NOT NULL DEFAULT 0,          -- suggested learning order among siblings
    title           TEXT NOT NULL CHECK (title <> ''),
    summary         TEXT NOT NULL DEFAULT '',
    difficulty      INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 4),  -- intro|core|advanced|expert
    learner_context TEXT NOT NULL DEFAULT '',            -- "owns a Bambu Lab printer"; inherited by the subtree
    expandable      INTEGER NOT NULL DEFAULT 1 CHECK (expandable IN (0, 1)),  -- 0: an expand found nothing deeper
    x               REAL,                                -- galaxy world units; NULL until the client places it
    y               REAL,
    hue             INTEGER CHECK (hue BETWEEN 0 AND 11),-- galaxy colour, set once for a subject
    placement_id    INTEGER REFERENCES placements(id) ON DELETE SET NULL,
    created_at      REAL NOT NULL,
    UNIQUE (user_id, id),
    FOREIGN KEY (user_id, parent_id) REFERENCES nodes(user_id, id) ON DELETE CASCADE,  -- same-owner parent
    CHECK (parent_id <> id)
) STRICT;
CREATE INDEX IF NOT EXISTS nodes_children ON nodes(user_id, parent_id, ord);
CREATE INDEX IF NOT EXISTS nodes_placement ON nodes(placement_id);

-- Soft links. builds_on: src builds on dst (acyclic). related: symmetric, stored once with src_id < dst_id.
CREATE TABLE IF NOT EXISTS links (
    id           INTEGER PRIMARY KEY,
    src_id       INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    dst_id       INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('builds_on', 'related')),
    why          TEXT NOT NULL DEFAULT '',
    placement_id INTEGER REFERENCES placements(id) ON DELETE SET NULL,
    created_at   REAL NOT NULL,
    CHECK (src_id <> dst_id),
    CHECK (kind = 'builds_on' OR src_id < dst_id)
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS links_pair ON links(min(src_id, dst_id), max(src_id, dst_id));
CREATE INDEX IF NOT EXISTS links_src ON links(src_id);
CREATE INDEX IF NOT EXISTS links_dst ON links(dst_id);
CREATE INDEX IF NOT EXISTS links_placement ON links(placement_id);

CREATE TABLE IF NOT EXISTS lessons (
    id         TEXT PRIMARY KEY,                     -- 12 hex; files in data/lessons/<id>/
    node_id    INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('overview', 'concept')),        -- fixed at creation
    tier       TEXT NOT NULL DEFAULT 'basics' CHECK (tier IN ('basics', 'intermediate', 'advanced')),
    status     TEXT NOT NULL CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    stage      TEXT,
    error      TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS lessons_node ON lessons(node_id, created_at);
CREATE INDEX IF NOT EXISTS lessons_active ON lessons(status) WHERE status IN ('queued', 'running');

-- basics = a lesson's checks + explain question; advanced = Apply task; assignment = Project task.
CREATE TABLE IF NOT EXISTS practice_sets (
    id         TEXT PRIMARY KEY,                     -- 12 hex
    node_id    INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    rung       TEXT NOT NULL CHECK (rung IN ('basics', 'advanced', 'assignment')),
    lesson_id  TEXT UNIQUE REFERENCES lessons(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    CHECK ((rung = 'basics') = (lesson_id IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS practice_sets_node ON practice_sets(node_id);

CREATE TABLE IF NOT EXISTS practice_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id     TEXT NOT NULL REFERENCES practice_sets(id) ON DELETE CASCADE,
    local_id   TEXT NOT NULL,                        -- c1.. and 'final' for lesson items; 'task' for an assignment
    ord        INTEGER NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('prediction', 'mcq', 'written', 'assignment')),
    prompt     TEXT NOT NULL,                        -- JSON the learner sees (an assignment: learner_view(spec))
    answer_key TEXT NOT NULL,                        -- JSON never served whole (an assignment: the full spec)
    UNIQUE (set_id, local_id)
) STRICT;

CREATE TABLE IF NOT EXISTS uploads (
    id         TEXT PRIMARY KEY,                     -- 16 hex
    user_id    INTEGER NOT NULL REFERENCES users(id),
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'spreadsheet', 'text')),
    mime       TEXT NOT NULL,                        -- of the normalized file
    bytes      INTEGER NOT NULL,                     -- of the original
    sha256     TEXT NOT NULL,                        -- of the original
    name       TEXT NOT NULL DEFAULT '',             -- the client's filename: display text only
    created_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS uploads_user ON uploads(user_id);

-- Every answer is kept. The basics gate reads each item's earliest graded attempt (MIN(id));
-- the Apply/Project gate reads the first passing attempt that is not assisted.
CREATE TABLE IF NOT EXISTS attempts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    item_id    INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    answer     TEXT NOT NULL,                        -- JSON {choice}|{text}|{text, numbers:{field:str}, uploads:[ids]}
    meta       TEXT NOT NULL DEFAULT '{}',           -- JSON {rewatched, via: voice|typed, assisted, hints_seen}
    status     TEXT NOT NULL CHECK (status IN ('grading', 'graded', 'failed')),
    score      REAL CHECK (score BETWEEN 0 AND 1),
    passed     INTEGER CHECK (passed IN (0, 1)),
    grade      TEXT,                                 -- JSON: GradeResult | AssignmentGradeResult (+ raw model output)
    error      TEXT,
    created_at REAL NOT NULL,
    graded_at  REAL,
    CHECK ((status = 'graded') = (score IS NOT NULL AND passed IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS attempts_item ON attempts(item_id, user_id, id);
CREATE INDEX IF NOT EXISTS attempts_status ON attempts(status);

CREATE TABLE IF NOT EXISTS set_results (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    set_id     TEXT NOT NULL REFERENCES practice_sets(id) ON DELETE CASCADE,
    passed     INTEGER NOT NULL CHECK (passed IN (0, 1)),
    detail     TEXT NOT NULL DEFAULT '{}',           -- JSON {mcq_accuracy, score, attempt_id}
    decided_at REAL NOT NULL,
    PRIMARY KEY (set_id, user_id)
) STRICT;
CREATE INDEX IF NOT EXISTS set_results_user_passed ON set_results(user_id, passed, set_id);

CREATE TABLE IF NOT EXISTS reveals (                 -- hints and solutions opened on an assignment item
    user_id    INTEGER NOT NULL REFERENCES users(id),
    item_id    INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    what       TEXT NOT NULL CHECK (what IN ('hint', 'solution')),
    n          INTEGER NOT NULL DEFAULT 0,           -- hint index; 0 for the solution
    created_at REAL NOT NULL,
    PRIMARY KEY (item_id, user_id, what, n)
) STRICT;

CREATE TABLE IF NOT EXISTS tutor_qa (                -- one question during a lesson and its answer
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    lesson_id  TEXT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    t          REAL NOT NULL,                        -- lesson time when asked
    question   TEXT NOT NULL,                        -- a spoken question's transcript
    via        TEXT NOT NULL CHECK (via IN ('voice', 'typed')),
    answer     TEXT NOT NULL,
    see_beat   TEXT,
    created_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS tutor_qa_lesson ON tutor_qa(lesson_id, user_id, id);
"""


_INDEXES: tuple[tuple[str, str], ...] = (
    ("placements_status", "CREATE INDEX IF NOT EXISTS placements_status ON placements(status)"),
    ("nodes_placement", "CREATE INDEX IF NOT EXISTS nodes_placement ON nodes(placement_id)"),
    ("links_placement", "CREATE INDEX IF NOT EXISTS links_placement ON links(placement_id)"),
    ("lessons_active", "CREATE INDEX IF NOT EXISTS lessons_active ON lessons(status) WHERE status IN ('queued', 'running')"),
    ("uploads_user", "CREATE INDEX IF NOT EXISTS uploads_user ON uploads(user_id)"),
    ("attempts_status", "CREATE INDEX IF NOT EXISTS attempts_status ON attempts(status)"),
    ("set_results_user_passed", "CREATE INDEX IF NOT EXISTS set_results_user_passed ON set_results(user_id, passed, set_id)"),
)


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open `path` (default config.DB_PATH), creating the data dir, the schema and the local user if needed.

    Use `with conn:` for transactions. Raises RuntimeError, without writing to the file, for a v1 or newer database.
    """
    path = config.DB_PATH if path is None else path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0 and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'edges'").fetchone():
        conn.close()
        raise RuntimeError(
            f"{path} is a v1 ed-u database, which v2 cannot read. v1 data is test-only: move the data directory "
            f"aside (mv {path.parent} {path.parent}.v1) and v2 starts a fresh database."
        )
    if version > SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(
            f"{path} has schema version {version}, newer than supported version {SCHEMA_VERSION}."
        )
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
        conn.execute("PRAGMA journal_mode = WAL")
    if version != SCHEMA_VERSION:
        with conn:
            conn.executescript(SCHEMA)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute(
                "INSERT OR IGNORE INTO users (id, handle, created_at) VALUES (?, 'local', ?)", (LOCAL_USER, time.time())
            )
    else:
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        missing = [ddl for name, ddl in _INDEXES if name not in existing]
        if missing:
            with conn:
                for ddl in missing:
                    conn.execute(ddl)
    return conn
