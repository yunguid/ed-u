-- ed-u v2 schema (SQLite >= 3.37 for STRICT; the venv has 3.43.2). PRAGMA user_version = 2.
-- Connection pragmas (unchanged from v1): foreign_keys = ON, busy_timeout = 5000, journal_mode = WAL.
--
-- Ownership: content hangs off nodes.user_id (the library's owner); learner activity carries user_id directly.
-- Until accounts exist there is exactly one users row (id 1, handle 'local') and the server's current_user
-- dependency returns 1. Nothing else changes when auth arrives.
--
-- Every foreign-key child column whose parent rows get deleted (nodes, lessons, sets, items, threads) leads an
-- index, so a cascaded subtree delete never scans a table. users, placements and uploads are never deleted.
-- ed-u v2 synthesis: data-model track schema + hue (no pinned), lessons.tier, placement statuses, uploads.kind,
-- reveals, tutor_qa (replaces tutor_threads/tutor_messages), no 'numeric' item kind.
-- Derived, never stored: depth (from parent_id), stage per node (from lessons/practice_sets/set_results), rollups.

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
    anchor_id  INTEGER,                              -- expand: the node clicked (log: may dangle after a delete)
    status     TEXT NOT NULL CHECK (status IN ('locating', 'awaiting_choice', 'generating', 'applied', 'failed',
                                                    'cancelled', 'undone')),
    decision   TEXT,                                 -- JSON: the locate step's output (action, anchor, rationale, ...)
    ops        TEXT,                                 -- JSON: ops as applied, ids resolved; undo replays them backwards
    focus_id   INTEGER,                              -- where the galaxy flies to afterwards (may dangle)
    error      TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS placements_user ON placements(user_id, id);

-- The library: a forest (parent_id NULL = top-level subject). Containment only; "builds on" lives in links.
CREATE TABLE IF NOT EXISTS nodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,   -- never reused, so lesson dirs/ids never collide
    user_id         INTEGER NOT NULL REFERENCES users(id),
    parent_id       INTEGER,
    ord             INTEGER NOT NULL DEFAULT 0,          -- suggested learning order among siblings
    title           TEXT NOT NULL CHECK (title <> ''),
    summary         TEXT NOT NULL DEFAULT '',
    difficulty      INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 4),  -- intro|core|advanced|expert
    learner_context TEXT NOT NULL DEFAULT '',            -- "has a Bambu P1S"; inherited by the subtree in prompts
    expandable      INTEGER NOT NULL DEFAULT 1 CHECK (expandable IN (0, 1)),  -- 0: an expand found nothing deeper
    x               REAL,                                -- galaxy position, world units; NULL until the client places it
    y               REAL,
    hue             INTEGER CHECK (hue BETWEEN 0 AND 11),                    -- galaxy colour; set once for a subject
    placement_id    INTEGER REFERENCES placements(id) ON DELETE SET NULL,     -- NULL: created by hand
    created_at      REAL NOT NULL,
    UNIQUE (user_id, id),
    -- same-owner parent, enforced by the database; deleting a node deletes its subtree
    FOREIGN KEY (user_id, parent_id) REFERENCES nodes(user_id, id) ON DELETE CASCADE,
    CHECK (parent_id <> id)
) STRICT;
CREATE INDEX IF NOT EXISTS nodes_children ON nodes(user_id, parent_id, ord);

-- Soft cross-links. builds_on: src builds on dst (dst is a foundation; a suggestion, never a lock).
-- related: symmetric, stored once with src_id < dst_id. At most one link per unordered pair.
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

-- Video lessons, attached to any node. kind is fixed at creation: 'overview' when the node had children.
CREATE TABLE IF NOT EXISTS lessons (
    id         TEXT PRIMARY KEY,                     -- 12 hex chars; files in data/lessons/<id>/
    node_id    INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('overview', 'concept')),
    tier       TEXT NOT NULL DEFAULT 'basics' CHECK (tier IN ('basics', 'intermediate', 'advanced')),
    status     TEXT NOT NULL CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    stage      TEXT,
    error      TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS lessons_node ON lessons(node_id, created_at);

