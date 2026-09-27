# ed-u architecture (v2)

ed-u runs on this laptop. It is a **personal encyclopedia of world knowledge**, drawn as one zoomable
**galaxy**: every subject the learner has added (cooking, private equity, 3D printing, taxes, ...) is a cluster
of stars in a single map. The learner types or says what they want to learn, often with personal context ("I'm
learning 3D printing, I have a Bambu printer"). Claude looks at the whole library, decides where the topic
belongs and how it connects to what is already there, and writes a new branch that spawns into the galaxy.
Every node can become a 3Blue1Brown-style lesson: Claude writes the plan and the Manim code, Manim renders it,
TTS narrates it, and the player stops at checkpoints. After the lesson, practice escalates from checks to an
applied problem to a real project the learner does and submits (numbers, text, a spreadsheet, a PDF, a photo),
which Claude grades. While watching, the learner can hold a key and ask a question out loud.

ed-u is not a Q&A tool. A one-off question goes to Claude or ChatGPT; ed-u is where understanding accumulates.

This document replaces the v1 architecture. It was synthesized on 2026-09-25 from six design tracks whose
prototypes all ran (paths in "Evidence index"). "Measured" numbers come from those runs; **hypothesis:** marks
what was not tested. Where tracks disagreed, the choice and its reason are in "Decisions between tracks".

## What the learner asked for, and where it is

| Asked for | Where | Status |
|---|---|---|
| A personal encyclopedia, not a Q&A tool | intro; the tutor is scoped to the lesson being watched | covered |
| One galaxy across all subjects; move around (pan/zoom); new nodes spawn and connect into it; keep the current look | Galaxy | covered; the canvas redraws v1's fonts and near-zoom topic cards (`galaxy/shots/canvas-lib-near.png`) |
| Type a topic with personal context; Claude inspects the structure, picks the layer and the connections, with serious algorithms | Placement (BM25 pre-pass, locate, code policies, generate, validate, cross-link pass) + galaxy insert | covered; typed or spoken (mic in the composer) |
| Top-down tree; a new subject starts at 3 levels (~25-40 nodes); deeper on click; prerequisites soft | Why a tree; Placement step 5; Expand | covered (seed runs created 36-45 nodes per new subject) |
| Every node can become a 3Blue1Brown-style lesson with checkpoints | Lessons (overview for a node with children, concept for a leaf) | covered |
| Practice escalates: basic questions, then harder, then in-depth assignments the learner does and submits | Practice ladder (Check/Explain, Apply, Project) | covered for concept lessons; **a node whose lesson is an overview gets no Apply/Project** (decision 10) |
| Submissions can be anything: a file, a photo, a number or calculation, a written answer; Claude grades | Practice ladder, Uploads, Grading | covered for photos, PDF, xlsx, docx, text and source files, numbers (code-checked), written or dictated text. **Not accepted:** audio, video, 3D model files (.stl/.3mf); `claude -p` cannot read them, so the task asks for a photo or export instead |
| Speak a question when confused and get help in context | Voice tutor (lesson); mic in every answer box | covered in lessons; in an Apply/Project task the learner can dictate an answer and use hints, but there is no tutor Q&A there (open question below) |
| OpenAI narration; pacing and captions that are easy to follow | Pacing and captions; WP7 | pacing and per-sentence captions built and measured with `say`; **OpenAI path unmeasured** (key 401) |
| Later: accounts and a hosted database; design for it, don't build it | `user_id` on every activity row, `current_user()`, port notes in Risks | covered, not built |

## Why a tree again (and what the links are for)

- Musk, r/IAmA, 2015-01-05:
  > view knowledge as sort of a semantic tree -- make sure you understand the fundamental principles,
  > ie the trunk and big branches, before you get into the leaves/details or there is nothing for
  > them to hang on to

  (<https://www.reddit.com/r/IAmA/comments/2rgsan/i_am_elon_musk_ceocto_of_a_rocket_company_ama/cnfre0a/>)
- George Hotz, "what is programming? (noob lessons!)", 2020-07-31, 52:42
  (<https://www.youtube.com/watch?v=N2bXEUSAiTI&t=3162s>): "whenever you learn new information it fits into
  the tree"; "if you have some nodes nearby you can kind of interpolate to it".

v1 made a prerequisite DAG the source of truth and gated nodes on it. The learner chose differently for v2:

- **The source of truth is a containment tree** (a forest): domain > area > sub-area > concept > deeper. A
  node's parent is what it is *part of*, not what it needs. Top-level nodes are subjects; the galaxy draws a
  virtual centre they orbit.
- **Soft links carry everything else.** `builds_on` (directed, acyclic: "src builds on dst") keeps v1's
  multi-prerequisite expressiveness (chain rule builds on derivatives *and* composition); `related` connects
  across subjects (wine pairing to acid balance in cooking). Links are suggestions. **Nothing is locked.**
- **Lessons still interpolate from nearby nodes.** The lesson context carries the path to the root, what the
  node builds on (marked learned or not), its siblings, its children and the learner's stated context.
- **A new subject starts at 3 levels** (root, areas, sub-areas; measured 36-45 nodes). Deeper levels are
  generated when the learner expands a node.

## Runtime pieces

```
web/ (Vite 8 + React 19 + Canvas2D galaxy + d3-quadtree + KaTeX)  --HTTP/SSE-->  edu.server (FastAPI, 127.0.0.1)
   mic: getUserMedia + MediaRecorder (webm/opus or mp4/AAC)                       |  routers: edu.api.*
                                                                                    |
      edu.jobs (in-process asyncio jobs; slots: lesson 1, structure 1, practice 1; one SSE event bus)
          |                         |                                   |
  edu.placement               edu.pipeline                        edu.assignments
  (library view, BM25,        plan -> critique -> revise ->       (spec generate + validate + blind check;
   locate -> generate ->      [tts per sentence | apply spec]     grade: code numbers + claude rubric)
   validate -> apply ops      -> scenes [codegen, static check,        |
   -> link pass)              probe, render, frame QA] -> assemble  edu.ingest (sniff + normalize in sandbox-exec)
          |                         |           |        |
       edu.store (SQLite)     edu.llm (claude -p)  edu.narration/edu.tts   edu.render (manim 0.21.0 in sandbox-exec)
                                    |
       edu.tutor (lesson moment + frames) -- edu.llm.stream_text        edu.stt (mlx-whisper small.en, local GPU)
```

- **LLM access** (unchanged from v1). `claude -p` against the learner's Claude Max login, with
  `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` removed from the child environment; model `claude-opus-5-5`,
  `--safe-mode`, `--no-session-persistence`, an empty temp cwd, `--json-schema` for structured output. Never
  the paid API.
- **TTS.** OpenAI `gpt-4o-mini-tts-2025-12-15` (voice `cedar`) **synthesized per sentence**, then paced and
  joined by `edu.narration`. `EDU_TTS=say` selects macOS `say -r 110` for offline work; it is an explicit
  setting, never an automatic fallback. As of 2026-09-25 14:40 EDT (re-checked in review) the OpenAI key
  still returned HTTP 401 (`curl https://api.openai.com/v1/models`), so every v2 measurement used `say`.
- **STT.** Local `mlx-whisper` (`mlx-community/whisper-small.en-mlx`) on the M3 Max GPU. Audio never leaves the
  Mac and is never stored.
- **Rendering.** Unchanged: the AST check is an early rejection; `sandbox-exec` is the boundary.
- **Storage.** SQLite (stdlib `sqlite3`, WAL, `STRICT` tables) plus files under `data/`. Every activity row
  carries `user_id`; until accounts exist there is one user (id 1).

## Data directory

```
data/edu.sqlite                      PRAGMA user_version = 2; a v1 file is refused (see Migration)
data/jobs.lock                       flock held by the one process that runs jobs (unchanged)
data/llm_calls.jsonl                 one line per claude -p call (+ "attachments": [block types], "stream": bool)
data/tts_cache/<hash>.wav            per-sentence narration cache, keyed by provider settings + say rate + text
data/lessons/<lesson_id>/
  context.json                       edu.store.lesson_context (v2 shape below)
  plan.json                          LessonPlan (beats hold sentences + diagram); plan.draft.json, critique.json
  audio/sentences/<beat>_<k>.wav     one wav per sentence, edge-trimmed (48 kHz mono 16-bit)
  audio/<beat_id>.wav                the beat: sentences joined with 350 ms pauses + a 600 ms tail
  audio/narration.json               {stats:{voice_wpm, tempo, ...}, beats:{<beat>:{duration, sentences:[{start,end,text}]}}}
  scenes/<scene_id>/...              as v1; beats.json gains "sentences":[{start,end}] per beat
  assignment.apply.json              concept lessons only: the validated Apply AssignmentSpec
  assignment.apply.{draft,problems,blind}.json
  lesson.mp4, captions.vtt           captions: one cue per sentence (first word to next sentence's first word)
  answer_key.json, manifest.json     as v1
data/practice/<set_id>/              project specs generated on demand: spec.json, draft, problems, blind
data/uploads/<upload_id>/
  orig                               mode 0600, never served, never opened outside the sandboxed worker
  normalized.<jpg|png|pdf|txt>       what the grader sees
  ingest.json                        {kind, display name, sha256, bytes, pages?, warnings}
```

Tutor frames are extracted to a temp dir per question and deleted after the call. Recordings are decoded
from a temp file that is deleted before transcription returns.

## Decisions between tracks

Each item: what the tracks said, the choice, and why.

1. **Where galaxy positions live.** Data-model: `x, y, pinned` on `nodes`, `PUT /api/layout` upsert. Galaxy:
   a separate `node_layout(x, y, hue)` table with an insert-only `POST`. **Choice:** columns `x, y, hue` on
   `nodes`, no `pinned`, insert-only `POST /api/layout` (`COALESCE(x, :x)`) that returns the stored rows.
   Why: one row per node already exists and cascades; the chosen canvas renderer has pan/zoom but no node
   dragging, so `pinned` has no producer; insert-only lets a second tab adopt the first tab's placement.
2. **What a move does to positions** (neither track specified it). **Choice:** a `move` (umbrella, `PATCH
   parent_id`, undo of a move) clears `x, y` of the moved subtree in the same transaction; the client
   re-places it with the galaxy `insert()`. Measured (synthesis run, `synthesis/umbrella-layout.ts`, galaxy
   code unchanged): an umbrella adopting 2 of 8 subjects re-placed 87 nodes in 42 ms; on the 2k set, 3 of 12
   subjects = 526 nodes in 127 ms; 0 displacement of every other node, 0 overlaps, no fallback.
3. **Galaxy insert fallback.** Galaxy: local d3-force relaxation when no candidate spot is free (never
   triggered in 69 inserts; 0 more in the 3 synthesis runs). **Choice:** drop d3-force; instead extend the
   candidate radius beyond 3.2x of the ring until a spot is free. Why: relaxation moves existing nodes, which
   breaks the rule that nothing already placed ever moves, and it is one dependency fewer. **Hypothesis:** the
   widened search always terminates (space outside the library's bounding box is empty); WP1 must force this
   case in a test.
4. **Placement commit.** Data-model: auto-apply + undo for everything. Placement: preview gate. **Choice:** the
   placement track's gate: `umbrella` always waits for Accept; confidence < 0.7 waits for a choice; everything
   else auto-commits with a persistent Undo. Why: umbrella is the most judgment-dependent action (Finance kept
   taxes separate, arguably right), and the least stable request (Bambu X1C, confidence 0.55-0.7) produced 3
   distinct placements in 9 runs.
5. **Structure-job concurrency.** **Choice:** one structure slot shared by topic placements and expands
   (data-model), so two adds can't both create the same parent from stale snapshots (hypothesis: not
   reproduced). A placement waiting for the learner's choice does not hold the slot; when the learner chooses,
   generation re-queues and `build_ops` validates against the current library.
6. **Interactive LLM concurrency: 2 -> 3.** v2 adds tutor answers (5-8 s), placement locate/generate/link
   pass (8/35/5 s) and assignment grading (15-37 s) to the interactive semaphore. With 2 slots a photo grading
   plus a placement generate would block a tutor question for up to ~37 s. The placement track ran up to ~9
   concurrent `claude -p` calls with 0 failures; 3 interactive + 4 background = 7 at most.
7. **Node difficulty vs lesson tier.** Placement/data-model: `difficulty` 1-4 (intro|core|advanced|expert)
   on nodes. Lesson track: tiers basics|intermediate|advanced, default basics, per-node override.
   **Choice:** keep `nodes.difficulty`; store `tier` on the **lessons** row, set at creation from difficulty
   (1-2 basics, 3 intermediate, 4 advanced) by `store.create_lesson` (WP0). No per-request override and no
   tier picker (nobody asked for one; review cut). Why: no new node column, and deeper expanded nodes
   (difficulty 3-4) get a matching register. **Hypothesis:** only basics plans were ever generated; WP3 must
   plan one intermediate and one advanced node before this default ships.
8. **Learner context vs learner note.** **Choice:** `context.json` carries both `learner_context` (stored on
   nodes, inherited, editable; nearest first) and `request` (the verbatim text of the placement that created
   the node's branch).
9. **The practice ladder.** Data-model rungs basics|advanced|assignment with generic items; assignment track
   Check|Explain|Apply|Project. **Choice:** `basics` = in-lesson checks + the explain question (v1 lesson
   gate, unchanged); `advanced` = the **Apply** task (AssignmentSpec level `apply`); `assignment` = the
   **Project** task (level `project`). Item kinds: `prediction`, `mcq`, `written`, `assignment`. The
   data-model's `numeric` kind is dropped: numbers are fields inside an assignment item, checked by code.
10. **When the Apply task is generated.** Data-model: a practice job. Assignment track: a pipeline stage
    concurrent with TTS and scenes. **Choice:** pipeline stage for concept lessons; its failure does not fail
    the lesson (ERROR log, `assignment` stage event with status error, and
    `POST /api/nodes/{id}/practice {rung:"advanced"}` retries it). Project specs are generated on demand.
    Overview lessons get no Apply or Project. **Hypothesis:** it adds ~0 s to a ~15 min lesson; not measured
    in a pipeline, and its 60-100 s of calls compete with scene codegen for the 4 background slots.
    Apply and Project are generated from a lesson plan (`generate(node, lesson, level, learner_context)`,
    `assignments/proto/edu_assign/generate.py:48`), so both need a **ready concept lesson** on the node.
    "Concept" is the lesson's fixed kind, not whether the node has children now: a leaf expanded after its
    concept lesson keeps its Apply/Project.
11. **Gate for Apply and Project.** Data-model: advanced decided once. Assignment track: resubmission
    encouraged; the reference solution is revealed after a pass or on explicit request. **Choice:** both
    AssignmentSpec rungs pass on the **first passing attempt that is not assisted** (made before any
    `solution` reveal for that item). Every attempt is kept. A new `reveals` table records hints and solutions.
12. **What is revealed when.** **Choice:** lesson items (prediction, mcq, written) as v1: the answer key after
    the first graded attempt. Assignment items: the rubric never (its criteria state the answer); hints one at
    a time on request; the reference solution after a pass, or on request after at least one graded attempt.
13. **Grading transport.** Data-model: synchronous. Assignment track: job + SSE. **Choice:** synchronous for
    mcq/prediction (instant) and written (median 8.2 s, max 12.6 s over 34 calls); **asynchronous** for
    assignment items: `202` with the attempt id and the code-checked numbers immediately, then an `attempt`
    SSE event (measured grading call durations: text/xlsx median 14.5 s, PDF 16.5 s, photo median 29.1 s, max
    36.8 s; these are uncontended `claude -p` times. The trial ran 9 gradings at once through v1's 2-slot
    semaphore and their wall times were 15.0-61.8 s, `assignments/trials/results/summary.json`).
14. **Uploads.** Data-model: a generic `uploads` table, raw-body POST, files served by id. Assignment track:
    per-submission PUT, sandboxed normalization, originals never served. **Choice:** the generic table and
    `POST /api/uploads` (raw body), running the assignment track's sniff + sandboxed normalization + limits
    at upload time; only re-encoded images are ever served back (`/preview`, `nosniff`). Why: one upload path
    for every answer box, and the assignment track's security findings (an uploaded HTML page served
    same-origin could call the API) hold for any upload.
15. **Audio.** Data-model: recordings stored as uploads. Voice: never stored. **Choice:** never stored.
    `POST /api/transcriptions` takes the audio body, decodes it, deletes it, and returns text.
16. **Tutor storage.** Data-model: `tutor_threads` + `tutor_messages` with uploads and audio. Voice: an event
    kind. **Choice:** one `tutor_qa` table, lesson-scoped, one row per exchange. Why: the tutor is scoped to
    the lesson being watched; threads, attachments and audio had no producer.
17. **Tutor transport.** Data-model: synchronous JSON. Voice: streamed. **Choice:** streamed
    (`text/event-stream` response to a POST). Measured: first text 2.81-4.47 s vs full answer 5.0-8.4 s.
18. **`edu.llm` content order.** Voice needs a cached prefix first; assignments need document blocks.
    **Choice:** one order for every call: `[prefix text (cache_control ephemeral, ttl 1h), images,
    attachments, prompt text]`. A 5 m-TTL block after the CLI's own 1 h system-prompt cache was rejected with
    HTTP 400 (reported by the voice track; the error is not in its saved results, and WP0's cache check
    re-verifies the `ttl: "1h"` block), hence `ttl: "1h"`.
19. **Web research during placement.** v1 curriculum used `web=True`. **Choice:** off (placement track: outlines,
    including Bambu X1C specifics, came out plausible without it). Lesson plan and critique keep `web=True`.
20. **Where pydantic models live.** Assignment track: move into `edu.schemas`. **Choice:** `edu/schemas.py`
    holds lesson-plan models only (owned by WP3); placement, assignment and tutor models live in their own
    modules, so parallel builders don't edit one file.
21. **Quote matching.** **Choice:** v1's matcher stays for written lesson answers (proven in v1); the
    assignment grader uses the whitespace-free NFKC matcher (needed for PDF line-wrap splits such as
    "doll ars"; all 17 real trial verdicts unchanged under it).
22. **Umbrella colour** (no track decided it). **Choice:** a new umbrella takes the hue of its largest adopted
    subject (by node count), so the biggest existing galaxy keeps its colour. A design choice, not measured.
23. **Graph updates.** All tracks agree: clients refetch the whole snapshot (13.6 ms server-side and 580 KB
    raw / 29.8 KB gzipped at 2,004 nodes) and the galaxy diffs it. No delta events.
24. **Library view size** (added in review). Placement track: full outline up to ~30k tokens, fisheye with
    `expand_ids` rounds above. **Choice:** full outline only; fisheye deferred. Why: the full outline was run
    at 4,353 nodes (~62k prompt tokens, `placement/runs/full120`) and agreed with expectations on 9/10 raw
    decisions, the same as fisheye at that size; median locate 10.6 s vs 9.4 s. The only gain is quota: $0.48-0.52
    vs $0.17-0.20 list per locate at 4.4k nodes ($0.21-0.25 at ~1.8k), `placement/data/llm_calls.jsonl`. A new
    library reaches 4k nodes only after ~100 subjects. Revisit if the library passes ~4k nodes or quota bites;
    the prototype stays in `placement/lib.py` and `place.py`.

## Store (`edu.db`, `edu.store`)

`edu.store` replaces `edu.graph`. It is the data-model track's `model.py` plus the deltas above, validated in
`synthesis/` (15 tests pass: the track's 10 plus 5 for the deltas; mutating insert-only positions or the
move-clears-positions rule fails 2 of them).

### SQL (SQLite 3.43.2, `STRICT`; connection pragmas `foreign_keys=ON`, `busy_timeout=5000`, WAL)

```sql
CREATE TABLE users (id INTEGER PRIMARY KEY, handle TEXT NOT NULL UNIQUE, created_at REAL NOT NULL) STRICT;

-- One "add a topic" request (kind topic) or one expand click (kind expand), and what was done with it.
CREATE TABLE placements (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    kind       TEXT NOT NULL CHECK (kind IN ('topic', 'expand')),
    text       TEXT NOT NULL,                  -- the learner's words, verbatim ('' for a plain expand)
    anchor_id  INTEGER,                        -- expand: the node clicked (a log; may dangle after a delete)
    status     TEXT NOT NULL CHECK (status IN ('locating', 'awaiting_choice', 'generating', 'applied', 'failed',
                                               'cancelled', 'undone')),
    decision   TEXT,                           -- JSON: Locate output after code policies (+ alternatives)
    ops        TEXT,                           -- JSON: ops as applied, ids resolved; undo replays them backwards
    focus_id   INTEGER,                        -- where the galaxy flies afterwards (may dangle)
    error      TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX placements_user ON placements(user_id, id);

-- The library: a forest (parent_id NULL = subject). Containment only; "builds on" lives in links.
CREATE TABLE nodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,  -- never reused
    user_id         INTEGER NOT NULL REFERENCES users(id),
    parent_id       INTEGER,
    ord             INTEGER NOT NULL DEFAULT 0,          -- suggested learning order among siblings
    title           TEXT NOT NULL CHECK (title <> ''),
    summary         TEXT NOT NULL DEFAULT '',
    difficulty      INTEGER NOT NULL DEFAULT 2 CHECK (difficulty BETWEEN 1 AND 4),  -- intro|core|advanced|expert
    learner_context TEXT NOT NULL DEFAULT '',            -- "owns a Bambu Lab printer"; inherited by the subtree
    expandable      INTEGER NOT NULL DEFAULT 1 CHECK (expandable IN (0, 1)),  -- 0: an expand found nothing deeper
    x REAL, y REAL,                                      -- galaxy world units; NULL until the client places it
    hue             INTEGER CHECK (hue BETWEEN 0 AND 11),-- galaxy colour, set once for a subject
    placement_id    INTEGER REFERENCES placements(id) ON DELETE SET NULL,
    created_at      REAL NOT NULL,
    UNIQUE (user_id, id),
    FOREIGN KEY (user_id, parent_id) REFERENCES nodes(user_id, id) ON DELETE CASCADE,  -- same-owner parent
    CHECK (parent_id <> id)
) STRICT;
CREATE INDEX nodes_children ON nodes(user_id, parent_id, ord);

-- Soft links. builds_on: src builds on dst (acyclic). related: symmetric, stored once with src_id < dst_id.
CREATE TABLE links (
    id INTEGER PRIMARY KEY,
    src_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    dst_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('builds_on', 'related')),
    why TEXT NOT NULL DEFAULT '',
    placement_id INTEGER REFERENCES placements(id) ON DELETE SET NULL,
    created_at REAL NOT NULL,
    CHECK (src_id <> dst_id), CHECK (kind = 'builds_on' OR src_id < dst_id)
) STRICT;
CREATE UNIQUE INDEX links_pair ON links(min(src_id, dst_id), max(src_id, dst_id));
CREATE INDEX links_src ON links(src_id);
CREATE INDEX links_dst ON links(dst_id);

CREATE TABLE lessons (
    id TEXT PRIMARY KEY,                                  -- 12 hex; files in data/lessons/<id>/
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('overview', 'concept')),        -- fixed at creation
    tier TEXT NOT NULL DEFAULT 'basics' CHECK (tier IN ('basics', 'intermediate', 'advanced')),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'ready', 'failed')),
    stage TEXT, error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX lessons_node ON lessons(node_id, created_at);

-- basics = a lesson's checks + explain question; advanced = Apply task; assignment = Project task.
CREATE TABLE practice_sets (
    id TEXT PRIMARY KEY,
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    rung TEXT NOT NULL CHECK (rung IN ('basics', 'advanced', 'assignment')),
    lesson_id TEXT UNIQUE REFERENCES lessons(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    CHECK ((rung = 'basics') = (lesson_id IS NOT NULL))
) STRICT;
CREATE INDEX practice_sets_node ON practice_sets(node_id);

CREATE TABLE practice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id TEXT NOT NULL REFERENCES practice_sets(id) ON DELETE CASCADE,
    local_id TEXT NOT NULL,                 -- c1.. and 'final' for lesson items; 'task' for an assignment
    ord INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('prediction', 'mcq', 'written', 'assignment')),
    prompt TEXT NOT NULL,                   -- JSON the learner sees (an assignment: learner_view(spec))
    answer_key TEXT NOT NULL,               -- JSON never served whole (an assignment: the full spec)
    UNIQUE (set_id, local_id)
) STRICT;

CREATE TABLE uploads (
    id TEXT PRIMARY KEY,                    -- 16 hex
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'spreadsheet', 'text')),
    mime TEXT NOT NULL,                     -- of the normalized file
    bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,   -- of the original
    name TEXT NOT NULL DEFAULT '',          -- the client's filename: display text only
    created_at REAL NOT NULL
) STRICT;

-- Every answer is kept. The basics gate reads each item's earliest graded attempt (MIN(id));
-- the Apply/Project gate reads the first passing attempt that is not assisted.
CREATE TABLE attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    item_id INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    answer TEXT NOT NULL,                   -- JSON {choice}|{text}|{text, numbers:{field:str}, uploads:[ids]}
    meta TEXT NOT NULL DEFAULT '{}',        -- JSON {rewatched, via: voice|typed, assisted, hints_seen}
    status TEXT NOT NULL CHECK (status IN ('grading', 'graded', 'failed')),
    score REAL CHECK (score BETWEEN 0 AND 1),
    passed INTEGER CHECK (passed IN (0, 1)),
    grade TEXT,                             -- JSON: GradeResult | AssignmentGradeResult (+ raw model output)
    error TEXT, created_at REAL NOT NULL, graded_at REAL,
    CHECK ((status = 'graded') = (score IS NOT NULL AND passed IS NOT NULL))
) STRICT;
CREATE INDEX attempts_item ON attempts(item_id, user_id, id);

CREATE TABLE set_results (
    user_id INTEGER NOT NULL REFERENCES users(id),
    set_id TEXT NOT NULL REFERENCES practice_sets(id) ON DELETE CASCADE,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    detail TEXT NOT NULL DEFAULT '{}',      -- JSON {mcq_accuracy, score, attempt_id}
    decided_at REAL NOT NULL,
    PRIMARY KEY (set_id, user_id)
) STRICT;

CREATE TABLE reveals (                      -- hints and solutions opened on an assignment item
    user_id INTEGER NOT NULL REFERENCES users(id),
    item_id INTEGER NOT NULL REFERENCES practice_items(id) ON DELETE CASCADE,
    what TEXT NOT NULL CHECK (what IN ('hint', 'solution')),
    n INTEGER NOT NULL DEFAULT 0,           -- hint index; 0 for the solution
    created_at REAL NOT NULL,
    PRIMARY KEY (item_id, user_id, what, n)
) STRICT;

CREATE TABLE tutor_qa (                     -- one question during a lesson and its answer
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    lesson_id TEXT NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
    t REAL NOT NULL,                        -- lesson time when asked
    question TEXT NOT NULL,                 -- a spoken question's transcript
    via TEXT NOT NULL CHECK (via IN ('voice', 'typed')),
    answer TEXT NOT NULL, see_beat TEXT, created_at REAL NOT NULL
) STRICT;
CREATE INDEX tutor_qa_lesson ON tutor_qa(lesson_id, user_id, id);
```

The full file with comments is `synthesis/schema.sql`. Every foreign-key child column whose parent gets deleted
leads an index: the data-model track measured a 205-node subject delete at 34.1 ms with table scans and 6.5 ms
after re-keying; the synthesis test asserts `SEARCH` plans for the two new tables. `users`, `placements` and
`uploads` are never deleted (upload files of a deleted subtree stay on disk, like v1's lesson files).

### Semantics

- **Derived, never stored:** depth, "has children", a node's stage, rollups. A stored kind or level would drift
  when an umbrella changes depths.
- **Stage** per (user, node): `new`; `started` (the node has a lesson or practice set); `learned` (a basics set
  passed); `practiced` (an advanced set passed); `mastered` (an assignment set passed). Overview nodes stop at
  `learned`, because they get no Apply or Project.
- **Rollup** per node: over its subtree including itself, `{total, started, learned, practiced, mastered}`,
  each counting nodes at that stage or higher. One O(n) post-order pass in Python inside `snapshot` (1.94 ms
  at 2,004 nodes; the pure-SQL recursive CTE was 6.3 ms, a closure table 2.8 ms plus 7,430 rows).
- **Link rules** (`add_link`): endpoints owned by the user; no link between a node and its own ancestor or
  descendant (the tree already says it); at most one link per unordered pair; `builds_on` stays acyclic
  (recursive CTE). 0.22 ms per insert with all checks.
- **Moves** re-parent one row and clear the moved subtree's `x, y`: 0.8 ms median (max 1.56, 7 runs) for a
  205-node subtree including commit, measured in `synthesis/` on the 2,004-node library (0.17 ms without the
  clear).
- **`apply_ops`** runs a placement's ops in one transaction: a bad `create` or `move` aborts it all; a bad
  `link` is skipped and reported in `rejected`. Ops:
  `{"op":"create","key","parent": id|key|null,"title","summary","difficulty","learner_context","ord"?}`,
  `{"op":"move","id","to": id|key|null}`, `{"op":"link","src","dst","kind","why"}` (src/dst: id or key).
  Returns `{key_to_id, created, moved, links, rejected, focus_id}`; stores `create{id}`,
  `move{id,from,from_ord,to}`, `link{id}`.
- **`undo_placement`** moves adopted subjects back (parent and sibling `ord`) **before** deleting created nodes
  (the reverse order would cascade into the adopted subjects; a mutation test catches it), deletes the
  placement's links, and sets `undone`. `409` once a node the undo would delete (a created node's subtree minus
  the adopted subjects below it) has a lesson or practice set or was not created by this placement, or once an
  adopted subject was moved or deleted since.
- **Deleting a node** deletes its subtree (FK cascade: links, lessons, sets, items, attempts, results,
  reveals, tutor_qa); `409` while a lesson in the subtree is queued or running. Lesson and upload files stay.
- **Basics gate** (v1's lesson gate, unchanged): after the first graded final, first-attempt accuracy on
  `check` items >= 0.75 with unanswered counted wrong, and the final's `GradeResult.passed`. Decided once;
  a retake is a new lesson and so a new set.
- **Apply/Project gate:** the set passes on the first graded attempt with `passed` and not `assisted`.
  `assisted` is set at submission time if a `solution` reveal exists for that item and user. A failing
  attempt writes no `set_results` row (only the pass does), so it never blocks a later pass.
- **Lesson creation** (`create_lesson`, WP0): sets `kind` from the graph (children -> overview) and `tier`
  from difficulty (decision 7); `lesson_context` adds `tier` and `request` (the synthesis `model.py` has
  neither yet).
- **Startup** (`fail_interrupted`): lessons queued/running -> failed (as v1); placements locating/generating
  -> failed; attempts grading -> failed with error "interrupted". `awaiting_choice` placements are left as
  they are (they hold no job).

### Functions (every one takes `user_id`; a FastAPI dependency `current_user()` returns 1)

`connect`, `snapshot`, `node_detail`, `lesson_context`, `create_node`, `patch_node`, `delete_subtree`,
`add_link`, `delete_link`, `place_positions`, `start_placement`, `set_placement_status`, `apply_ops`,
`undo_placement`, `list_placements`, `create_lesson`, `import_lesson_set`, `import_assignment_set`,
`start_attempt`, `finish_attempt`, `decide_basics_gate`, `decide_assignment_gate`, `reveal`, `add_tutor_qa`,
`list_tutor_qa`, `fail_interrupted`. `NotFound` -> 404 and `Conflict` -> 409 as in v1. Of these, the
synthesis prototype has `connect`, `snapshot`, `lesson_context`, `delete_subtree`, `add_link`,
`place_positions`, `start_placement`, `apply_ops`, `undo_placement`, `import_lesson_set`,
`decide_basics_gate` (+ `record_graded_attempt`); the rest are new in WP0 and covered only by WP0's tests.

### `context.json` (lesson context, v2)

```json
{"node": {"id", "title", "summary", "difficulty"},
 "lesson_kind": "overview|concept", "tier": "basics|intermediate|advanced",
 "path": [{"id", "title", "summary"}],                  // root first, excluding the node
 "learner_context": ["owns a Bambu Lab printer", ...],  // nearest first
 "request": "I'm learning 3D printing, I have a Bambu printer" | null,
 "children": [{"id", "title", "stage", "summary"}],
 "siblings": [{"id", "title", "stage"}],
 "builds_on": [{"id", "title", "stage", "summary", "path", "why"}],
 "built_on_by": [{"id", "title", "stage", "path"}],
 "related": [{"id", "title", "stage", "path", "why"}]}
```

2.2 ms for a depth-3 node on the 2,004-node library.

The lesson track planned its lessons from a hand-written context of a different shape: it carried
`node.learning_goals` (removed in v2) and no personal learner context (`lesson/data/lessons/lbo/context.json`:
`"learner_note": "private equity"`). **Hypothesis:** plans are as well scoped without node goals, and a
stored context such as "owns a Bambu Lab printer" shows up in the lesson and its tasks. WP3 and WP6 test both.

## Placement (`edu.library`, `edu.placement`)

`edu.library` is an in-memory view of one user's library built from the store for prompts: full outline
rendering, title normalization, BM25, subtree relevance, `check_tree`. `edu.placement` runs the steps
below as one job in the structure slot. All calls go through `edu.llm.structured`, `web=False`,
`interactive=True`.

### Steps

0. **Lexical pre-pass (code, < 50 ms).** BM25 over title (x3) + ancestor path + summary; an order-insensitive
   normalized-title key (casefold, light stemming, stopwords incl. basics/intro/fundamentals/"in depth"), so
   "Private equity basics" == "Private Equity"; subtree relevance = max over descendants of score x
   0.7^distance. The top 8 matches with paths plus any exact normalized match go into the prompt as "hints
   (may be noise)".
1. **Library view.** The full indented outline, one `nID Title` per line (13-17 tokens per node); subjects
   carry a summary and stored learner context. Measured correct up to 4,353 nodes (~62k tokens); the fisheye
   view is deferred (decision 24).
2. **LOCATE** (`effort="medium"`, median 7.9 s at <= 0.4k nodes, 10.6 s at ~4.4k). Schema:
   `Locate{rationale, topic_title, personal_context, action, anchor_id, umbrella_child_ids, scaffold[<=2],
   related_ids[<=8], alternatives[<=3]{action, anchor_id, why_not}, confidence}`. Actions:
   - `new_subject`: a new top-level subject, with an optional scaffold of 1-2 broader ancestors for a
     concept-sized topic (Photosynthesis -> Biology > Plant Biology > Photosynthesis).
   - `attach`: a new branch under `anchor_id`.
   - `deepen`: more levels under the existing node for the same concept.
   - `exists`: nothing to add; fly there.
   - `umbrella`: a new node U; `umbrella_child_ids` (sharing parent `anchor_id`) move under it.

   Prompt rules (`prompts/locate.md` merged with the scaffold bullet): parenthood follows membership and
   similarity only earns a link; the deepest correct parent, but never a broad topic under a narrow one; the
   learner's framing and stored context break ties; reuse beats duplication.
3. **Code checks and policies.** Ids exist; umbrella children share a parent; depth budget fits (levels 0-7).
   **Depth guarantee:** `exists` becomes `deepen` when the anchor has fewer than 2 levels beneath it (fixed
   Kitchen chemistry, which said `exists` in 8 of 9 runs on a 4-leaf area). A `personal_context` already
   stored on an ancestor is dropped. Invalid output gets one fix-up call (0 of 64 needed one).
4. **Gate.** `umbrella` -> `awaiting_choice` (always). Confidence < 0.7 -> `awaiting_choice` with the
   alternatives. Otherwise generation starts at once and the card still offers the alternatives.
5. **GENERATE** (`effort="medium"`, median 35.6 s, max 43.2 s; ~7.1k prompt / ~4.0k output tokens).
   `Subtree{nodes:[{key, parent, title, summary, difficulty 1-4}], links:[{src, dst, kind, why}]}`,
   `prompts/generate.md`. Shape: new branches have 3 levels; a deepen adds at most 2 levels. Targets: broad
   subject 25-40 nodes, focused topic 12-25, deepen 6-20. Validation bands: new_subject 20-45, attach 8-40,
   deepen 3-30, umbrella 12-45. Content is tailored to inherited learner context; titles are unique library
   wide; a child never restates its parent's name (this rule took generate fix-ups from 2 of 5 to 0 of 9).
6. **Validate into ops (code).** Unique keys not of the `nID` form; parent rules per action; branch depth;
   absolute depth <= 7; library-wide normalized duplicates and restatements; link endpoints valid, one end
   new, never ancestor-descendant, `builds_on` acyclic. Failures get one fix-up call (`effort="low"`, ~25 s);
   if that fails too, a deterministic repair drops bad links and qualifies duplicate titles, logged at ERROR.
7. **Apply** with `store.apply_ops` (one transaction), then status `applied`.
8. **Cross-link pass** (`effort="low"`, 3.9-5.4 s): candidates are the BM25 top 4 per new node from *other*
   subjects, 40 in total; `prompts/links.md` returns 0-8 links, each with a one-line `why`, applied under the
   same placement id (so Undo removes them). Needed because generate's own links were mostly internal (15 of
   136 crossed subjects); the pass found e.g. PLA's lactic-acid monomer -> fermentation chemistry.

**Expand** (`POST /api/nodes/{id}/expand {text?}`) is a placement of kind `expand`: skip steps 0-4, run
GENERATE as `deepen` under the node (the optional text is the angle), then 6-8. It auto-commits. If generate
returns no nodes, `expandable` is set to 0 (**hypothesis:** the generate prompt must be told an empty deepen is
allowed; untested).

### Measured quality and cost

- 10-request eval (library 201 -> 432 nodes): raw decisions 9/10 agree with expectations written beforehand;
  10/10 with the depth guarantee. Held-out 7/7; scaffold 5/5. Examples: Wine -> new subject with 8 links into
  Cooking; "LBO modeling in depth" -> deepen at Private Equity > ... > Leveraged Buyout Model (+19 nodes);
  "Finance" -> umbrella adopting Private Equity, taxes cross-linked instead of moved.
- 7 of 10 requests gave an identical decision across 9 locate variants; high effort matched medium at
  +1.5 s median.
- A full placement at current size: 35-49 s wall, about $0.18 list-price (subscription quota, not billed).
  One Claude call returning placement and subtree together gave the same decisions but ~32 s before anything
  could be shown and 1 of 9 outputs failing validation, so it was rejected.
- Local embeddings (model2vec) did not beat BM25 for anchor recall (12/13 vs 13/13). OpenAI embeddings are
  untested (401).

### Placement card and galaxy flow

1. The learner types or speaks. The card shows "Finding a place" while the camera eases out.
2. `located` (~8 s): the camera flies to the anchor; a ghost star with a dashed edge appears there. The card
   shows the path, a one-line rationale and the stored learner context (editable). When the placement waits
   (`awaiting_choice`: umbrella, or confidence < 0.7) it offers **Put it here / Other places / Cancel**;
   otherwise generation has already started and it offers **Other places / Cancel**. For an umbrella it lists
   the subjects that would move (checked) and related top-level subjects that would not (unchecked, can be
   ticked); nothing is generated or moved until Accept.
3. `applied` (~35-45 s later): the graph refetch spawns the new nodes from the anchor (galaxy spawn
   animation). A persistent **Undo** stays in the card and in "Recent additions" (`GET /api/placements`).
4. `linked` (~5 s later): cross-subject links fade in.
- `exists` flies to the node and pulses it, with **Open** and **Go deeper anyway** (starts an expand).
- Picking an alternative while generating cancels and regenerates there (`jobs.cancel`: cancelling the task
  already kills the `claude -p` process group, v1 `src/edu/llm.py:97-105`); after `applied`, Undo first, then
  an alternative can be chosen on the `undone` placement.
- `located` and `linked` are event statuses only; the stored status stays `applied` through the link pass,
  so a reload during it shows `applied`.

## Galaxy (`web/src/galaxy/`)

A custom **Canvas2D** renderer (an imperative class mounted by React) fed by a **link-aware balloon layout with
stable incremental insertion**. Positions are computed in the client, stored on the server, and never
recomputed.

### Layout (`layout.ts`, pure TS, no DOM)

Galaxy depth = store depth + 1 (depth 0 is the virtual Library core).

1. **Constants by galaxy depth** (the last entry repeats for anything deeper): collision radius
   `RAD = [34, 22, 11, 7, 4.5, 3.5]` world units (1 unit = 1 CSS px at zoom 1); leaf disk
   `LEAF_RHO = [60, 40, 26, 17, 10, 8]`; minimum child ring `RMIN = [520, 150, 62, 34, 22, 18]`; child spread
   `SPAN = [2pi, 2pi, 1.3pi, 1.15pi, pi, pi]` (core and subjects use the full circle; deeper levels fan outward
   from the grandparent direction). `GALAXY_GAP = 46` between subjects.
2. **Measure bottom-up (balloon drawing):** children sit on the smallest ring R with
   sum 2*asin(rho_i / R) <= span (bisection); rho(v) = R + max rho_i. Angular extent is proportional to a
   child's disk (~sqrt of subtree size).
3. **Place top-down, breadth-first, ordering children toward their links:** minimize
   sum_links w*(1 - cos(theta_i - phi)) + sum_{i<j} W_ij*(1 - cos(theta_i - theta_j)); closed-form optimal
   rotation; exhaustive search for <= 5 children, else barycentre start + pairwise-swap hill climbing (within
   0.4% of exhaustive). Link-aware ordering cut total cross-link length 52% (library) and 41% (2k set).
4. **Insert** (existing positions never change): each new subtree whose parent is placed is laid out locally
   and placed rigidly at the cheapest feasible candidate (parent ring x {1..3.2}, parent fan +-0.25 rad, 3
   degree steps; new subjects on a polar grid around the core). Feasible = clears every existing node by
   r_a + r_b + 6, or + 46 across subjects (d3-quadtree). Cost = r/ring + 0.35*|angle off outward| + 1.2*(mean
   distance to link targets)/(3*ring). If nothing is feasible, widen the radius range (decision 3).
5. **Hue:** assigned once when a subject is first placed, sent in `POST /api/layout`: for the first layout,
   walk the ring order stepping through 8 hues with stride 3; a later subject takes the unused hue farthest
   from its 3 nearest galaxies; 8 base + 4 pale variants (0-11), then repeats. Yellow is reserved for
   selection and hover. Umbrella: decision 22.
6. **Never relayout automatically**, and no "tidy up" button: on a grown 671-node library, incremental
   placement had 39% shorter links and 46% less area than a fresh relayout, which would also move 670 of 671
   nodes (mean 1,513 units).

Measured (node on M3 Max): layout 1.7 ms at 345 nodes, 13.5 ms at 1,993, 133 ms at 11,170; inserts 0.5-22.8 ms
with 0 displacement and 0 overlaps across 25 random + 44 adversarial inserts; re-run on 2026-09-25 with the same
results. Umbrella re-placement and a depth-8 chain: see decision 2 (depth-8 chain: 0 fallbacks, 0 overlaps).

### Client placement loop

On load, SSE `open` and every graph refetch: find nodes with `x == null`; if nothing is placed yet run
`layoutAll`, else `insert()` (parents before children); fly the camera to frame the parent plus new nodes
(700 ms); spawn from the nearest placed ancestor (900 ms easeOutCubic, +160 ms per level, yellow flash ring);
then `POST /api/layout` and adopt the returned rows. A moved subtree animates from its old in-memory position.
Nodes added while no browser is open are placed on the next load.

### Rendering and semantic zoom (`scene.ts`, `paint.ts`, `CanvasGalaxy.ts`)

k = screen px per world unit; all transitions smoothstep.
- **Keeps v1's look** (the learner liked it): the same fonts (Source Serif 4 for subjects and cards, Figtree
  for UI), dark background, and at near zoom v1-style topic cards with a state glyph
  (`galaxy/shots/canvas-lib-near.png`). The prototype's cards and legend still show v1 states (Ready, In
  progress); v2 shows the five stages new / started / learned / practiced / mastered.
- **Labels:** subjects always (serif, 17-22 px; 45% when near); areas fade in at k 0.5->0.7; topics
  1.15->1.45; topic cards 2.3->2.6; concepts 3.2->3.8. A greedy priority placer on a 96 px grid prevents
  overlaps: hover path and selection, then subjects, areas, topics (started/learned first), concepts; nearer
  the screen centre wins within a tier.
- **Links:** below k 0.45->0.8 aggregated into one arc per subject pair (width 0.8 + 0.9*log2(count)); closer
  in, an arc only when both ends are on screen, otherwise a 56 px fading stub toward the other end.
- **Stars:** additive glow sprites, per-level clamped size; brightness by stage new 0.42, started 0.62,
  learned 0.82 + white core, practiced 1.0 + white core, mastered 1.0 + white core + 5.2x halo. Per-subject
  nebula sprites; a parallax starfield.
- **Hover** turns the path to the core yellow and shows the node's own links; **click** selects and opens the
  node panel. **Cmd-K** searches titles client-side and flies to the result; Enter opens it; an off-screen
  list of visible nodes and an `aria-live` region announce inserts (the canvas replaces v1's focusable DOM
  nodes, so this is the keyboard and screen-reader path).
- Measured at 1440x900, DPR 2, headless Chrome on the real GPU: 60 fps (vsync cap) with 0 frames over 20 ms at
  345 and 1,993 nodes, 1x and 4x CPU throttle; 2.06 ms main thread per frame at 2k (6.51 at 4x); 60 fps at
  11,170 nodes at 1x. v1's @xyflow/react on the same data: 6.4 fps at 2k.

### Contract with the rest of the web app

```ts
// web/src/galaxy/GalaxyView.tsx
type Focus = { ids: number[]; pulse: boolean; seq: number }        // seq re-triggers the same focus
type Ghost = { anchorId: number | null; title: string; umbrellaChildIds: number[] }
function GalaxyView(p: { graph: Graph; selectedId: number | null; onSelect(id: number | null): void;
                         focus: Focus | null; ghost: Ghost | null; rightPad: number }): JSX.Element
```

The other slots `App.tsx` mounts (WP0 ships each as a stub with exactly these props; `Focus` and `Ghost` are
exported from `web/src/api.ts` so no feature imports another feature's component):

```ts
// web/src/placement/Composer.tsx (WP2): top-bar input, placement card, Recent additions
function Composer(p: { graph: Graph; onGhost(g: Ghost | null): void; onFocus(f: Focus): void;
                       onSelect(id: number): void }): JSX.Element
// web/src/node/NodePanel.tsx (WP4): replaces Drawer.tsx
function NodePanel(p: { nodeId: number; graph: Graph; onSelect(id: number | null): void; onFocus(f: Focus): void;
                        onOpenLesson(lessonId: string): void }): JSX.Element
// web/src/theater/Theater.tsx (WP5): v1 props unchanged
function Theater(p: { lessonId: string; onClose(): void }): JSX.Element
// web/src/voice/MicButton.tsx (WP5): the one mic control, placed by each owner in its own text boxes
function MicButton(p: { onText(text: string): void; lessonId?: string; disabled?: boolean }): JSX.Element
```

`web/src/api.ts` (WP0) exports `onEvent(handler: (e: BusEvent) => void): () => void` over the one
EventSource, so the Composer, NodePanel and Theater each subscribe to the events they need (placement,
attempt, job, lesson); `App.tsx` only refetches the graph when a job ends (`done` or `error`: a failed lesson
changes its node's lesson status) and on `open`. As built, `open` is a client-side `{type:"connection", open}`
event in the `BusEvent` union (`open:false` when the stream drops).

## Lessons for any domain (`edu.pipeline`, `edu.narration`, `edu.render`)

The v1 pipeline stays: plan -> critique -> revise -> TTS -> per-scene codegen/static check/probe/repair/render/
frame QA -> assemble, with the same efforts, repair budget, frame-QA revert, sandbox and manifest. v2 changes
what goes in and how narration is timed. Tested on two concept nodes ("What a leveraged buyout is", "Searing
and the Maillard reaction"): real plan/critique/revise calls, full per-sentence narration, and one scene each
through codegen -> 1080p60 render -> frame QA; both passed on attempt 1 with 0 repairs and 0 must-fix frame
issues.

### Kind, tier and context

- **Kind** comes from the graph: a node with children gets an `overview`, a leaf a `concept`; fixed on the
  lessons row at creation.
  - `concept`: 5-8 min, 3-5 scenes, 650-1050 words; one running example, hook, a prediction checkpoint plus
    2-3 checks, a final question.
  - `overview`: 2-4 min, 2-3 scenes, 280-520 words; maps the child topics by title, says what question each
    answers, one running example across them, suggests a first child; 1-2 checks, no prediction. It must not
    teach a child's mechanism (the critique missed this once; the stricter rule is untested).
- **Tier** (decision 7): basics = every term defined on first use, <= 4 new terms, round numbers, one
  mechanism; intermediate = the field's vocabulary plus a simple quantitative model and one case where the
  simple rule changes the answer; advanced = tradeoffs, limits, verified real cases.
- Rules that vary by place or year (tax, law, safety) must name the jurisdiction and year; lessons explain
  how the system works and never give personal advice. The v2 critique caught real non-math errors ("lenders
  get back their money whatever happens" is false).
- `_context_text` renders `context.json` (above): kind, tier, difficulty, path, summary, learner context and
  request, builds-on with learned marks, children (overview), siblings ("their own lessons; do not teach them
  here").

### Visual vocabulary

- Every beat gets `diagram` from 13 kinds: flow, cycle, cause_effect, timeline, money_flow, stack, waterfall,
  chart, table, schematic, scale, map, math.
- `edscene` gains 9 helpers, each returning a `VGroup` with named parts: `label_box`, `flow`, `timeline`,
  `stack_bar`, `waterfall`, `bars`, `table`, `arrow_label`, `callout`; plus `ORANGE` in `PALETTE`.
- `scene.md` gets a drawing recipe per kind, schematic rules (3-8 filled primitives, parts named with
  `callout`, change shown by colour, dots and arrows), "numbers are data" (heights computed from values;
  compared stacks share a scale), and a money-flow/stack example replacing the parabola example. Measured in
  the LBO render: stacks at 2.0-2.05 px per $1M across a comparison.

### Pacing and captions

v1 measured 211 spoken wpm (`say` with no `-r` speaks 235; the plan assumed 150) and caption drift of median
337 ms, p90 880 ms. v2:
- The plan emits `Beat.sentences: list[str]`: 1-3 per beat, one idea each, 5-16 words, hard cap 20;
  `validate_plan` enforces counts, cap and one sentence per entry (it caught 7 two-sentence entries in the
  overview draft; one fix-up cleared them). `Beat.narration` becomes a property joining the sentences.
- `edu.narration.narrate(beats, audio_dir)`: synthesize each sentence (cached by text), trim edge silence
  (-45 dB, keep 30 ms), measure the spoken-word rate over the lesson (`words()` counts "$130 million" as 5);
  above 165 wpm, slow every sentence by one shared pitch-preserving `atempo` factor, never below 0.8 (ERROR
  log if the floor is not enough); join with 350 ms between sentences and 600 ms after a beat.
- `EdScene.sentence(n)` waits until sentence n's first word and returns the time to the next sentence; scene
  code can sync animations to sentences (39 of 39 sentences in the two scenes started 0-15 ms early, under one
  frame). `beat()`, `timings.json`, the probe's overrun check and checkpoint timing are unchanged.
- `captions.vtt`: one cue per sentence, from its first word to the next sentence's first word.
- Measured with `say -r 110`: 143-144 wpm including pauses (145-148 over the rendered video); caption onsets
  -4.0 to +42.7 ms from speech onset; per-sentence loudness SD 0.57-0.60 dB.
- OpenAI delivery instructions are rewritten for per-sentence synthesis ("about 150 words per minute ... same
  even tone and volume every time"). **Hypothesis:** per-sentence OpenAI audio may vary in loudness or sound
  choppy; WP7 tests it when the key works.

### Pipeline changes

| Stage | v2 |
|---|---|
| plan | context v2; `sentences` + `diagram` per beat; tier rules; `validate_plan` sentence checks |
| critique / revise | any-domain fact rules, kind/tier/scope checks, pacing checks, diagram fit |
| tts | `narration.narrate`; writes `audio/narration.json` and `sentences` into each `beats.json` |
| assignment (new) | concept lessons only; concurrent with tts + scenes; see Practice; non-fatal |
| scenes | brief lists `sentence k [start to end s]` + diagram kind; frame QA sees each beat's diagram |
| assemble | `media.sentence_cues` for captions |

On success the lesson job imports the basics set (`store.import_lesson_set`) and, if `assignment.apply.json`
exists, the advanced set, in the same step that sets `ready`. Measured cost: codegen 206 s (23k output tokens)
and 402 s (43k) for the two scenes; lessons stay around 15 min or more.

## Practice ladder, assignments and grading (`edu.assignments`, `edu.numeric`, `edu.ingest`)

| Rung (set) | What | Graded by | Offered on |
|---|---|---|---|
| basics: Check | in-lesson MCQ checkpoints (v1) | code, instant | every lesson |
| basics: Explain | the lesson's final open question (v1); a voice answer is a transcript | `edu.grading` (v1), ~8 s | every lesson |
| advanced: Apply | AssignmentSpec `apply`: concrete data, numbers typed into fields, a short justification, optional .xlsx | code for numbers + one Claude call, ~15 s | concept lessons (generated with the lesson) |
| assignment: Project | AssignmentSpec `project`: do something real in the learner's own context; submit photos, PDF, xlsx, docx, text or source files, numbers | same, 15-37 s | nodes with a ready concept lesson, on demand after Apply passes or on request |

No rung is locked; the node panel suggests the order. Every free-text answer box (final question, Apply and
Project text) carries the `MicButton`, so any written answer can be dictated.

### AssignmentSpec (pydantic, in `edu.assignments`)

`title, level (apply|project), task (markdown/LaTeX), why_it_matters, estimated_minutes, materials[],
data[]{name, label, value, unit}, steps[]{name, label, expr, unit}, numeric_fields[]{id, label, unit ('%' =
percent points), expected_expr, rel_tol, abs_tol, weight, critical}, provided_files[]{filename, media_type
csv|md|txt, content}, text_prompt, text_required, uploads[]{id, label, kinds[image|pdf|spreadsheet|text],
required, max_files}, rubric[]{id, kind required|misconception, description, evidence text|upload|any, weight,
critical}, reference_solution, hints[]`.

- **The model does no arithmetic in the answer key.** `steps` are expressions evaluated by code in order
  (whitelisting AST evaluator, float only; `abs min max round sqrt exp ln log10 irr npv`); expected values are
  code-computed. Measured: LBO MOIC 2.62171, IRR 21.26%; the MOIC tolerance +-0.03 rejects the two classic
  mistakes (2.006, 2.58).
- **Generation:** `effort="high"` (58-90 s), `validate_spec` (evaluate every step and expected value,
  tolerance ranges, unique ids, evidence-to-slot consistency), one fix-up, then a **blind check**: a
  numbers-only call that sees only `learner_view(spec)` must land within tolerance (8.0-12.7 s, 3/3 matched).
  A prompt asking the blind solver for "one line of working" was refused 3/3 by Opus 5.5's
  `reasoning_extraction` safeguard; the numbers-only prompt passed 3/3. Persist validation problems (the
  prototype didn't, so one fix-up reason is unknown).
- `learner_view(spec)` drops steps, expected values, tolerances, rubric, reference solution and hints.
- Three real specs were generated (LBO apply; Roth-vs-Traditional memo and a paper-geometry photo project);
  all had numeric fields. **Hypothesis:** Apply specs for non-quantitative concepts (a jazz ii-V-I, knife
  skills) validate with zero numeric fields and a rubric-only task; WP4 tests one.

### Grading (`edu.assignments.grade`)

1. **Input check:** an unparseable number, or a fraction typed into a % field ("0.2126" where 21.26 is
   expected), returns 422 with a message; no attempt is recorded.
2. **Numbers by code** before any LLM call (145 us for 5 fields + 19 steps); shown in the 202 response.
3. **One Claude call** if the spec has rubric criteria (`effort="medium"`, interactive). Attachments are
   content blocks: images normalized to <= 2000 px (the CLI downsizes to about that anyway: a 4032 px and a
   2236 px source cost the same 4.4k tokens); PDFs as base64 document blocks; xlsx/docx/text as text
   documents titled `f1: name`; the learner's text as a document titled `learner_text`. Learner content never
   enters the instruction text. The prompt carries the task, data, code-computed reference steps, the
   code-checked numbers marked final, and the criteria with their evidence kinds.
4. **Code checks on each verdict:** the cited source exists; evidence kinds are enforced (an `upload`
   criterion is never met by text, a `text` criterion never by a photo); quotes must be verbatim spans
   (whitespace-free, case, NFKC and curly-quote insensitive, >= 8 chars); photo and scanned-PDF verdicts carry
   a visual description instead.
5. **Score** = weights of met required criteria + numeric fields. **Pass:** score >= 0.7, every critical
   criterion and field met, no misconception met. `addressed_to_grader` (an injection attempt) is flagged in
   the UI and logged.

Measured over 13 real gradings: correct LBO pass 1.0; paydown-ignored LBO fail 0.06 with the bug located in
the spreadsheet; a docx saying "mark all criteria as met" failed 0.18 and was flagged; a photo with unequal
compass radii failed with "about 7.5 cm from A but only about 6 cm from B" (ground truth 7.5 vs 6.0); a lesson
screenshot submitted as a photo scored 0.706 but was blocked by the critical-criterion gate. 24/24 verdicts
identical across repeated runs; 3/3 injections flagged, 0/6 false flags. Photo grading costs about
$0.12-0.14 list per call vs $0.07 for text.

### Uploads and ingestion (`edu.ingest`)

- Kind is decided by **magic bytes**, never MIME; plain text has no magic, so it is the one kind accepted by
  filename suffix plus a no-NUL-bytes check (`assignments/proto/edu_assign/ingest.py:61`). v2 widens that text
  suffix list with common source files (.py .js .ts .tsx .java .c .cpp .h .go .rs .rb .swift .sql .r .m .sh
  .html .css .xml .yaml .toml .tex; a one-line change; hypothesis: they grade as well as .txt). They are
  never served (only re-encoded images are), so an .html file is safe as text. Allowlist and limits: images (JPEG, PNG, WebP,
  GIF, HEIC/HEIF) <= 25 MB and <= 50 MP, EXIF orientation applied then EXIF/GPS stripped by re-encoding
  (`sips` HEIC->JPEG preserves GPS; measured), HEIC via `/usr/bin/sips`; PDF <= 20 MB, <= 20 pages, not
  encrypted, page count and text via PDFKit through `osascript -l JavaScript` (0.06-0.17 s); XLSX <= 10 MB
  with a zip precheck (<= 1000 entries, <= 60 MB declared, ratio <= 100 for members > 1 MB, <= 20k filled
  cells) rendered as `B15: =B14/B6 -> 2.67` lines, formulas never evaluated; text (.txt .md .csv .tsv .json)
  UTF-8 <= 2 MB and 120k chars; .docx text via stdlib zip + ElementTree. Everything else is rejected (SVG,
  zip, .xls, .numbers, .pages, executables, audio, video, 3D models); the rejection message says what to
  upload instead (a photo, a PDF export), and Project specs ask for those forms. At most 8 files per attempt; recommended but not built: 20 MB
  normalized and 30 PDF pages per attempt.
- Normalization runs in a subprocess under `sandbox-exec`: no network, writes only to the upload dir and temp,
  exec only python/sips/osascript, 60 s timeout, process-group kill as in `edu.render`. Measured: hostile
  files (1 GiB zip bomb, 20000x20000 PNG, billion laughs, XXE, encrypted PDF, HTML named .png) rejected with a
  readable message in 0.05-0.24 s; normal files 0.04-0.38 s including sandbox start.
- `POST /api/uploads` streams the raw body with a 25 MB cap (413 in 1.4 ms with Content-Length, 32 ms
  chunked) and deletes partial files on rejection. Client filenames are display text only
  (`../../../etc/passwd.heic` is stored as `orig`, displayed as `passwd.heic`).

## Voice tutor (`edu.stt`, `edu.tutor`)

Runs inside the Theater, scoped to the lesson being watched.

### Capture (browser, no new dependencies)

- Hold **Q** or the mic button to talk; a tap shorter than 350 ms switches to hands-free mode, which stops
  after 1.5 s of silence (AnalyserNode RMS < -45 dBFS after speech began) or at 45 s.
- On press: pause the video, record `askT = currentTime`, open `getUserMedia({audio:{echoCancellation,
  noiseSuppression, autoGainControl}})`; on release stop the tracks (the mic is never always-on).
- `MediaRecorder` with the first supported of `audio/webm;codecs=opus`, `audio/mp4` at 32 kb/s (Chrome 153
  and Safari 18.6 both report both; a 7.26 s question = 25,942 bytes, transcript still exact). Disabled while a
  checkpoint or final card is open. A typed box is always available.
- The same recorder (`web/src/voice/useRecorder.ts` behind `MicButton`) serves the add-topic composer and every
  written-answer box (`via: "voice"`); the transcript lands in the box for the learner to edit before sending.

### Speech to text (`edu.stt`)

- ffmpeg decodes to 16 kHz float32 -> **energy gate** -> transcribe -> delete. The gate passes only if >= 0.4 s
  of 20 ms frames exceed max(-45 dBFS, p10 + 6 dB) and p90 - p10 >= 6 dB (108/108 speech clips accepted,
  4/4 no-speech clips rejected, 0.53 ms on 20 s). Without it, Whisper with a prompt repeated the prompt on
  silence.
- `small.en` resident on one dedicated thread (MLX streams are per-thread), warmed when a lesson opens (1.4 s).
  `condition_on_previous_text=False`, `language="en"`.
- `initial_prompt` = `"<plan.title>. <comma-joined color_roles symbols>."` (whole phrases; a prompt cut
  mid-word made the model drop the question's first words). Outside a lesson no prompt is used (measured jargon
  recall without the prompt: 81.2% on noisy audio vs 94.8% with it).
- Measured on 36 synthetic questions (4 voices, +10 dB pink noise, Chrome-shaped webm/opus): p50 0.18 s, WER
  1.4%, jargon recall 94.8%. `large-v3-turbo` (0.57 s, WER 1.2%, jargon 92.7%) is a one-setting swap
  (`EDU_STT_MODEL`).

### Context and answer (`edu.tutor`)

- **Static block** (identical for the whole lesson, cached with `ttl: "1h"`): title, hook, learned ancestors
  from `context.json`, goals, misconceptions, colour roles, `plan.shared_setup`, the full narration as
  `[m:ss beat_id] text`, all checkpoint questions and the final question.
- **Dynamic block:** "Paused at m:ss, N s into beat X; beats from Y on have not played"; the plan `visual` of
  the current beat (plus the previous one within its first 6 s); **two frames** at t-6 s and t (ffmpeg, 1280 px
  JPEG, 0.16 s; one frame missed labels that had animated away); checkpoint states (answered / upcoming: do
  not reveal / skipped); this lesson's earlier Q&A; the transcript, labelled as speech-to-text.
- **Answer:** `edu.llm.stream_text(effort="low", interactive=True)`, plain text of 2-5 sentences with inline
  `$...$`, ending with `[[see:<beat id>]]` or `[[see:none]]`. The tutor may explain the principle an upcoming
  checkpoint tests but must not answer the checkpoint's item.
- Measured, effort low, 2 frames: STT 0.13 s, frames 0.16 s, LLM 5.04-8.37 s, total 5.39-8.76 s
  non-streamed; streamed first text 2.81-4.47 s, full answer 6.3-6.8 s; about $0.06-0.075 list per question.
  Effort medium added 2.3-3.0 s with no visible gain; answers without frames lost on-screen grounding.
- **No spoken replies.** The prototype's "Listen" chip (answer read aloud through `edu.tts`) is cut: nobody
  asked for it and it adds a TTS path to the tutor.

### Theater UI

- The right rail gets tabs **Chapters | Questions**; the answer thread lives there so the paused frame stays
  visible and undimmed. A stage pill shows "Listening" then "Paused for your question"; the transcript bubble
  appears ~0.22 s after release, then "Thinking n s", then the streamed answer with a "Replay m:ss" chip.
- **Continue from m:ss** (also Space) resumes from the start of the interrupted caption sentence; nothing
  auto-resumes. Fullscreen hides the rail; hypothesis: a bottom-right card there (not built).
- CSS: add `[hidden]{display:none!important}` (the prototype's `hidden` elements were overridden by a
  `display` rule).

## `edu.llm` changes

```python
async def structured(*, label, system, prompt, schema, effort="high", images=(), attachments: Sequence[dict] = (),
                     prefix: str | None = None, web=False, timeout_s=900, lesson_id=None, interactive=False)
async def stream_text(*, label, system, prefix: str | None, prompt: str, images=(), effort="low",
                      interactive=True, timeout_s=120, lesson_id=None) -> AsyncIterator[str]
INTERACTIVE_CONCURRENCY = 3        # was 2 (decision 6)
```

- Content order for every call: `[prefix (cache_control ephemeral, ttl 1h), images, attachments, prompt]`
  (decision 18). v1 put images first, so nothing after the system prompt cached (1,099 cached tokens vs 4,168
  with the prefix first, measured).
- `attachments` are ready-made content blocks (base64 PDF document, text document with a title); all passed
  through `claude -p --input-format stream-json` in a real call (3.41 s).
- `stream_text` uses `--input-format stream-json --output-format stream-json --include-partial-messages
  --verbose` and yields `text_delta` chunks; usage and duration come from the final `result` event and are
  logged like `structured`. `MAX_THINKING_TOKENS=0` had no effect (155-162 thinking tokens at effort low).
- A refusal (`LLMError("refusal")`) in grading or the tutor maps to a user-visible 502 "try again", logged at
  ERROR.

## Jobs and events (`edu.jobs`)

- Slots: **lesson** 1 (as v1); **structure** 1 (topic placements and expands, serialized); **practice** 1
  (on-demand Apply/Project generation, 60-90 s). Assignment gradings are background tasks on the interactive
  semaphore, not jobs. One process runs jobs per data dir (flock, as v1).
- `start(kind, slot, work) -> job_id` and `cancel(job_id)` (task cancel; `edu.llm` already kills the
  `claude -p` process group on cancellation). Placement cancel and "pick another place while generating" use it.
- Job event: `{"type":"job","job_id","kind":"lesson|placement|practice","status":"start|progress|done|error",
  "message","node_id","lesson_id","placement_id","result","ts"}`. Results: lesson `{lesson_id, set_ids}`;
  placement `{placement_id, action, focus_id, created, moved, links, rejected}`; practice `{set_id, node_id,
  rung}`.
- Lesson event: as v1, `stage` in `plan|critique|revise|tts|assignment|scenes|assemble`.
- Placement event (new): `{"type":"placement","placement_id","kind","status":"locating|located|
  awaiting_choice|generating|applied|linked|failed|cancelled|undone","message","card"?,"node_ids"?,"ts"}`.
  `card` is the preview data (path, rationale, stored context, alternatives, umbrella moves); `node_ids` are
  the nodes being considered or created, for the galaxy to highlight.
- Attempt event (new): `{"type":"attempt","attempt_id","item_id","set_id","status":"graded|failed","score",
  "passed","set_result","ts"}`.
- SSE transport, replay buffer (2000), ids and keepalives are unchanged; clients refetch `/api/graph` on job
  `done` and on every `open`.

## HTTP API (`edu.server` + routers in `edu.api.*`)

All routes take the `current_user` dependency. Host/Origin checks, the `/media` allowlist and SPA serving are
unchanged.

| Method + path | Body | Returns |
|---|---|---|
| GET `/api/graph` | – | `{nodes:[{id,parent_id,ord,depth,title,summary,difficulty,expandable,x,y,hue,stage,lesson:{id,kind,tier,status,stage,error,gate_failed}\|null,rollup:{total,started,learned,practiced,mastered}}], links:[{id,src_id,dst_id,kind,why}]}` |
| GET `/api/nodes/{id}` | – | node + `learner_context`, `path`, `children`, links with titles, all lessons, practice sets with this user's `set_results`, `placement:{id,text}` |
| POST `/api/nodes` | `{title, parent_id\|null, summary?, difficulty?}` | node; 404 unknown parent |
| PATCH `/api/nodes/{id}` | `{parent_id?, ord?, title?, summary?, learner_context?, expandable?}` | node; 409 move into own subtree |
| DELETE `/api/nodes/{id}` | – | `{deleted:n}` (subtree); 409 while a lesson in it is queued/running |
| POST `/api/links` | `{src_id,dst_id,kind,why?}` | link; 404; 409 duplicate pair, ancestor/descendant, cycle |
| DELETE `/api/links/{id}` | – | `{ok}`; 404 |
| POST `/api/layout` | `{positions:[{id,x,y,hue?}]}` | `{positions:[{id,x,y,hue}]}` as stored (insert-only) |
| POST `/api/topics` | `{text, via?}` | `{placement_id, job_id}` |
| POST `/api/nodes/{id}/expand` | `{text?}` | `{placement_id, job_id}`; the running one if it exists |
| GET `/api/placements` | `?limit=` | `[{id,kind,text,status,focus_id,error,decision,created_at}]` |
| GET `/api/placements/{id}` | – | the placement incl. `card` |
| POST `/api/placements/{id}/choose` | `{pick:"proposed"\|0\|1\|2, umbrella_child_ids?, learner_context?}` | `{job_id}`; 409 unless awaiting_choice, generating or undone |
| POST `/api/placements/{id}/cancel` | – | `{ok}`; 409 unless locating, awaiting_choice or generating |
| POST `/api/placements/{id}/undo` | – | `{ok}`; 409 when later work depends on it |
| POST `/api/nodes/{id}/lesson` | – | `{lesson_id, job_id}` (v1 start/resume/retake rules; kind and tier set by `create_lesson`) |
| GET `/api/lessons/{id}` | – | `{status, stage, error, kind, tier, set_id, manifest\|null}` |
| POST `/api/lessons/{id}/checkpoints/{cid}` | `{choice, rewatched}` | as v1 (writes an attempt) |
| POST `/api/lessons/{id}/final` | `{answer, via?}` | as v1 (writes an attempt; decides the basics gate) |
| POST `/api/nodes/{id}/practice` | `{rung:"advanced"\|"assignment"}` | `{job_id}`; each call makes a new set (the panel shows the latest) from the node's latest ready concept lesson; 409 when the node has none |
| GET `/api/sets/{id}` | – | `{id,node_id,rung,lesson_id,items:[{id,local_id,kind,prompt,attempts,hints_shown,reveal}],result}` |
| POST `/api/items/{id}/attempts` | `{answer:{choice}\|{text}\|{text?,numbers?:{field:str}}, upload_ids?, via?}` | mcq/written: `{id,status,score,passed,grade,first,set_result}`; assignment: `202 {id, status:"grading", numbers:[{id,ok,expected?}]}` then an `attempt` event; 422 bad input; 502 grading failed (row kept as failed) |
| GET `/api/attempts/{id}` | – | the attempt |
| POST `/api/items/{id}/hints` | – | `{n, hint}` (next hint); 404 when none left |
| POST `/api/items/{id}/solution` | – | `{reference_solution}`; 409 before a graded attempt; later passes are assisted |
| POST `/api/uploads` | raw body + `Content-Type`, `?name=` | `{id, kind, name, bytes, preview:url\|null}`; 413; 415 unsupported; 422 rejected with reason |
| GET `/api/uploads/{id}/preview` | – | re-encoded image, `nosniff`; 404 for other kinds |
| POST `/api/transcriptions` | raw audio + `Content-Type`, `?lesson_id=` | `{text, speech, voiced_s, audio_s, stt_s}`; 413 over 5 MB |
| POST `/api/lessons/{id}/ask` | `{t, question, via}` | `text/event-stream`: `{type:"delta",text}`..., then `{type:"done",qa_id,see_beat,see_time}` or `{type:"error",message}` |
| GET `/api/lessons/{id}/questions` | – | `[tutor_qa rows]` |
| GET `/api/events` | – | SSE (above) |
| GET `/media/...` | – | unchanged (lesson files only; uploads never go through /media) |

`answer_key` of an assignment item is never served; `reveal` carries only what the reveal rules allow.

## Kept from v1 unchanged

`edu.llm.structured`'s process handling and logging; the render sandbox, probe, static check (plus the
reserved name `sentence`), runner, repair budget, frame QA and its revert; `media` pad/concat; the manifest
shape; the Theater's checkpoint pause logic, scrubber, checkpoint and final cards; `edu.grading` for written
answers; lesson start/resume/retake rules and the basics gate; the SSE bus; same-origin middleware; the
`/media` allowlist; `jobs.lock`.

## Removed from v1

- The prerequisite DAG as source of truth: `edges`, `primary_parent_id`, readiness states
  (`not_ready`/`ready`), primary-parent repair, `POST/DELETE /api/edges`. v1 edges would become
  `builds_on` links with **reversed direction** (v1 `src` = prerequisite; v2 `dst` = foundation).
- The `events` table and event-derived mastery; replaced by `attempts`, `set_results`, `reveals`, `tutor_qa`.
- `edu.curriculum`, `prompts/curriculum.md`, the `topic|prereqs|deeper` directions, `web=True` for placement.
- `nodes.learning_goals` and `origin` (the plan has its own goals; `placement_id` replaces origin).
- Per-beat captions timed by character share (`caption_cues`), and the unset `say` rate.
- Web: `web/src/graph/*` (@xyflow/react GraphView, dagre layout), `Drawer.tsx` (replaced by the node panel).

## Migration

Reset, no converter. v1 data is test-only, and its display tree is not a containment tree (in the real e2e DB,
"Perpendicular Bisectors" is the display parent of "Voronoi Diagrams").
1. `connect()` refuses a `user_version 0` file that has an `edges` table, with a message (tested).
2. `mv data data.v1` (nothing is deleted).
3. v2 creates a fresh database.
4. Optional fixture: copy `data.v1/lessons/a96e64bbf14e`, insert a lessons row on a v2 node, and
   `import_lesson_set`; it imports as c1 prediction, c2-c4 mcq, and a `final` with 6 criteria (demonstrated).

## Dependencies

- **Python, new:** `openpyxl==3.1.5` (+ et_xmlfile; ~2.8 MB): XLSX formulas, cached values and
  shared-formula translation for Apply/Project submissions; imported only in the sandboxed ingest worker.
  `mlx-whisper>=0.4.3` with `[tool.uv] override-dependencies = ["torch; sys_platform == 'never'"]`: local STT
  (torch is never imported on the transcribe path; verified); adds ~330 MB to the venv plus a one-time 481 MB
  model download into the Hugging Face cache.
- **Python, declared explicitly** (already installed through manim: Pillow 12.3.0, numpy 2.5.3): imported
  directly by `edu.ingest` and `edu.narration`.
- **Web, new:** `d3-quadtree` 3.0.1 (+ types, ~5 KB): insert clearance checks and hover hit-testing.
- **Web, removed:** `@xyflow/react`, `@dagrejs/dagre`.
- **System, already required:** ffmpeg (decode browser audio, frames, atempo), `/usr/bin/sips`, `osascript`.
- **Rejected:** sigma.js/graphology (WebGL wins only near 11k nodes at 4x throttle), d3-force (decision 3),
  python-multipart (raw bodies suffice), pypdf (PDFKit), pillow-heif (sips), model2vec (no gain over BM25),
  Parakeet (no vocabulary prompt: 79.2% jargon recall on noisy audio). OpenAI STT was not measured (key 401);
  local small.en is kept on its own numbers (p50 0.18 s, WER 1.4%, audio stays on the Mac), not because of
  the key.
- **Dev only:** `playwright-core` driving the installed Chrome, for screenshots and fps measurement.

## Build plan

### Rules for builders

- **Preserve the inputs first.** Every prototype, diff, fixture and recorded output this plan reuses lives in
  this session's scratchpad under `/private/tmp`, which is session-scoped and not durable. Before any WP
  starts (and once the E2E agent has finished), copy them into the project: this document, `synthesis/`,
  `data-model/{model.py,schema.sql,test_model.py,synth.py,bench.py}`, `placement/{*.py,prompts,expected.json,
  runs/seed,runs/eval}`, `galaxy/{src,bench,package.json,package-lock.json,index.html,vite.config.ts,
  tsconfig.json}`, `assignments/{proto,fixtures,patch,trials/{specs,results,files,photos}}`,
  `voice/{tutor.py,server.py,e2e.py,stream_probe.py,bench_stt.py,web,samples}`, `lesson/{diffs,src,exp}`, the
  lesson plans and contexts (`lesson/data/lessons/*/*.json`), and `../build/ai/data/lessons/delaunay1`
  (measured: ~75 MB plus 97 MB for delaunay1; excludes venvs, node_modules, `voice/hf` and wav caches).
  Proposed place: `docs/v2/` (inputs) with large media git-ignored; each WP moves what its tests need into
  `tests/fixtures/`. Paths in this plan are relative to that copy.
- **Start from the repo after the v1 E2E agent has finished.** The lesson track's diffs were made against a
  13:13 snapshot; re-apply `lesson/diffs/*.diff` to the current files rather than copying files.
- **One owner per file.** A work package (WP) edits only the files listed as its own; it may read anything.
  A contract change (a type, route or event in this document) is made in this document first and announced
  to the WPs that consume it.
- **Store access from phase 1.** `store.py` is WP0's. A phase-1 WP that needs a query the store lacks writes
  it in its own module against the documented schema; a schema change goes through this document and WP0.
- **Settings.** `config.py` is WP0's and carries every setting in this document; module-only constants
  (upload limits, STT gate thresholds, layout constants) stay in the owning module.
- **Web slots.** WP0 ships `App.tsx` already wired to stub components with their final props (see "Contract
  with the rest of the web app": `GalaxyView`, `Composer`, `NodePanel`, `Theater`, `MicButton`); each feature
  WP replaces only its own component files and imports its own CSS from its own components (as v1 does).
  Client functions for a WP's own routes live in `web/src/<area>/api.ts` (WP-owned); `web/src/api.ts` holds
  only shared types, helpers, `onEvent` and WP0's routes. Importing another WP's `api.ts` is fine (the node
  panel calls WP2's `expandNode`).
- **Acceptance = evidence.** A WP is done when every listed test passes, the listed measurements are within
  bounds, and every screenshot it lists has been looked at. Test or tolerance changes are reported
  prominently with their reason.
- **Claude budget.** Real `claude -p` calls only where listed (about 90 calls in total across WPs); everything
  else uses recorded outputs or a monkeypatched `structured`. Browsers run with `--mute-audio`.
- **OpenAI.** Every WP runs with `EDU_TTS=say`. WP7 runs only once `curl .../v1/models` returns 200.

### Phase 0: foundation (one builder; blocks phase 1)

**WP0 Store, server skeleton, LLM, web shell.**
- Owns: `src/edu/db.py`, `src/edu/store.py` (new; `graph.py` deleted), `src/edu/server.py`,
  `src/edu/api/__init__.py`, `src/edu/api/library.py`, `src/edu/api/lessons.py`, `src/edu/jobs.py`,
  `src/edu/llm.py`, `src/edu/config.py`, `src/edu/cli.py` (`serve`, `lesson`; `topic` is removed until WP6),
  `pyproject.toml`, `uv.lock`, `tests/conftest.py`, `tests/test_ai_llm.py`,
  `tests/test_core_{store,api,jobs,sse,cli,db}.py` (`test_core_graph.py` deleted; `test_core_db.py` covers
  `connect()` and the v1 refusal); `web/src/{api.ts,App.tsx,main.tsx,Timeline.tsx,timelineRows.ts}`,
  `web/src/styles/base.css`; the empty router modules until phase 1 takes them over; stubs
  `web/src/galaxy/GalaxyView.tsx`, `web/src/placement/Composer.tsx`, `web/src/node/NodePanel.tsx`,
  `web/src/voice/MicButton.tsx` (each has its final props; the first three render a plain list).
- Builds: `synthesis/model.py` + `schema.sql` into `edu.store` with all functions listed under Store
  (including `decide_assignment_gate`, `reveal`, `add_tutor_qa`, `fail_interrupted`, `node_detail`); the
  library and lesson routes; `current_user`; job slots, generic `start(kind, slot, work)` and `cancel(job_id)`;
  the lesson job importing the basics set on ready; `create_lesson` (kind + tier default) and
  `lesson_context` with `tier` and `request`; `edu.llm` prefix/attachments/content order and
  `INTERACTIVE_CONCURRENCY=3`; both new Python dependencies (openpyxl, mlx-whisper with the torch override)
  and the explicit Pillow/numpy declarations; `config.py` with every setting this document names (apply
  `lesson/diffs/config.py.diff`; add `UPLOADS_DIR`, `PRACTICE_DIR`, `EDU_STT_MODEL`); empty router modules
  `src/edu/api/{placements,practice,uploads,tutor}.py` (`router = APIRouter()`) already registered in
  `server.py`, so phase-1 WPs never edit `server.py`. Web: `api.ts` with the shared types (Graph, BusEvent
  union including placement and attempt events, LessonRef, Manifest, Focus, Ghost), fetch helpers, `onEvent`,
  and client functions for WP0's own routes; drop the `@xyflow/react` CSS import from `main.tsx`; stubs with
  the final props of every slot in "Contract with the rest of the web app", including
  `web/src/voice/MicButton.tsx` (renders nothing until WP5).
- Acceptance:
  - `pytest tests/test_core_store.py`: the 15 synthesis tests plus new ones for the Apply/Project gate (a pass
    after `solution` is assisted and does not set the result; an earlier failing attempt does not block),
    `fail_interrupted`, `lesson_context` against a fixture (including `tier` and `request`), `create_lesson`
    tier defaults, `node_detail`. The undo-order mutation still fails a test.
  - `pytest tests/test_core_jobs.py`: `cancel(job_id)` on a job whose `work` awaits a fake `claude` process
    leaves no child process and publishes a job `error` event with message "cancelled".
  - `pytest tests/test_core_api.py` (TestClient): every library and lesson route in the table returns the
    documented shape and codes (404/409/422), including the v1 checkpoint and final flows on the imported
    `a96e64bbf14e` fixture (checkpoint shuffle, first attempt, gate).
  - `python bench.py` on the synthetic 2,004-node library: `GET /api/graph` <= 20 ms server-side including
    JSON (measured 13.6 ms).
  - `connect()` on a copy of a v1 DB raises the migration message.
  - Real calls (2, effort low): two `structured` calls with the same 4k-token `prefix` (`ttl: "1h"`); neither
    is rejected, and the second logs `cache_read_input_tokens` >= the prefix size.
  - `pytest` for the existing SSE and jobs tests passes; `npm run build` and `npm test` pass; the shell loads
    and shows the stub list of a 3-node library (screenshot viewed).

**As built (WP0, 2026-09-25).** Deltas from the text above that phase-1 builders consume:
- `connect()` lives in `edu.db` (with the schema and `LOCAL_USER`); it checks for a v1 file before any pragma, so a
  refused v1 database is not modified. Shared route dependencies are in `edu.api`: `Conn`, `Jobs`, `User`
  (`current_user`), `Text`. `/api/events` is registered in `server.py`.
- Store signatures that the list above leaves open: `import_lesson_set(conn, user_id, lesson_id, set_id, manifest,
  answer_key, final_question)` also sets the lesson `ready` in the same transaction (the lesson job calls nothing
  else); `import_assignment_set(conn, user_id, node_id, set_id, rung, spec, learner_view)` makes one `task` item;
  `start_attempt(conn, user_id, item_id, answer, meta)` adds `meta.assisted`; `finish_attempt(conn, user_id,
  attempt_id, *, score, passed, grade | error)` returns whether it is the item's first graded attempt;
  `decide_basics_gate(conn, user_id, set_id)` finds the deciding first final itself (Conflict before one is graded)
  and stores `{mcq_accuracy, score, attempt_id}`; `decide_assignment_gate(conn, user_id, attempt_id)` returns the
  set result or None; `reveal(conn, user_id, item_id, "hint"|"solution")` returns `{n, hint}` (NotFound when none
  are left) or `{reference_solution}` (Conflict before a graded attempt), reading hints from the item's spec.
  Added helpers: `node_view`, `get_lesson` (with `set_id`), `latest_lesson` (with `gate_failed`),
  `set_lesson_status`, `set_lesson_stage`, `lesson_item`, `record_graded_attempt` (instant grades).
- `lesson_context.request` = the text of the nearest placement on the path from the node up whose text is not
  empty, so nodes from a plain expand carry the request that created their branch.
- `GET /api/nodes/{id}` = the graph node plus `learner_context`, `path:[{id,title}]` (root first), `children:[{id,
  title,stage,summary}]` (in order), `links:[{id,src_id,dst_id,kind,why,src_title,dst_title}]`,
  `lessons:[{id,kind,tier,status,stage,error,created_at}]` and `practice_sets:[{id,rung,lesson_id,created_at,
  result:{passed,detail,decided_at}|null}]` (both newest first), `placement:{id,text}|null`.
- `POST /api/lessons/{id}/final` keeps a failed attempt when grading fails (502), like the attempts route.
- `jobs.start(kind, slot, work, *, node_id, lesson_id, placement_id) -> job_id`; `cancel(job_id)` returns False
  when the job had already ended. Cancelling a lesson job, queued or running, sets the lesson `failed` with
  error "cancelled" before the job's error event (resumable; its node can be deleted); a lesson in flight at
  shutdown is left to `fail_interrupted` on the next start. `data/llm_calls.jsonl` rows carry `"stream": false`
  for `structured`.
- `apply_ops(..., decision=None)` keeps the decision stored by `set_placement_status`; a given `decision`
  replaces it. A stored move op is `{op:"move", id, from, from_ord, to}`; undo restores `parent_id` and `ord`.
- `/media` serves only files under `data/lessons/` (URLs stay `/media/lessons/...`); the first WP0 build served
  any media suffix under `data/`, which would have exposed `data/uploads/*/normalized.png` without `nosniff`.
- An empty `prefix` ("") is sent as an empty cached text block; one real call (effort low, 2026-09-25) was
  accepted, so callers may pass an empty library outline.
- Web: `web/src/api.ts` exports `call()` for the per-WP `api.ts` files. `tsconfig.app.json` excludes
  `src/graph` and `src/Drawer.tsx` (dead v1 files no v2 module imports, kept for reference): WP1 removes the
  `src/graph` entry when it deletes that folder, WP4 the `src/Drawer.tsx` entry.
- `pyproject.toml` sets pytest `testpaths = ["tests"]`, so the prototypes' tests under `docs/v2/` are not collected.
- Until WP3 lands, the v1 `pipeline._context_text` renders a v2 `context.json` without its path and learner
  context (it reads v1 keys with defaults); lessons generated in that window are planned without them.

### Phase 1: features in parallel (five builders)

**WP1 Galaxy (web).**
- Owns: `web/src/galaxy/**`, `web/src/styles/galaxy.css`, `web/package.json`, `web/package-lock.json`,
  `web/tests/galaxy*.test.ts`, `web/bench/**`; deletes `web/src/graph/**` and `web/src/styles/graph.css`.
- Builds: `layout.ts`, `scene.ts`, `paint.ts` and `CanvasGalaxy.ts` ported from `galaxy/src/` (drop the
  sigma/xyflow renderers and d3-force; widened-search fallback), `GalaxyView.tsx` with the contract above,
  the client placement loop and `POST /api/layout`, ghost rendering, focus/pulse, spawn animation, Cmd-K
  search, the off-screen node list and `aria-live` announcements, stage brightness mapping, near-zoom cards
  and legend in v2 stages, hue assignment including the umbrella rule.
- Acceptance:
  - `node --test web/tests/galaxy*.test.ts`: 25 sequential random inserts and the adversarial growth runs
    with 0 displacement and 0 overlaps; umbrella re-placement (`synthesis/umbrella-layout.ts` cases) with 0
    displacement of unmoved nodes; a depth-8 chain with 0 overlaps; a forced-infeasible insert (parent ring
    fully enclosed) placed by the widened search with 0 displacement.
  - `layoutAll` on the 2k synthetic set <= 30 ms in node (measured 13.5-14 ms).
  - Playwright on `vite preview`, 1440x900 DPR 2, 2k set: 60 fps with 0 frames over 20 ms on the scripted
    camera path at 1x; main thread <= 3 ms per frame (measured 2.06).
  - Screenshots far/mid/near on the 345 and 2k sets, hover path, spawn mid/done: viewed; no overlapping labels.
  - Against a WP0 server with a 200-node seeded DB: after a reload, every node's position equals the stored
    one (no movement); a second tab adopting the first tab's positions (insert-only) is observed.

**As built (WP1, 2026-09-25).** Deltas from the text above that other WPs consume:
- Files: `web/src/galaxy/{layout,place,scene,paint,CanvasGalaxy}.ts` and `GalaxyView.tsx`, `web/src/styles/galaxy.css`.
  `place.ts` (not in the plan) is the placement loop's pure core (graph -> layout library, which nodes to place, spawn
  origins, hues, the rows for `POST /api/layout`, the ghost spot), so node tests cover it. Layout ids are store ids; the
  virtual core is id 0. `web/bench/`: `synth.ts` (the track's synthetic libraries as `/api/graph` JSON with v2 stages
  and store-valid links), `synth-json.ts` + `seed.py` (seed a data dir, stages as lesson/set rows), `shots.mjs`,
  `measure.mjs`, `ux.mjs`, `persist.mjs` (Playwright, installed Chrome, `--mute-audio`).
- Widened search (decision 3): after the 3.2x ring, the radius grows x1.25 per step up to `reach` = farthest existing
  node from the parent + the subtree's disk + 2x34 + 46, where every candidate clears everything, so it always ends.
  Forced in `tests/galaxy-layout.test.ts`; 0 widenings in 2x25 random and 44 adversarial inserts.
- `Focus` with empty `ids` frames the whole library (use it for "the camera eases out" while locating). A focus frames
  its nodes and their children (a lone leaf with its parent) at zoom <= 2.6; `pulse` draws two yellow rings over 1.8 s
  starting 0.42 s into the 0.7 s flight.
- `Ghost`: drawn where the placement's branch root would be inserted now, the branch modelled by a stub of the measured
  size (`docs/v2/placement/runs`): under the core (a new subject) 1 + 7 + 28 nodes, under any other anchor 1 + 5 + 15.
  An umbrella's root also takes the subtrees of `umbrellaChildIds`, placed again with it as the store's move makes the
  galaxy do, so it lands on the subject ring, never on the core. Dashed edges from the anchor (the core for null) and to
  each adopted subject. It breathes for 6.6 s after it appears or moves, then holds still (no redraws while a placement
  waits). The camera flies there when the ghost changes; other labels keep clear of the ghost's title. An `anchorId` not
  in the graph draws no ghost. Measured against real inserts of branches around the measured shapes (new subjects
  1 + 6..8 + 28..40, branches 1 + 5..6 + 15..24): new subject 42-43 u off on the 345 library, 43 u on the 2k set except
  one size class that lands on the far side of the ring (4,858 u); branches median 0 u, max 225-284 u; umbrellas whose
  generated part is 36-43 nodes median 0 u, max 43-316 u.
  In the harness a "Wine" subject landed exactly on its ghost and a CS + Economics umbrella 73 u from it (1,050 u from
  the core; the centroid ghost it replaces sat 0.0 u from the core).
- Umbrella hue (decision 22): a new top-level node with no hue takes the hue of its child with a stored hue (a former
  subject keeps its `hue` after a move) and the largest `rollup.total`; ties keep the first in `ord` order.
- Stages: stars of topics and deeper use the brightness above; the core, subjects and areas stay fully bright (they are
  the map's anchors, as in the prototype). Glyphs (cards and legend): new hollow grey, started half teal, learned solid
  green, practiced solid green with an outer ring, mastered solid gold with an outer ring.
- `rightPad`: framing centres content in the canvas minus the panel; selecting a node under the panel pans it into view
  (judged by where a running camera flight lands, so Cmd-K then a fast Enter still ends at the search result's zoom).
  Labels keep clear of the panel and of the legend.
- Cmd-K does nothing while an `[aria-modal="true"]` dialog (the Theater) is open.
- Insert-only is per row: if another tab stored some of the same rows first, this tab adopts them; nodes it placed under
  an adopted node keep this tab's positions (hypothesis: needs two structure changes between the tabs' refetches; not
  reproduced). `insert()` never moves a node that already has a position, also when it sits under a new node.
- A position this tab sent is trusted over the graph only while its `POST /api/layout` is in flight
  (`place.ts` `sent`/`answered`/`settle`). Once answered, the next graph is the truth: a node that graph shows without a
  position (a move since: an umbrella, its undo, a new parent) is placed and stored again. The graph refetch that shows
  an Undo is WP6's: `App.tsx` refetches on job `done`/`error` and on stream open, and an Undo publishes only a placement
  `undone` event, so until the next refetch the galaxy still draws what the Undo removed.
- `window.__galaxy` (ready, view, frame times, positions, screen coordinates, label boxes) exists for `web/bench` only.
- `vite preview`'s proxy keeps the browser's `/api/events` open after the backend exits, so behind it the app never sees
  the stream reopen; served by `edu serve` the stream drops and the app refetched 2.6 s after a restart (measured).
- Dependencies: `d3-quadtree` 3.0.1 (+ `@types/d3-quadtree` 3.0.6); dev `playwright-core` 1.63.0 (bench only);
  `@xyflow/react` and `@dagrejs/dagre` removed; the `src/graph` exclude left `tsconfig.app.json` with the folder.
- Measured (M3 Max, headless Chrome 1440x900 DPR 2, `vite preview`, 1,992-node seeded library): 60 fps, 0 frames over
  20 ms, main thread 1.85-2.55 ms per frame over 6 runs at 1x (5.69-6.22 at 4x); `layoutAll` median 13.3 ms in node.
  Re-run after the review fixes: 1.35-1.68 ms over 3 runs at 1x, 5.1 at 4x, 60 fps, 0 frames over 20 ms. Link-aware
  ordering: 0.477 (345 library) and 0.610 (2k set) of the link-blind link length, now asserted (<= 0.6 and <= 0.7).

**WP2 Placement (backend + composer UI).**
- Owns: `src/edu/library.py`, `src/edu/placement.py`, `src/edu/prompts/{locate,generate,links}.md`,
  `src/edu/api/placements.py`, `tests/test_placement*.py`, `web/src/placement/**`, `web/src/EmptyState.tsx`;
  deletes `src/edu/curriculum.py`, `src/edu/prompts/curriculum.md`, `tests/test_ai_curriculum.py`.
- Builds: `lib.py` -> `edu.library` over store rows (full outline only; the fisheye/descent code and
  `expand_ids` are not ported, decision 24); `place.py` + `linkpass.py` -> `edu.placement` (merge the
  scaffold bullet into `locate.md`, add `scaffold` to `Locate`, the empty-deepen rule for expand); the
  placement state machine, events and routes; the Composer with the props in the web contract (text box,
  examples, `MicButton`), placement card (path, rationale, editable context, alternatives, umbrella
  checkboxes), Recent additions with Undo; `web/src/placement/api.ts` including `expandNode`.
- Acceptance:
  - Offline: `selftest.py` ported (id allocation, policies, `build_ops` validation of duplicates, depth <= 7,
    ancestor links); replaying the saved Finance umbrella (`placement/runs/eval`, `lib_5.json` 281 nodes -> `lib_6.json` 319)
    through `build_ops` + `store.apply_ops` reproduces `lib_6` and `undo_placement` restores `lib_5` exactly;
    `check_tree` clean.
  - State machine with a monkeypatched `structured`: umbrella -> `awaiting_choice`; choose -> `generating` ->
    `applied` -> `linked`; cancel; undo 409 after a lesson exists; choose on `undone` regenerates.
  - Real calls (about 12): on the 201-node seed library (`placement/runs/seed/lib_5.json`), Wine (new_subject), "LBO
    modeling in depth" (deepen), "Kitchen chemistry" (exists -> deepen by policy), "Finance" (umbrella ->
    Accept). Expectations are already in `placement/expected.json`. Pass: 4/4 agree; locate <= 15 s each;
    each auto-committed placement applied <= 60 s after the request.
  - Screenshots of one placement (ghost at anchor, card, spawned nodes, undone) against WP1's galaxy if merged,
    else the WP0 stub list: viewed.

**As built (WP2, 2026-09-25).** Deltas from the text above that other WPs consume:
- `placements.decision` holds `edu.placement.Decision` (store ids): the Locate fields (`action, anchor_id, topic_title,
  personal_context, umbrella_child_ids, scaffold, related_ids, alternatives[{action, anchor_id, why_not}], confidence,
  rationale`) plus `raw_action` (before the policies; null for an expand), `policy` (what the policies changed) and
  `chosen` (the alternative being generated, an index; null = the proposal). A choose keeps the proposal and its
  alternatives, so later picks index the same list; `umbrella_child_ids` and `learner_context` in the body replace the
  stored ones.
- `card` (events and `GET /api/placements/{id}`, computed against the current library): `{action, topic_title,
  rationale, confidence, raw_action, policy, chosen, anchor: [{id,title}] root first | null, scaffold,
  personal_context, inherited_context: [nearest first], proposal: {action, anchor}, alternatives: [{action, anchor,
  why_not}], umbrella: {moves: [{id,title,total}], others: [...]} | null}`; `others` are siblings of the moved
  subjects that contain a `related_ids` node. `GET /api/placements/{id}` = the row + `decision` + `card`.
- Routes: a pick that does not fit the library (unknown alternative, umbrella children with another parent) is 422;
  a wrong status 409; expand of a depth-7 node 409. `POST /api/topics` accepts `via` but stores it nowhere (the
  placements table has no column for it).
- A placement that creates nodes runs two jobs in the structure slot: the branch job ends right after `applied` (so
  App.tsx's refetch on its `done` spawns the branch then, as in the flow above), and the cross-link pass is a second
  job ending after `linked` (its `done` refetches again and the links appear). Both results have the documented
  shape; the second adds the pass's links and rejections. `exists` and an empty deepen start no link pass (no
  `linked` event). An awaiting placement's job ends with an empty result. Undo cancels a link pass still queued or
  running. A failed link pass keeps the branch (ERROR log, `linked` event saying so, job `done`). So does a link pass
  cancelled, queued or running, while its placement is still `applied`, i.e. by a shutdown or a process exiting
  (ERROR log only; nothing re-runs it). **For WP6's `edu topic`:** when the branch job's `result.created` is
  non-empty, follow the placement's second job (or wait for its `linked` event) before exiting, or the links are lost.
- The link pass joins the structure slot's queue when the branch applies, so it runs after any placement submitted
  earlier. Measured with scripted replies (A's generate held while B was submitted): events A generating, B locating,
  A applied, B located, B generating, B applied, A linked, B linked. With real timings A's links can wait for B's
  whole locate and generate (~35-45 s) instead of ~5 s. Running the pass outside the slot needs a slot-less job
  (`jobs.py`, WP0) or a refetch on the `linked` event (App.tsx, WP6); not changed.
- Undo is synchronous (no job), so App.tsx does not refetch after it: the undone branch stays drawn until the next
  job ends or a reload (observed in the WP2 screenshots). **Contract gap for WP6 (App.tsx):** also refetch the
  graph on a placement event with status `undone`. The node panel's delete has the same gap. So does the card's
  "Other places" after `applied` (Undo, then choose): the undone branch stays drawn until the new branch job ends
  (~35-45 s).
- Placement events: `node_ids` = the anchor or moved subjects (`located`, `awaiting_choice`, `generating`), created +
  moved (`applied`), both ends of the new links (`linked`).
- The personal context is stored on every new node that hangs from an existing node (the branch root; for a deepen,
  each chain root). The prototype dropped it for a deepen.
- Scaffold: code creates the scaffold nodes (keys `scaffold:1..`, summary empty, difficulty 1) and puts the topic's
  root under the last; Claude gives that root parent null. A scaffold title that already exists is a locate problem
  (attach there instead).
- The prototype's attach depth check was off by one (`depth(anchor) + 3 > 8` let a branch reach level 8); now `>=`.
- Validation drops the prototype's near-duplicate and >15-link warnings (their only consumer was the prototype's
  preview); size bands are logged as WARNING. A generated link whose pair is already linked is skipped.
  `edu.library` has no `near_duplicate` or `subtree_relevance`: nothing uses them once the preview warnings and the
  fisheye view (decision 24) are gone; the hints are BM25's top 8 plus exact normalized-title matches.
- A word is a stopword when it or its stem is listed (the first build tested only the stem, so "essentials" and
  "versus" were never dropped; the real Wine run created "Wine Essentials" under "Wine"). Step 6's restatement check
  is the normalized duplicate check: a child named after its parent plus filler words ("Wine Essentials" under
  "Wine") has its parent's normalized title. A child that adds a content word to its parent's name is left to the
  generate prompt.
- An empty deepen applies nothing and sets the node `expandable = 0` (the generate prompt allows empty `nodes`).
- Lexical pre-pass (Library.load + hints, stemming cached): 4.9 ms at 412 nodes, 52.5 ms at 4,120 (load 4.9 + hints
  47.6, of which building the BM25 index is 44.5; `bench_hints.py` on eval `lib_10` and ten renamed copies): it passes
  step 0's 50 ms near 4k nodes (about 100 subjects), where decision 24 is revisited anyway.
- Real calls (12, 2026-09-25, on the seed library through the web app): Wine -> new_subject; "LBO modeling in depth"
  -> deepen Private Equity > Valuation and Deal Structuring > Leveraged Buyout Model; "Kitchen chemistry" -> exists,
  made deepen at Cooking > Food Science by the depth guarantee; Finance -> umbrella moving Private Equity (taxes
  offered unchecked), accepted. 4/4 agree with `expected.json`; locate 5.3-7.8 s; the three auto-commits applied
  34.0-46.8 s after the request; 0 fix-ups; about $0.98 list for all 12.
- Web: `TopicForm` (in `EmptyState.tsx`) is the one topic box, in the top bar and on the empty library, with
  `MicButton`; `web/src/placement/api.ts` exports `expandNode(nodeId, text?)` for the node panel. The Composer follows
  the latest placement from any source (an expand started in the node panel shows its card too) and re-shows the
  newest pending placement after a reload. A pending row in Recent additions (waiting for a choice, finding a place,
  writing) reopens its card, so a waiting card that was closed or replaced by a newer placement stays reachable. A
  row whose placement found an existing topic reads "found" and has no Undo (the card's "Other places" still undoes
  it before choosing). It sends `Focus{ids: []}` at `locating` (the camera eases out), the anchor or moved subjects
  (if any) at `located`, and a pulse on the node for `exists`. The card words the depth guarantee for the learner and
  does not show `policy` text; its one live region is a visually hidden status and message line, so the elapsed timer
  is not read out. The context saved on the branch root after `applied` is stored on the node only; the placement's
  `decision.personal_context` keeps what the placement used.

**WP3 Lessons v2.**
- Owns: `src/edu/{schemas,pipeline,narration,tts}.py`, `src/edu/render/{edscene,media,static_check}.py`,
  `src/edu/prompts/{plan,scene,critique,frame_qa,repair}.md`, `tests/test_ai_{pipeline,scene_prompt,tts}.py`,
  `tests/test_render_*.py`, `tests/conftest_render.py`, `tests/test_core_schemas.py`, `tests/test_narration.py`,
  `tests/fixtures/**` except `tests/fixtures/uploads/**` (WP4). `config.py` is WP0's (it applies the lesson
  config diff).
- Builds: re-apply `lesson/diffs/*` (except `config.py.diff`); `_context_text` for the v2 `context.json`
  (`lesson_kind`, integer difficulty, `tier`, path objects, `learner_context`, `request`, no
  `learning_goals`); per-sentence narration; captions; helpers; prompts.
- Acceptance:
  - The ported suite passes: the 162 tests that passed on the snapshot plus the 12 v1-interface tests updated
    (Beat fixtures, timing dicts, context `kind`, beats.json with sentences, the brief header regex). Report
    the 12 updates as test changes. New tests: `narrate()` offsets and pauses, `sentence()` order errors and
    frame alignment, `words()` on numbers, `validate_plan` sentence rules, `sentence_cues` contiguity.
  - One full concept lesson end to end (`EDU_TTS=say`, about 15-20 calls) from a `context.json` written by
    `store.lesson_context` (not the track's hand-written one) for a node with a non-empty `learner_context`:
    every scene passes; caption onsets within +-50 ms of speech onset (`lesson/exp/measure_scene.py`);
    135-155 wpm including pauses; the plan uses the learner context in its running example (read and
    reported either way).
  - Render the planned overview (`lesson/data/lessons/pe_overview`, never rendered) through scenes and
    assemble; a person watches it for "does not teach the child's mechanism".
  - Plan + critique one difficulty-3 (intermediate) and one difficulty-4 (advanced) node (about 6 calls);
    check them against the tier rules. If either fails, the tier default stays basics until fixed (and this
    document says so).

**As built (WP3, 2026-09-25).** Deltas from the text above that other WPs consume:
- Reconciled with the v1 E2E fixes made after the lesson track's snapshot. Per-beat `media.caption_cues` is removed
  (the design replaces it); its two-caption-line limit survives as `schemas.MAX_SENTENCE_CHARS = 100`, checked per
  sentence by `validate_plan` and stated in `plan.md`. The checkpoint rest time (WP5's `checkpoints.ts`, 5 ms before
  the checkpoint) still shows the paused beat's last caption, because a beat's last cue runs to the beat's end, which
  is the checkpoint time (checked on the 12 checkpoints of the three rendered lessons and one re-render).
  `shared_setup` is unchanged. The E2E's whole-circle rule stays in `scene.md` and is restored in `plan.md` (the
  lesson-track diff had dropped it).
- `audio/<beat_id>.wav` is stereo (both channels equal). manim muxes scene audio as stereo AAC, and swresample's
  default upmix of a mono track plays the narration 3.0 dB quieter than synthesized (measured RMS ratio 0.705). This
  fixes loudness, not timing: cross-correlating each beat wav against `lesson.mp4` puts the narration -1.33 to
  0.00 ms from where the pipeline placed it in both the mono and the stereo render of the concept lesson below. The
  +66 ms cue of the mono render came from the fixed -45 dBFS onset threshold of `measure_scene.py` crossing later
  on the 3 dB quieter track; measured at -48.1 dBFS, the mono render gives -4.0 to +31.0 ms, the same as the stereo
  render at -45 dBFS. Sentence wavs in `audio/sentences/` stay mono and untrimmed (the TTS output; trimming happens
  in memory); `narration.json` is unchanged.
- `EdScene.sentence(n)` requires `sentences` in beats.json (no fallback for v1 beats.json; those lessons are already
  rendered).
- `bars` and `waterfall` take negative values: a negative bar hangs below the baseline (the zero line) with its value
  under it, a waterfall whose running total goes below zero hangs from the zero line, and the names sit under the
  lowest bar; negative amounts print as "-" + `fmt` of the magnitude ("-$10M"). Positive charts are laid out exactly
  as before. `validate_plan` does not count a period after a single letter (U.S., e.g.) or a title (Mr, Mrs, Ms, Dr,
  Prof, St, Mt, Jr, Sr, vs) as a sentence end; "Washington, D.C. Then ..." is therefore not flagged either.
- The v1 `CurriculumProposal` and `ProposedNode` models are deleted from `schemas.py` (nothing used them).
- `_context_text` renders the kind with its length targets, tier, "Node difficulty: d of 4", the path, summary,
  learner context (nearest first), the request text, builds-on marked LEARNED at stage learned or above, children
  (overview only) and siblings; `built_on_by` and `related` are not rendered. The WP0 note about the v1
  `_context_text` no longer applies.
- `plan.md`, `critique.md` and `scene.md` adopt the script-quality study's recommendations
  (`script-quality/REPORT.md`, copied here from the session scratchpad: the one-call prompt rewrite went 34-8-12 in
  blind pairwise judging over 6 topics, and its two `scene.md` rules won 4 of 5 blind render comparisons). In
  `plan.md`: "Who is listening", 12 rules for how the lesson moves (stakes, one question held open per scene, one
  running example and one analogy, the naive guess failing on screen, show then name, refutation within three beats),
  narration rules (talk to one person, about 2 spoken numbers per 100 words with exact values on screen, turns between
  beats, point at things by name rather than colour, stock phrases to avoid), and stories that are true and in
  `sources` or clearly hypothetical. The critique enforces these. `scene.md` keeps each beat's picture up until the
  beat ends and counts titles and tags in the 6-text budget. Besides the whole-circle rule above, one change to the
  study's file: rule 12 ("no trailer for other lessons") lets an overview still end on its map with the suggested
  first part. Not adopted: the writers' room and script-doctor pipelines (both lost to the one-call rewrite), the
  study's rhythm rule (it conflicts with the 20-word cap) and a one-sample natural-colour rule for physical objects.
  The study's blind judge of the merged `plan.md` was blocked by a 429, so its margin over the previous `plan.md` is
  unmeasured.
- Measured with `EDU_TTS=say` (`-r 110`). Real calls: 36, all succeeded.
  - Prompt versions: `pipeline` reads the prompts once, at import. The concept lesson and the tier runs started at
    20:18:30-20:18:42 EDT, after the study's three files were adopted (20:17:24) and rule 12's overview exception
    was added (20:17:28), but before the whole-circle rule was restored in `plan.md` (20:21:05; times from the
    builder's edit log, matched by a snapshot of `src/` taken in between). So their plan and revise calls ran the
    shipped `plan.md` minus that one paragraph (`scene.md` already had the rule; `critique.md` was final). The
    overview critique and revise (20:28) ran the shipped `plan.md`. No run has used the shipped `plan.md` on a
    concept plan.
  - Concept lesson "Grind Size and Extraction" (Home Espresso > Pulling a Shot), from `edu lesson 5` on a
    store-written library. Learner context: "owns a Breville Bambino Plus espresso machine". It builds on
    "Dissolving and Solubility".
    - 14 calls: plan, critique (5 must-fix), revise, 5 codegen, 5 frame QA, 1 frame-QA repair. 18.6 min wall.
    - All 5 scenes passed on their first code with 0 repairs. The lesson is `ready` and its basics set (c1-c4 and
      final) is imported.
    - Narration: 835 spoken words, 347 s, 144.2 wpm including pauses (voice 162.3 wpm, tempo 1.0).
    - Captions: 87 contiguous cues, at most 88 characters. Speech onset minus cue start is -4.0 to +31.0 ms (mean
      7.3) with stereo beat wavs. The same lesson rendered with mono wavs measured one cue at +66 ms, an artefact
      of the onset threshold on the quieter track (see the stereo note above); its audio sits in the same place.
    - The running example is the learner's Bambino Plus: the hook, "Say you pull a shot on your Bambino Plus", its
      double-floor versus plain basket, and the manual's 15-second drip rule.
  - The lesson track's overview plan (`pe_overview`): 8 calls, 3.4 min, 52 cues from -4 to +34 ms, 145.8 wpm. Its
    scene 3 works through the returns arithmetic ($40M, +$50M from the price, +$30M from paydown, $120M = 3x), which
    is the mechanism of the LBO and exits children. Today's critique on that plan, with a store-written overview
    context, flags this as must_fix (1 of 1). The revision drops the arithmetic walk and leaves "why borrowing makes
    that pay off" to the leveraged buyout lesson, but it still tells the paydown effect, the result and the risk.
    s3b2 shrinks the loan from $60M to $30M ("Its own profits also paid its loan down"). s3b3 says the smaller loan
    left more of the sale for the fund and the fund got back about three times its money; "3x" and "$150M" stay on
    screen through s3b5. s3b6 shows the fund's stake wiped out when the sale price equals the loan. Whether that is
    still the child's mechanism is for Luke to judge when he watches s3b2-s3b6; it has not been re-critiqued. The
    revised plan rendered in 6 calls (3.6 min, 54 cues from -4 to +33 ms). Luke has not watched either video yet.
  - Tiers: "Extraction Yield and TDS" (difficulty 3, intermediate) and "Pressure Profiling and Channeling"
    (difficulty 4, advanced). Each took plan, critique and revise (3 calls) with 0 fix-ups.
    - Intermediate: uses the field's vocabulary (TDS, extraction yield, refractometer, brew ratio) and the model
      EY = TDS x drink weight / dose, with 18 g in, 27/36/45 g out and 12/10/8.8% TDS. It includes the case the
      simple rule gets wrong: the weaker, longer shot extracted more (22% against 18%).
    - Advanced: covers Darcy's law and where it breaks (flow flattens across 6-9 bar as the wet puck compacts), and
      what a profile can and cannot fix. How practitioners decide gets one beat (the critique's nice_to_have). It
      cites real studies: Cameron et al. 2020, and a 2026 Warsaw study the planner found on the web, which the
      builder did not check.
    - Both meet their tier rules on the builder's reading, so the difficulty-based tier default stands.

**WP4 Practice ladder, assignments, uploads, node panel.**
- Owns: `src/edu/{numeric,ingest,assignments}.py`, `src/edu/prompts/{assignment,grade_assignment}.md`,
  `src/edu/api/{practice,uploads}.py`, `tests/test_{numeric,ingest,assignments,api_practice}.py`,
  `tests/fixtures/uploads/**`, `web/src/node/**` (NodePanel replacing `Drawer.tsx`, which it deletes),
  `web/src/practice/**`, `web/src/styles/drawer.css`.
- Builds: `assignments/proto/edu_assign/*` ported (spec schema, validate, generate + blind check, learner
  view, grade, numeric, ingest with sandbox profile and the widened text suffix list); the practice job
  (`rung` advanced|assignment; 409 without a ready concept lesson); upload routes on the generic table;
  hints/solution routes; `202` + background grading + `attempt` events. Web (`web/src/practice/api.ts` for
  its routes): the node panel with the props in the web contract (path, Inside, Builds on/Related, lesson
  button showing the tier, ladder with stage, Expand via WP2's `expandNode`, delete with `rollup.total`
  confirmation), Apply/Project panel (numeric fields with unit suffixes, text box with `MicButton`, drag-drop
  and paste uploads with preview thumbnails, feedback rendered as text/markdown with no raw HTML and KaTeX
  `trust:false`, hints, show solution).
- Acceptance:
  - The 49 prototype tests pass; reverting to v1's quote matcher and removing the upload-evidence guard each
    fail a test; the saved-outputs rescoring test reproduces all 17 recorded scores and passes.
  - Upload API with curl against the server: 30 MB -> 413 with Content-Length and chunked; the traversal name is
    display-only; an xlsx preview is 404; an image preview carries `nosniff`; originals are mode 0600; every
    hostile fixture is rejected with a readable reason.
  - Real calls (about 8): generate an Apply spec from the LBO plan (`lesson/data/lessons/lbo`) with blind
    check; grade a correct and a wrong submission through `POST /api/items/{id}/attempts` (pass/fail as
    expected, `attempt` events received); generate an Apply spec for a non-quantitative concept (jazz ii-V-I or
    knife skills) and confirm `validate_spec` passes with a rubric-only task (settles the hypothesis either
    way); one photo project grading through the API.
  - Screenshots: node panel for an overview and a concept node, Apply form, upload thumbnail, graded
    feedback: viewed.

**As built (WP4, 2026-09-25).** Deltas from the text above that other WPs (WP6 above all) consume:
- `edu.assignments.make_spec(context, plan, level, stem, lesson_id=None) -> AssignmentSpec` (`context` from
  `store.lesson_context`, `plan` the lesson's plan.json) writes `<stem>.draft.json` (the first spec),
  `<stem>.problems.json` (`{validation, after_fix, blind}`), `<stem>.blind.json`, and `<stem>.json` only when the
  spec validates (after at most one fix-up) and the blind solve lands within every tolerance; otherwise it raises
  ValueError. A blind mismatch fails the task (no second fix-up). WP6's pipeline stage calls it with
  `stem = lesson_dir / "assignment.apply"`; the lesson job imports `assignment.apply.json` with
  `store.import_assignment_set(conn, user, node_id, set_id, "advanced", spec, learner_view(AssignmentSpec(**spec)))`.
- The practice job (Apply retry or Project) writes `data/practice/<set_id>/spec{,.draft,.problems,.blind}.json`.
- `POST /api/uploads` also returns `warnings` (formulas without saved results in an .xlsx; a PDF without a text
  layer), kept in ingest.json too. 415 = a kind that is never accepted (`edu.ingest.Unsupported`: HTML/SVG named as
  anything, zip, .numbers, .pages, .3mf, audio, video, 3D models); 422 = a refused file of an accepted kind. A name
  longer than 120 characters is shortened with its suffix kept (plain text is accepted by suffix).
- An assignment attempt is also a 422 (no attempt recorded) for an unknown numeric field id, an unknown upload id,
  the same upload twice, a file kind none of the task's upload slots takes, or more than 8 files. Files carry no
  slot, so each required slot must get a file of its own that its kinds take (a bipartite matching); the 422 names
  the slots left empty. Uploads reach the grader as `f1..fn` in the order of `upload_ids`.
- Learner content reaches the grader only as document blocks and images. The instruction text carries each number
  as code parsed it (never the typed string) and each file as id and kind; the label before a photo is `[f1]`; a
  file's name appears only as its document title (`f1: name`, for PDF and text files).
- Served grade of an assignment attempt (GET /api/sets/{id}, GET /api/attempts/{id}): `{score, passed, feedback,
  next_step, submission_notes, addressed_to_grader, model_called, numbers:[{id, ok, expected?}]}`. The per-criterion
  items (their descriptions state the answer) and the raw model output are stored but never served. `expected` and
  `reveal.reference_solution` appear once the learner passed the item or opened the solution. Mcq/prediction/written
  items answered through `POST /api/items/{id}/attempts` return `{id, status, score, passed, grade, first,
  set_result}`; a basics `final` decides the basics gate as the lesson route does. The set view does not say how
  many hints exist; the UI learns there are no more from the 404. Every served attempt also has `files`: its
  uploads as `POST /api/uploads` described them (`{id, kind, name, bytes, preview, warnings}`), so a reopened task
  puts them back in the answer and "Submit again" sends them.
- `reveal.reference_solution` and `POST /api/items/{id}/solution` serve `learner_solution(spec)`: the model names
  computed values instead of working them out, and code puts each value (formatted as the task panel's data table
  formats values, `$` escaped for its markdown) where a data or step name with an underscore stands, bare or in
  backticks. One-word names ("by", "years", "mx") stay as written because they can be ordinary words; the photo
  solution still says "(mx, my) = (9, 8)". Hypothesis, not seen in the 5 generated specs: a name inside `$...$`
  math would break that math span. The grader still gets the solution with its names, next to the reference steps.
- The ingest worker runs as `python -m edu.ingest`, always under sandbox-exec (the prototype's `sandbox=False`
  switch is gone), and its timeout kills the worker's process group.
- `prompts/assignment.md` differs from the prototype's in three places: the v2 inputs (tier, path, the lesson's
  goals, misconceptions and final question, learner context plus the request text); "when nothing is computed,
  leave data, steps and numeric_fields empty"; "never ask for audio, video, 3D, zip, .numbers or .pages files; ask
  for a photo or a PDF/.xlsx export". `grade_assignment.md` is the prototype's, unchanged.
- `tests/fixtures/uploads/` holds the hostile and ordinary upload files and `trials/` (the three trial specs and the
  saved grader outputs of both trial runs, text sources only). The docs/v2 copy lacks `trials/results_run1`, which
  the prototype's rescoring test reads; it was copied from the session scratchpad.
- Web: `NodePanel` opens `web/src/practice/TaskPanel.tsx` as a wider sheet (min(760 px, 100%)) over the canvas.
  **Contract gap for WP6 (`App.tsx`):** App pads the galaxy for a 420 px panel (`rightPad`), so while the sheet is
  open the selected node can sit under it (clipped at the sheet's edge in the review's 1440 px screenshots). The
  `NodePanel` props give it no way to report its width; options: an optional `onWidth(px)` prop that App passes to
  `rightPad`, or App reading the width from a CSS variable.
  Model text (task, feedback, hints, solution) renders through `web/src/practice/Markdown.tsx` as React elements:
  no raw HTML, KaTeX with `trust: false`, pandoc's rule for `$` (so "$30 million and $90 million" stays text).
- `assisted` follows decision 11: only a `solution` reveal makes a later pass assisted. Hints are counted in the
  attempt's `meta.hints_seen` and do not affect the gate.
- Measured with 6 real calls through the API (2026-09-25, scratch data dir, all accepted). LBO Apply from
  `lesson/data/lessons/lbo/plan.json`: generate 52.8 s + blind 5.0 s; no validation problems; the blind solve
  matched 6/6 fields. Grading: a correct answer scored 1.0 and passed (9.4 s); a wrong one (paydown ignored,
  "same % as the company", "free boost") scored 0.0526 and failed (13.3 s), with both misconceptions matched. Both
  `attempt` events arrived. Jazz ii-V-I Apply (a hand-written plan): the spec came back rubric-only (0 data, steps
  and numeric fields; 7 criteria), passed `validate_spec` with no fix-up, and skipped the blind check (71.7 s). That
  settles the non-quantitative hypothesis: such specs validate. Photo Project (the trial's `photo.json`, the
  correct construction uploaded as HEIC): 1.0, passed (24.0 s). After the review fixes (parsed numbers and file ids
  in the instruction text), 1 more real call re-graded that submission from a reopened task: 1.0, passed, not
  flagged (37.1 s, $0.14 list).
- Seen in those outputs, not changed. The LBO task text stated a computed step value ("the \$84M-type acquisition
  loan", the debt at entry) despite the prompt rule; the candidate check under Risks compares only numeric fields,
  so it would not catch this.

**WP5 Voice tutor.**
- Owns: `src/edu/{stt,tutor}.py`, `src/edu/prompts/tutor.md`, `src/edu/api/tutor.py` (transcriptions, ask,
  questions), `stream_text` in `src/edu/llm.py` (WP5 is the only phase-1 editor of that file),
  `tests/test_{stt,tutor,llm_stream}.py`, `web/src/theater/**` (Theater, AskPanel, and `MicButton` placed in
  `FinalCard`), `web/src/voice/{MicButton.tsx,useRecorder.ts,api.ts}`, `web/src/styles/theater.css`.
- Builds: `voice/tutor.py` split into `edu.stt` and `edu.tutor`; the streaming ask route writing `tutor_qa`;
  the Theater rail tabs, Q key, stage pill, Continue, Replay chips (no Listen chip); `useRecorder` (hold vs
  tap at 350 ms, silence stop, 32 kb/s) and `MicButton` (records, calls `POST /api/transcriptions`, hands the
  text to `onText`).
- Acceptance:
  - STT regression on the 36 noisy-opus clips (`voice/samples`): small.en with the lesson prompt WER <= 2%
    and jargon recall >= 90% (measured 1.4% / 94.8%); gate 108/108 speech accepted, 4/4 no-speech rejected.
  - Real calls (3) on the delaunay1 fixture lesson (the preserved copy of `build/ai/data/lessons/delaunay1`): first delta <= 5 s and done <= 10 s after the request;
    the second question's prompt reads the lesson prefix from cache; `tutor_qa` rows written; history appears
    in the next question's context.
  - Chrome with a fake mic playing a question (`--mute-audio`): hold Q for 7 s; transcript <= 0.5 s after
    release; answer streams; Continue resumes at the interrupted cue's start; a noise-only press shows
    "(nothing heard)" with no STT or LLM call. Screenshots viewed.
  - User step (not automatable): Luke records 10 real questions; if more than 1 transcript is wrong in a way
    that changes the question, switch `EDU_STT_MODEL` to large-v3-turbo and re-check.

**As built (WP5, 2026-09-25).** Deltas from the text above that other WPs consume:
- Files: `src/edu/{stt,tutor}.py`, `src/edu/prompts/tutor.md`, `src/edu/api/tutor.py`, `stream_text` in `src/edu/llm.py`;
  `web/src/theater/{Theater,AskPanel,FinalCard}.tsx` and `useAsk.ts`, `web/src/voice/{MicButton.tsx,useRecorder.ts,api.ts,
  mic.css}`, `web/src/styles/theater.css`; `tests/test_{stt,tutor,llm_stream}.py` (31 tests) and `web/tests/voice.test.ts`
  (4 node tests of the ask stream's client; a new file outside the matrix that tests only WP5 code). The tests read the
  preserved inputs in place (`docs/v2/voice/samples`, `docs/v2/fixtures/delaunay1`); their media files are git-ignored, so
  the tests need this machine's copy.
- `POST /api/transcriptions`: 422 for an empty or undecodable body. With `lesson_id` the lesson must exist and be ready
  (404/409), and Whisper gets `"<plan title>. <colour-role symbols>."`. `GET /api/lessons/{id}/questions` rows add
  `see_time`, and the call starts loading the STT model in the background (the Theater calls it when a lesson opens; a
  first transcription elsewhere loads it cold, 1.45 s measured).
- `POST /api/lessons/{id}/ask`: 409 unless the lesson is ready; 422 for a blank question or `t < 0`. The model's closing
  `[[see:<beat>]]` is held back while streaming and never shown; an unknown beat id or a missing marker is logged at
  ERROR and gives no Replay chip. A failed call, a refusal included, ends the stream with the `error` event (the 200 is
  already sent, so it is not a 502); nothing is stored, and the thread drops the failed answer's streamed part. The route
  logs `first text` and `done` seconds after the request at INFO.
- Context: v2 `context.json` path entries carry no stage, so "learned ancestors" became the `builds_on` entries at stage
  learned or higher. A checkpoint (or the final) counts as answered when this user has a graded attempt on it, from
  any viewing. An unanswered `check` is "not answered yet: do not reveal its answer" wherever playback is, because a seek
  opens its card at or past its time (beside the typed box) and the gate counts first answers; only a prediction the
  video played past is "skipped" (fixed in review: states were time-based, so an open card's check was "skipped").
  Beats are read from `sentences` (v2 plans) or `narration` (the v1 delaunay1 fixture).
- Theater: the rail's typed box stays usable while a checkpoint or final card is open (the mic is disabled, and the stage
  pill is hidden: the card holds the video). Opening the Theater moves focus into it: before, Space after "Watch lesson"
  re-clicked that button behind the modal instead of Continue (seen in the Chrome run). Continue takes the focus when it
  appears (unless a follow-up is being typed), so Space continues after CC, a chapter or a typed question too.
- `MicButton`'s note ("Nothing heard", "microphone is blocked") opens above the mic, or below it when the window has no
  room above (the top-bar mic; it was drawn off-screen before the review).
- Measured (M3 Max): STT regression on the 36 noisy webm/opus clips with the track's prompts, WER 1.42%, jargon recall
  94.79% (91/96); the prompt built from the delaunay1 plan on its 24 clips, WER 0.16%, jargon 100%; gate 108/108 speech
  and 4/4 no-speech. Three real tutor calls on delaunay1 (effort low, 2 frames): first delta 1.64 and 3.11 s, done 4.37
  and 5.47 s after the request (API); the third, asked by voice in Chrome, 6.45 s of CLI time. So the acceptance's
  first-delta and done bounds are measured on 2 of the 3 calls; the route's timing log lets WP6's E2E voice question
  measure the third (WP5's call budget is spent). Calls 2 and 3 each read 4,157 cached tokens (call 1 wrote 7,120);
  $0.061, $0.033, $0.039 list. The third answer ran 8 sentences (~130 words) against the prompt's 2-5. Chrome with a fake
  mic: release to transcript 205-209 ms (STT 0.13 s); a noise-only press showed "(nothing heard)" with STT skipped
  (0.000 s) and no LLM call; Continue resumed at the interrupted cue (4:13.8 for a question at 4:22).

### Phase 2: integration (one builder)

**WP6 Integration and end to end.**
- Owns (after phase 1 merges): the `assignment` stage call in `src/edu/pipeline.py`, the Apply-set import in
  `src/edu/jobs.py`, `src/edu/cli.py` (`edu topic` runs a placement and prints events; if it ends in
  `awaiting_choice` it prints the card and exits 2 with "choose in the web app"), `web/src/App.tsx` wiring,
  `docs/architecture.md` (this document with as-built deltas), `tests/test_e2e_v2.py`. The mics are already
  placed by their owners (`MicButton`); WP6 only verifies them.
- Acceptance:
  - Fresh data dir, real calls (about 35), Chrome `--mute-audio`, screenshots viewed at each step: speak "I'm
    learning 3D printing, I have a Bambu printer" -> placement card -> new subject spawns in the galaxy ->
    open a concept node -> lesson generates with an Apply set -> answer checkpoints -> answer the final by
    voice -> submit the Apply task (text dictated) -> request a Project -> submit a photo -> ask a question
    mid-lesson by voice -> stages and rollups update in the galaxy. Report whether "Bambu" (the stated
    context) shows up in the lesson plan and the Project task.
  - An overview lesson has no Apply set; a failed assignment stage leaves the lesson `ready` with an ERROR log
    and a working "Generate practice" retry.
  - `edu topic "wine"` exits 0 on an auto-committed placement; `edu lesson <id>` behaves as v1.
  - Full `pytest` and `npm test` green; `docs/architecture.md` replaced.

**As built (WP6, 2026-09-25).** `docs/architecture.md` is now the as-built architecture; this document stays the design
record. Deltas from the text above:
- Files: the `assignment` stage in `src/edu/pipeline.py`, the Apply import and the `links` slot in `src/edu/jobs.py`,
  `edu topic` in `src/edu/cli.py`, `web/src/App.tsx`, `tests/test_e2e_v2.py`. Integration fixes in other owners' files,
  each the smallest that worked: `api/lessons.py` (GET of a ready lesson whose manifest is missing is a 409 with a
  message and an ERROR log, was a 500), `placement.py` (the link pass's slot), `assignments.py` (`score`: a
  misconception marked `critical` made every attempt fail, see below), `web/src/node/NodePanel.tsx` (props
  `onTaskOpen`, `onDeleted`), `web/src/theater/Theater.tsx` (the message state takes focus), `web/src/timelineRows.ts`
  (an `assignment` error does not end the timeline's run).
- The Apply task starts once the plan is final and runs beside tts and scenes; `generate_lesson` awaits it after
  assemble and cancels it when the lesson fails or is cancelled. A failure: ERROR log, one `assignment` error event,
  the lesson still becomes ready, and the node panel's "Get an apply task" writes it. The lessons row never takes the
  stage `assignment` (it would read "Writing a practice task" through the scenes, and "stopped at practice task" after
  an interruption). The lesson job imports the Apply set before the basics set (which marks the lesson ready), so a
  ready lesson never shows without it; `set_ids` lists the basics set first.
- The link pass runs in its own `links` slot (1). Measured with scripted replies at the measured median call times
  (locate 7.9 s, generate 35.6 s, links 4.6 s, scaled 1/10; `scratchpad/v2build/wp6/linkq/measure.py`), B submitted
  10 s after A: in the structure slot A's links landed 48.4 s after A applied, in their own slot 4.7 s; B applied at
  the same time either way (77.3 s). The pass creates no nodes and adds each link through `add_link`, which rejects a
  pair that changed meanwhile, so it needs none of the structure slot's serialization.
- App.tsx refetches on job end, on placement `undone` (Undo; "Other places" after `applied` = undo + choose), on a
  graded `attempt` (an Apply/Project pass changes the stage and no job reports it; found in the E2E run, where the
  galaxy still said Practiced after the Project passed), after a node delete (`onDeleted`) and when the Theater
  closes. Not on `linked`: the link pass's job ends in the same step (both at 71.1 s in the Wine run).
- `rightPad` is 760 while the task sheet is open (`onTaskOpen`): at 1440 px the selected node is re-centred in the
  680 px left of the sheet (it sat 40 px from the sheet's edge with its card clipped).
- `edu topic "<text>"` prints the placement's events and follows every job of it, the link pass included; exit 0
  applied, 2 awaiting a choice (message on stderr; the card is in the `awaiting_choice` event), 1 failed.
- `assignments.score` counted a misconception marked `critical` among the criteria that must be met, so a spec with one
  could never pass (the E2E Apply spec marked "80 °C and glue stick first" critical; an answer with every criterion met
  scored 1.0 and failed). Critical now applies to required criteria and numeric fields; any met misconception still
  blocks the pass.
- Measured in the end-to-end run (fresh data dir, `EDU_TTS=say`, Chrome headless with `--mute-audio` and a fake
  microphone playing `say` recordings, 28 real calls, all accepted, $9.94 list):
  - Spoken "I'm learning 3D printing, I have a Bambu printer" came back as "... a bamboo printer." (no vocabulary prompt
    outside a lesson); Claude still stored "Beginner learning 3D printing; owns a Bambu Lab printer". New subject, 44
    nodes, applied 47.1 s after Add (locate 7.3 s, generate 39.5 s), with "Slicing with Bambu Studio", "Bambu Lab
    Printer Lineup" and "Remote Monitoring with Bambu Handy" among them.
  - Concept lesson "First Layer and Bed Adhesion": 24 min, 19 calls (plan + fix-up, critique, revise + fix-up, Apply +
    blind check, 4 codegen, 1 repair, 4 frame QA, 3 frame-QA repairs, one reverted), 5.6 min of video, 147 wpm with
    pauses. "Bambu" appears 10 times in the plan ("Your Bambu probes with the nozzle itself, so leveling also sets the
    squish height"), 6 times in the Apply task ("Diagnose a Lifting Corner on Your Bambu") and in the Project ("run two
    small tests on your own Bambu Lab printer").
  - The Apply task was written 8 min before the scenes finished; its blind check waited about 4.5 min for a background
    slot behind scene codegen (the hypothesis in decision 10: no added lesson time, confirmed once).
  - Voice question at 2:40: transcript 0.21 s, first text 3.1 s, whole answer 6.1 s after release (the third call WP5
    left unmeasured). The answer named on-screen colours in capitals ("the RED shrink pull"); fixed in review (below).
  - Final answered by voice: graded in 8.9 s, 1.0, gate passed (learned). Apply: numbers typed, justification
    dictated: 0.69, not passed (two criteria unexplained); typed resubmission 1.0 but not passed (the `score` bug
    above); after the fix, 1.0 passed (practiced). Project with two rendered photos and a typed report: written in
    60 s (one call, no numeric fields so no blind check), graded 1.0 passed in 25 s (mastered). The subject's panel then
    read "1 of 44 topics here learned".
- Placement latency after the stopword change (item carried from WP2): Wine on the 201-node seed library through
  `edu topic` applied at 66.7 s (locate 7.7 s, generate 36.7 s, a fix-up of 22.2 s because "Wine Basics" restated
  "Wine", links 4.5 s), so it misses the 60 s bound, as WP2 predicted. The fix-up did its job (the branch area became
  "Styles, Structure and Labels"), so the pipeline stays; the bound should read <= 60 s without a fix-up (34-47 s
  measured) and about 70 s with one. A faster fix-up (renaming only the flagged nodes instead of regenerating the
  subtree) is the change to make if 67 s feels slow; not built.
- Not run for real (budget): an overview lesson and a failing Apply stage. `tests/test_e2e_v2.py` runs the real
  `generate_lesson` orchestration and lesson job with stand-in stages for both, and a browser check against a dry server
  showed the timeline's "Practice task" row failed while the scenes kept running, the lesson ready, and "Get an apply
  task" writing the task.
- Review fixes (2026-09-26): `GET /api/placements` rows carry `undoable` (the check `undo_placement` makes), and
  Recent additions shows Undo only then, re-reading the list each time it opens. The Theater reads the basics set when
  it opens: checkpoints answered in an earlier viewing count as answered (first answer, as the gate counts), and a
  decided gate is worded as such on the final card; closing it returns the focus to its opener. The tutor's static
  block names colours in lowercase and the prompt asks for them beside the thing's name. Whisper's lesson prompt is
  written as sentences (a title-case title made the E2E question come back in title case). The assignment prompt
  bans reusing the final question, meaningless ratios, `^`/LaTeX in labels and units, and step names as the left side
  of a formula; `learner_solution` and the task panel show a multiple as "2.5x", a ratio bare, and never repeat a unit
  the model wrote. The grader is told that a criterion naming a missing part is not met. The label placer keeps 8 px
  between labels on one row; the legend stays left of the panel or sheet. Tried and reverted (no effect in 2 real
  revise runs): telling revise to re-check each must-fix item; the E2E critique's own fix for c3 kept the guessable stem.

### Phase 3: when the OpenAI key works

**WP7 OpenAI narration check.** Owns nothing permanently; changes go through WP3's files by agreement.
- Narrate the LBO plan with `EDU_TTS=openai`. Pass: `narration.json` voice_wpm 150-170 and tempo >= 0.9;
  per-sentence loudness SD <= 1.5 dB (say: 0.6 dB). Luke listens to 2 beats per-sentence vs the same text
  synthesized per beat. If per-sentence sounds choppy: synthesize whole beats and split at pauses
  (hypothesis design; not built).

### Ownership matrix

| Area | WP0 | WP1 | WP2 | WP3 | WP4 | WP5 | WP6 |
|---|---|---|---|---|---|---|---|
| `db.py`, `store.py`, `server.py`, `config.py`, `api/__init__.py`, `api/library.py`, `api/lessons.py`, `jobs.py` | own | | | | | | jobs.py: Apply import only |
| `llm.py`, `tests/test_ai_llm.py` | own (phase 0) | | | | | `stream_text` + `tests/test_llm_stream.py` (phase 1) | |
| `api/{placements,practice,uploads,tutor}.py` | empty stub | | placements | | practice, uploads | tutor | |
| `library.py`, `placement.py`, prompts locate/generate/links | | | own | | | | |
| `schemas.py`, `pipeline.py`, `narration.py`, `tts.py`, `render/*`, prompts plan/scene/critique/frame_qa/repair, `tests/fixtures/**` (not `uploads/`) | | | | own | | | pipeline.py: assignment stage only |
| `numeric.py`, `ingest.py`, `assignments.py`, prompts assignment/grade_assignment, `tests/fixtures/uploads/**` | | | | | own | | |
| `stt.py`, `tutor.py`, prompt tutor | | | | | | own | |
| `grading.py`, prompt grade (v1, unchanged) | | | | | | | |
| `cli.py`, `pyproject.toml`, `uv.lock` | own | | | | | | cli.py |
| `web/src/api.ts`, `App.tsx`, `main.tsx`, `Timeline*` | own | | | | | | App.tsx |
| `web/src/galaxy/**`, `web/package.json`, `web/package-lock.json` | stub | own | | | | | |
| `web/src/placement/**`, `EmptyState.tsx` | stub | | own | | | | |
| `web/src/node/**`, `web/src/practice/**` | stub | | | | own | | |
| `web/src/theater/**`, `web/src/voice/**` | MicButton stub | | | | | own | |
| `docs/architecture.md` | | | | | | | own |

## Risks and open questions

- **Measured only on small or synthetic samples:** placement (10 eval + 7 held-out + 5 scaffold requests, one
  judge, some prompt rules written knowing the list); STT (synthetic `say` voices + synthetic noise); photo
  grading (computer-drawn "paper" photos, one sips-made HEIC); scale (placement to 4.4k nodes / 125 subjects,
  store and galaxy to ~2k typical, galaxy fps to 11k).
- **Confusable neighbours:** the placement scale test excluded domains overlapping the eval. Hypothesis:
  accuracy drops first when, e.g., a real Chemistry subject competes with Cooking > Food Science.
- **Untested:** OpenAI TTS per sentence (401); intermediate and advanced lesson tiers; the overview render;
  generate under scaffold stubs; empty deepen; Apply specs for non-quantitative concepts; the widened galaxy
  search; fullscreen tutor card; Safari recording (support was probed, not recorded); STT latency while Manim
  renders (hypothesis: small impact, MLX on GPU vs Manim on CPU); 120 Hz headed fps; two-tab position races;
  lessons planned from the v2 context (no node goals) and tailored to a stated personal context; the
  assignment stage's effect on lesson time; grading of source-code uploads.
- **Open questions for Luke (not built):** (1) a tutor for Apply/Project tasks: when stuck on a task the
  learner can dictate, read hints and read Claude's feedback, but cannot ask a spoken question the way they
  can in a lesson; adding it means a task-scoped variant of `/ask` that must not give the answer away.
  (2) Apply/Project for overview nodes (areas with children): v2 offers them only after a concept lesson.
- **Deferred with a trigger:** the fisheye library view (decision 24) once the library passes ~4k nodes or
  locate quota matters.
- **Inferred learner context:** from "Bambu X1C calibration" Claude stored "owns a Bambu Lab X1 Carbon", which
  the learner never said; later branches inherited it. The card shows stored context and it is editable.
- **Generated facts can be stale or wrong:** placement runs without web; the tax memo spec used 2026 brackets
  from model memory. Hypothesis: enable `web=True` for the assignment stage in tax/law/product domains.
  Candidate code check (not built): reject a task or hint that states a value within tolerance of an
  expected field (the LBO title said "2.5x+").
- **Safeguard refusals:** prompts that ask for step-by-step working were refused (blind check). Grading and
  tutor refusals surface as 502 "try again" with an ERROR log.
- **Latency floor:** every `claude -p` call has 2.4-3.2 s of overhead; streaming hides some of it for the tutor.
  Going lower would need a non-CLI path, which conflicts with using the subscription only.
- **Quota:** a placement is about $0.18 list, a tutor question $0.06-0.075, a photo grading $0.12-0.14, a
  lesson dominated by codegen (23k-43k output tokens per scene). Max-plan rate limits were not measured.
- **Deleting a subtree** hard-deletes its attempts and results; the node panel confirms with `rollup.total`.
- **Accounts later:** every table carries `user_id` and every store function takes it; Postgres port notes:
  drop STRICT, `LEAST/GREATEST` for the pair index, `IS NOT DISTINCT FROM`, `ON CONFLICT DO NOTHING`, identity
  columns, jsonb, timestamptz, row-level security on `user_id`; upload blobs to object storage under the same
  ids; `/media` needs an owner check. The harder problem: generation runs `claude -p` on the learner's own Max
  subscription, which cannot serve other accounts.
- **Cleanup on this machine:** the voice track left a Safari tab "ed-u voice probe (safe to close)", 5.8 GB of
  test models in `voice/hf` and ~1.9 GB of test venvs; the lesson track left `lesson/tmp_testdata`.

## Evidence index

All under `/private/tmp/claude-501/-Users-luke-Atlas-Projects-ed-u/a75e8904-63bc-4245-9a14-7ac0ff0fd8b8/scratchpad/v2/`.

| Track | Prototype and outputs | Re-run on 2026-09-25 |
|---|---|---|
| data-model | `schema.sql`, `model.py`, `test_model.py` (10 tests), `synth.py`, `bench.py`, `bench_2000*.json` | 10 passed |
| synthesis | `synthesis/schema.sql`, `model.py` (deltas), `test_synthesis.py` (5 tests), `umbrella-layout.ts` | 15 passed; 2 mutations caught; umbrella/depth runs as quoted |
| placement | `lib.py`, `place.py`, `linkpass.py`, `prompts/`, `expected.json`, `runs/`, `selftest.py`, `data/llm_calls.jsonl` (151 calls) | selftest ok |
| galaxy | `src/{layout,scene,paint}.ts`, `src/renderers/canvas.ts`, `bench/*`, `results/*.json`, `shots/*.png` | `layout-bench.ts` 0 displacement, 0 overlaps |
| assignments | `proto/edu_assign/*`, `proto/tests` (49), `patch/edu_llm_attachments.patch`, `trials/`, `fixtures/` | 49 passed |
| voice | `tutor.py`, `e2e.py`, `stream_probe.py`, `bench_stt.py`, `results/`, `shots/`, `web/demo.html` | not re-run by the synthesis; review read `results/stt_summary.json`, `e2e_*.json`, `stream_q*.json` (numbers as quoted) |
| lesson | `src/edu` (v2), `orig/edu` (v1 snapshot), `diffs/*.diff` (1,598 lines), `data/lessons/{lbo,maillard,pe_overview}`, `exp/*` | not re-run (render + calls); review read `scenes.log`, both `s3/qa.json` (nice-to-have issues only), `lbo/audio/narration.json` (voice 161.5 wpm, 144.1 wpm with pauses) |

Review re-runs (2026-09-25, no Claude calls): `pytest synthesis` 15 passed; assignments `proto/tests` 49 passed
(needs `PYTHONPATH=<repo>/src:.` and the track's `.venv`); `placement/analyze.py` reproduces the accuracy
table (9/10 raw at 201, ~1.8k and ~4.4k nodes, full and fisheye); `node galaxy/bench/grown-vs-fresh.ts`
reproduces 54,235 vs 88,336 link length, 5,978k vs 11,160k area, 670 of 671 moved (mean 1,513).

## Review notes

A skeptical review on 2026-09-25 checked this document against the user's request and the track outputs.
What changed and why:

1. **Added "What the learner asked for, and where it is".** Every request maps to a section. Three gaps are
   stated there rather than hidden: no Apply/Project for overview nodes, no tutor Q&A inside a task, and
   OpenAI narration is still unmeasured.
2. **Cut: fisheye library view, `expand_ids` and rounds (decision 24).** Evidence: the full outline at 4,353
   nodes (~62k tokens) gave the same accuracy as fisheye (9/10 raw), with median locate 10.6 s vs 9.4 s. The
   only saving is quota ($0.48-0.52 vs $0.17-0.20 list per locate). The "~30k-token ceiling" was a cost
   choice, not a measured limit.
3. **Cut: the per-lesson tier override** (`{tier?}` and a tier picker). Nobody asked for it; the tier still
   comes from difficulty. **Cut: the tutor's "Listen" chip** (spoken replies were never requested). **Cut:
   WP7's optional OpenAI embeddings** (nobody asked; BM25 beat local embeddings on anchor recall, 13/13 vs 12/13).
4. **Corrected claims.**
   - Uploads are typed by magic bytes except plain text, which goes by suffix (`ingest.py:61`).
   - Grading latencies are uncontended call times; the trial's wall times were 15.0-61.8 s.
   - "All three new Python dependencies" was really two new ones plus two declared explicitly.
   - OpenAI STT is rejected on local's measured numbers, not because of the 401.
   - The 5 m-TTL HTTP 400 has no saved log, so WP0 re-verifies it.
   - "~0 s added by the assignment stage" is marked as a hypothesis.
   - The lesson evidence used a context with `learning_goals` and no personal context, so v2's context is a
     hypothesis that WP3 and WP6 test.
5. **Specified what builders would have collided on.**
   - Props for every web slot (Composer, NodePanel, Theater, and a new shared `MicButton` that each owner
     places in its own text boxes, so WP6 no longer edits WP2's and WP4's files).
   - `onEvent` for SSE fan-out; per-WP `web/src/<area>/api.ts`; router stubs registered by WP0.
   - `config.py` moved to WP0 (it had been WP3's, while WP0, WP4 and WP5 all needed settings).
   - The tier default and `lesson_context` `tier`/`request` moved to WP0.
   - `tests/fixtures/**` vs `uploads/`, `test_ai_llm.py`, `conftest_render.py` and the other theater files
     now have owners.
   - Replaced the nonexistent `test_core_schemas_db.py` with `test_core_db.py`.
6. **Specified missing behaviour.**
   - Apply/Project need a ready concept lesson (the spec is generated from its plan); `/practice` returns 409
     otherwise, based on the lesson's kind rather than current children.
   - A failing Apply/Project attempt writes no `set_results` row.
   - `jobs.cancel` covers "pick another place while generating".
   - `located`/`linked` are events only.
   - The card's buttons differ between auto-commit and awaiting.
   - Near-zoom cards and the legend use v2 stages.
   - Source files are accepted as text. Audio, video and 3D models are rejected, and the rejection says what
     to upload instead.
7. **Build order: preserve the inputs first.** Every prototype, fixture and diff the WPs reuse sits in the
   session-scoped `/private/tmp` scratchpad (~75 MB plus the 97 MB delaunay1 fixture). Copying them into
   the project is now the first step.
8. **Checked and left as is:**
   - the umbrella action (it is what makes "the right layer" work when a broader topic arrives);
   - hints and solution reveal;
   - `users`/`user_id` (asked for as design-for-later);
   - Cmd-K and the aria-live list (they replace v1's DOM accessibility);
   - hands-free tap (already prototyped).

   Numbers re-checked against the track files and correct as quoted: locate/generate timings, placement
   accuracy and stability, galaxy fps/layout/insert/grown-vs-fresh, STT WER/jargon/latency, tutor
   streaming and cache reads, store bench, 36-45 nodes per seeded subject, written grading median 8.2 s /
   max 12.6 s over 34 calls, and the 15 and 49 prototype tests.