-- The practice ladder. basics = a lesson's checkpoints + explain question (imported when the lesson is ready);
-- advanced = the Apply task (an AssignmentSpec, level apply); assignment = the Project task (level project). A retake is a new lesson, so a new set.
CREATE TABLE IF NOT EXISTS practice_sets (
    id         TEXT PRIMARY KEY,                     -- 12 hex chars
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
    local_id   TEXT NOT NULL,                        -- lesson checkpoints keep c1.., the explain question is 'final'
    ord        INTEGER NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('prediction', 'mcq', 'written', 'assignment')),
    prompt     TEXT NOT NULL,                        -- JSON shown to the learner
    answer_key TEXT NOT NULL,                        -- JSON; never served before the item's first graded attempt
    UNIQUE (set_id, local_id)
) STRICT;

-- Files the learner adds to an answer (photos, PDFs, spreadsheets, text). Accepted only after sniffing and
-- sandboxed normalization; data/uploads/<id>/orig (0600, never served) + normalized.<ext> (what the grader sees).
-- Audio is never stored: transcription deletes the recording after decoding.
CREATE TABLE IF NOT EXISTS uploads (
    id         TEXT PRIMARY KEY,                     -- 16 hex chars
    user_id    INTEGER NOT NULL REFERENCES users(id),
    kind       TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'spreadsheet', 'text')),
    mime       TEXT NOT NULL,                        -- of the normalized file
    bytes      INTEGER NOT NULL,                     -- of the original
    sha256     TEXT NOT NULL,                        -- of the original
    name       TEXT NOT NULL DEFAULT '',             -- the client's filename: display text only
    created_at REAL NOT NULL
) STRICT;

-- Every answer, kept (v1 kept only first attempts). Gates use each item's earliest graded attempt.
CREATE TABLE IF NOT EXISTS attempts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    item_id    INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    answer     TEXT NOT NULL,                        -- JSON {choice}|{text}|{number, unit, work}, + {uploads: [ids]}
    meta       TEXT NOT NULL DEFAULT '{}',           -- JSON {rewatched, via: "voice"|"typed", assisted, hints_seen}
    status     TEXT NOT NULL CHECK (status IN ('grading', 'graded', 'failed')),
    score      REAL CHECK (score BETWEEN 0 AND 1),
    passed     INTEGER CHECK (passed IN (0, 1)),
    grade      TEXT,                                 -- JSON: GradeResult, or {correct_choice, feedback} for an MCQ
    error      TEXT,
    created_at REAL NOT NULL,
    graded_at  REAL,
    CHECK ((status = 'graded') = (score IS NOT NULL AND passed IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS attempts_item ON attempts(item_id, user_id, id);

-- A set's gate decision per learner. basics: decided once, by first graded attempts (v1 lesson gate).
-- advanced/assignment: upgraded to passed by the first passing attempt that was not assisted (made after the
-- solution was revealed); resubmitting is encouraged.
CREATE TABLE IF NOT EXISTS set_results (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    set_id     TEXT NOT NULL REFERENCES practice_sets(id) ON DELETE CASCADE,
    passed     INTEGER NOT NULL CHECK (passed IN (0, 1)),
    detail     TEXT NOT NULL DEFAULT '{}',           -- JSON {mcq_accuracy, score, attempt_id}
    decided_at REAL NOT NULL,
    PRIMARY KEY (set_id, user_id)
) STRICT;

-- Hints and reference solutions the learner opened on an assignment item. An attempt made after a 'solution'
-- row exists is assisted and cannot pass the set.
CREATE TABLE IF NOT EXISTS reveals (
    user_id    INTEGER NOT NULL REFERENCES users(id),
    item_id    INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    what       TEXT NOT NULL CHECK (what IN ('hint', 'solution')),
    n          INTEGER NOT NULL DEFAULT 0,           -- hint index; 0 for the solution
    created_at REAL NOT NULL,
    PRIMARY KEY (item_id, user_id, what, n)
) STRICT;

-- One question asked during a lesson (typed, or spoken and transcribed) and the tutor's answer.
CREATE TABLE IF NOT EXISTS tutor_qa (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    lesson_id  TEXT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    t          REAL NOT NULL,                        -- lesson time (s) when the learner asked
    question   TEXT NOT NULL,                        -- a spoken question's transcript
    via        TEXT NOT NULL CHECK (via IN ('voice', 'typed')),
    answer     TEXT NOT NULL,
    see_beat   TEXT,                                 -- beat id offered as a "Replay m:ss" chip
    created_at REAL NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS tutor_qa_lesson ON tutor_qa(lesson_id, user_id, id);
