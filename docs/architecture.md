# ed-u architecture

ed-u runs on this laptop. It is a **personal encyclopedia**, drawn as one zoomable **galaxy**: every subject the
learner has added (cooking, private equity, 3D printing, taxes, ...) is a cluster of stars in a single map. The
learner types or says what they want to learn, often with personal context ("I'm learning 3D printing, I have a
Bambu printer"). Claude looks at the whole library, decides where the topic belongs and how it connects to what is
already there, and writes a new branch that spawns into the galaxy. Every node can become a 3Blue1Brown-style
lesson: Claude writes the plan and the Manim code, Manim renders it, TTS narrates it one sentence at a time, and the
player stops at checkpoints. After the lesson, practice escalates from checks to an applied problem to a real
project the learner does and submits (numbers, text, a spreadsheet, a PDF, a photo), which Claude grades. While
watching, the learner can hold a key and ask a question out loud.

ed-u is not a Q&A tool. A one-off question goes to Claude or ChatGPT; ed-u is where understanding accumulates.

This is the architecture as built. The design record, with the measurements behind each choice, the build plan
and each work package's as-built notes, is `docs/v2/architecture-v2.md` (and the track prototypes beside it).

## Why a tree (and what the links are for)

- Musk, r/IAmA, 2015-01-05:
  > view knowledge as sort of a semantic tree -- make sure you understand the fundamental principles,
  > ie the trunk and big branches, before you get into the leaves/details or there is nothing for
  > them to hang on to

  (<https://www.reddit.com/r/IAmA/comments/2rgsan/i_am_elon_musk_ceocto_of_a_rocket_company_ama/cnfre0a/>)
- George Hotz, "what is programming? (noob lessons!)", 2020-07-31, 52:42
  (<https://www.youtube.com/watch?v=N2bXEUSAiTI&t=3162s>): "whenever you learn new information it fits into
  the tree"; "if you have some nodes nearby you can kind of interpolate to it".

So:
- **The source of truth is a containment tree** (a forest): domain > area > sub-area > concept > deeper. A node's
  parent is what it is *part of*, not what it needs. Top-level nodes are subjects; the galaxy draws a virtual core
  they orbit.
- **Soft links carry everything else.** `builds_on` (directed, acyclic: "src builds on dst") keeps
  multi-prerequisite expressiveness (the chain rule builds on derivatives *and* composition); `related` connects
  across subjects (wine pairing to acid balance in cooking). Links are suggestions. **Nothing is locked.**
- **Lessons interpolate from nearby nodes.** The lesson context carries the path to the root, what the node builds
  on (marked learned or not), its siblings, its children and the learner's own context.
- **A new subject starts at 3 levels** (root, areas, sub-areas; 36-45 nodes in the measured runs). Deeper levels
  are generated when the learner expands a node.

## Runtime pieces

```
web/ (Vite 8 + React 19 + Canvas2D galaxy + d3-quadtree + KaTeX)  --HTTP/SSE-->  edu.server (FastAPI, 127.0.0.1)
   mic: getUserMedia + MediaRecorder (webm/opus or mp4/AAC)                       |  routers: edu.api.*
                                                                                    |
      edu.jobs (in-process asyncio jobs; slots: lesson 2, structure 1, links 1, practice 1; one SSE event bus)
          |                         |                                   |
  edu.placement               edu.pipeline                        edu.assignments
  (edu.library view, BM25,    plan -> critique -> revise ->       (spec generate + validate + blind check;
   locate -> generate ->      [tts per sentence | Apply task]     grade: code numbers + one Claude call)
   validate -> apply ops;     -> scenes [codegen, static check,        |
   then the link pass)        probe, render, frame QA] -> assemble  edu.ingest (sniff + normalize in sandbox-exec)
          |                         |           |        |
       edu.store (SQLite)     edu.llm (claude -p)  edu.narration/edu.tts   edu.render (manim 0.21.0 in sandbox-exec)
                                    |
       edu.tutor (lesson moment + frames) -- edu.llm.stream_text        edu.stt (mlx-whisper small.en, local GPU)
```

- **LLM access.** `claude -p` against the learner's Claude Max login, with `ANTHROPIC_API_KEY` and
  `ANTHROPIC_AUTH_TOKEN` removed from the child environment; model `claude-opus-5-5`, `--safe-mode`,
  `--no-session-persistence`, an empty temp cwd, `--json-schema` for structured output. Never the paid API.
- **TTS.** OpenAI `gpt-4o-mini-tts-2025-12-15` (voice `cedar`), synthesized per sentence, then paced and joined by
  `edu.narration`. `EDU_TTS=say` selects macOS `say -r 110` (`EDU_TTS_SAY_RATE`); it is an explicit setting, never
  an automatic fallback. Every v2 measurement used `say` (the OpenAI key returned HTTP 401), so the OpenAI path is
  unmeasured.
- **STT.** Local `mlx-whisper` (`mlx-community/whisper-small.en-mlx`, `EDU_STT_MODEL`) on the Mac's GPU. Audio
  never leaves the Mac and is never stored.
- **Rendering.** Model-written Python can reach `subprocess` and the filesystem through `from manim import *`, so
  the AST check is only an early rejection; `sandbox-exec` is the boundary.
- **Storage.** SQLite (stdlib `sqlite3`, WAL, `STRICT` tables, `foreign_keys=ON`, `busy_timeout=5000`) plus files
  under `data/` (`EDU_DATA`). Every activity row carries `user_id`; until accounts exist there is one user (id 1).

## Data directory

```
data/edu.sqlite                      PRAGMA user_version = 2; a v1 file (user_version 0 with an edges table) is refused
data/jobs.lock                       flock held by the one process that runs jobs (edu serve, edu topic, edu lesson)
data/llm_calls.jsonl                 one line per claude -p call: label, lesson_id, effort, web, images, attachments,
                                     stream, duration, list-price cost, tokens, ok, error kind
data/tts_cache/<hash>.wav            per-sentence narration cache, keyed by provider settings + say rate + text
data/lessons/<lesson_id>/
  context.json                       edu.store.lesson_context (below)
  plan.json                          LessonPlan after critique/revision (plan.draft.json, critique.json kept)
  audio/sentences/<beat>_<k>.wav     one wav per sentence as synthesized (mono)
  audio/<beat_id>.wav                the beat: trimmed sentences joined with 350 ms pauses + a 600 ms tail (stereo)
  audio/narration.json               {stats:{voice_wpm, tempo, ...}, beats:{<beat>:{duration, sentences:[{start,end,text}]}}}
  scenes/<scene_id>/                 edscene.py, beats.json (+ sentences), scene.py and scene.v<N>.py, attempts.json,
                                     probe.json, render.mp4, timings.json, frames/, qa.json, padded.mp4
  assignment.apply.json              concept lessons only: the validated Apply task (+ .draft, .problems, .blind)
  lesson.mp4, captions.vtt           captions: one cue per sentence, or per clause chunk of a long one
  answer_key.json, manifest.json     the manifest is what the player gets (no answer keys)
data/practice/<set_id>/spec.json     Apply/Project tasks written on request (+ .draft, .problems, .blind)
data/uploads/<upload_id>/
  orig                               mode 0600, never served, never opened outside the sandboxed worker
  normalized.<jpg|png|pdf|txt>       what the grader sees
  ingest.json                        {kind, display name, sha256, bytes, pages?, warnings}
```

Tutor frames go to a temp dir per question and are deleted after the call; recordings are decoded from a temp file
that is deleted before the transcript returns.

## Store (`edu.db`, `edu.store`)

`edu.db` holds the schema, `connect()` and `LOCAL_USER`; `edu.store` holds every query. `NotFound` maps to 404 and
`Conflict` to 409. Tables (all `STRICT`):

| Table | What |
|---|---|
| `users` | one row until accounts exist |
| `placements` | one "add a topic" (kind `topic`) or expand click (kind `expand`): the learner's text, status (`locating, awaiting_choice, generating, applied, failed, cancelled, undone`), the decision JSON, the ops as applied (undo replays them backwards), focus node, error |
| `nodes` | the forest: `parent_id`, `ord`, title, summary, `difficulty` 1-4, `learner_context` (inherited by the subtree), `expandable`, galaxy `x, y, hue`, `placement_id`; ids never reused; FK cascade on the parent |
| `links` | `builds_on` or `related`, a one-line `why`, `placement_id`; one link per unordered pair |
| `lessons` | `kind` overview/concept and `tier` basics/intermediate/advanced fixed at creation, status, stage, error |
| `practice_sets` | rung `basics` (a lesson's checks + final; has `lesson_id`), `advanced` (Apply), `assignment` (Project) |
| `practice_items` | `c1..`/`final` for a lesson (prediction, mcq, written), `task` for an assignment; `prompt` is what the learner sees, `answer_key` is never served whole |
| `uploads` | kind image/pdf/spreadsheet/text, mime of the normalized file, bytes and sha256 of the original, display name |
| `attempts` | every answer kept: answer JSON, meta `{rewatched, via, assisted, hints_seen}`, status grading/graded/failed, score, passed, grade |
| `set_results` | a set's decided result per user |
| `reveals` | hints and solutions opened on an assignment item |
| `tutor_qa` | one question during a lesson and its answer (lesson time, transcript, via, see_beat) |

Every foreign-key child column whose parent gets deleted leads an index (a 205-node subject delete: 34.1 ms with
table scans, 6.5 ms re-keyed). `users`, `placements` and `uploads` are never deleted.

Semantics:
- **Derived, never stored:** depth, "has children", a node's stage, rollups.
- **Stage** per (user, node): `new`; `started` (the node has a lesson or practice set); `learned` (a basics set
  passed); `practiced` (an advanced set passed); `mastered` (an assignment set passed). Overview nodes stop at
  `learned`: they get no Apply or Project.
- **Rollup** per node, over its subtree including itself: `{total, started, learned, practiced, mastered}`, each
  counting nodes at that stage or higher; one post-order pass inside `snapshot` (1.94 ms at 2,004 nodes).
- **Link rules** (`add_link`): endpoints owned by the user; never between a node and its ancestor or descendant;
  one per unordered pair; `builds_on` stays acyclic (recursive CTE).
- **Positions are insert-only** (`place_positions`, `COALESCE(x, :x)`). A move (`PATCH parent_id`, an umbrella, an
  undo of a move) clears the moved subtree's `x, y` in the same transaction, and the client places it again.
- **`apply_ops`** runs a placement's ops in one transaction: `create` (key, parent id or key, title, summary,
  difficulty, learner_context), `move` (id, to), `link` (src, dst, kind, why). A bad create or move aborts it all; a
  bad link is skipped and reported in `rejected`. It stores `create{id}`, `move{id, from, from_ord, to}`,
  `link{id}`.
- **`undo_placement`** moves adopted subjects back (parent and sibling `ord`) before deleting created nodes (the
  other order would cascade into them), deletes the placement's links and sets `undone`. 409 once a node it would
  delete has a lesson or practice set or was not created by it, or once an adopted subject moved since.
- **Deleting a node** deletes its subtree (cascade through links, lessons, sets, items, attempts, results, reveals,
  tutor_qa); 409 while a lesson in it is queued or running. Lesson and upload files stay on disk.
- **Basics gate** (decided once, after the first graded final): first-attempt accuracy on the mcq checks >= 0.75,
  unanswered counted wrong (no checks: the final alone), and the final's grade passed. A retake is a new lesson,
  so a new set.
- **Apply/Project gate:** the first graded, passing attempt that is not `assisted` passes the set. `assisted` is set
  at submission when a `solution` reveal exists for that item; hints do not assist. A failing attempt writes no
  result, so it never blocks a later pass.
- **Startup** (`fail_interrupted`): lessons queued/running -> failed (resumable); placements locating/generating
  -> failed; attempts grading -> failed ("interrupted"). `awaiting_choice` placements hold no job and stay.

### `context.json` (`store.lesson_context`)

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

`request` is the text of the nearest placement on the path up whose text is not empty, so nodes added by a plain
expand carry the request that created their branch. Kind: a node with children gets an `overview`, a leaf a
`concept`. Tier from difficulty: 1-2 basics, 3 intermediate, 4 advanced.

## Placement (`edu.library`, `edu.placement`)

`edu.library` is an in-memory view of one learner's library for prompts: the full outline, title normalization,
BM25, `check_tree`. Every Claude call goes through `edu.llm.structured` with `web=False`, `interactive=True`.

1. **Lexical pre-pass (code).** BM25 over title (x3) + ancestor path + summary, and an order-insensitive
   normalized-title key (casefold, light stemming, stopwords such as basics/intro/fundamentals/essentials/"in
   depth"; a word is dropped when it or its stem is listed), so "Private equity basics" == "Private Equity". The
   top 8 matches plus exact normalized matches go into the prompt as hints (4.9 ms at 412 nodes, 52.5 ms at 4,120).
2. **Library view.** The full indented outline, one `nID Title` per line; subjects carry their summary and stored
   learner context. Measured correct up to 4,353 nodes (~62k tokens).
3. **LOCATE** (effort medium, 5-8 s): `Locate{rationale, topic_title, personal_context, action, anchor_id,
   umbrella_child_ids, scaffold[<=2], related_ids[<=8], alternatives[<=3]{action, anchor_id, why_not},
   confidence}`. Actions: `new_subject` (optionally under 1-2 scaffold ancestors, which code creates), `attach` (a
   new branch under the anchor), `deepen` (more levels under the existing node), `exists` (fly there), `umbrella`
   (a new node the listed siblings move under). Rules (`prompts/locate.md`): parenthood follows membership and
   similarity only earns a link; the deepest correct parent but never a broad topic under a narrow one; the
   learner's framing and stored context break ties; reuse beats duplication.
4. **Code checks and policies.** Ids exist, umbrella children share a parent, depth fits (levels 0-7). `exists`
   becomes `deepen` when the node has fewer than 2 levels beneath it. A personal context already stored on an
   ancestor is dropped. Invalid output gets one fix-up call.
5. **Gate.** `umbrella` always waits (`awaiting_choice`); so does confidence < 0.7, with the alternatives.
   Otherwise generation starts at once and the card keeps offering the alternatives and Undo. A waiting placement
   holds no job.
6. **GENERATE** (effort medium, 35-40 s): `Subtree{nodes:[{key, parent, title, summary, difficulty}], links:[...]}`
   (`prompts/generate.md`). New branches have 3 levels; a deepen adds at most 2 (an empty deepen is allowed and sets
   `expandable = 0`). Content follows the inherited learner context; titles are unique library wide; a child never
   restates its parent.
7. **Validate into ops (code).** Keys, parent rules per action, branch and absolute depth, library-wide normalized
   duplicates (which also catches a child named after its parent plus filler words, "Wine Essentials" under
   "Wine"), link endpoints (one end new, never ancestor-descendant, `builds_on` acyclic). Failures get one fix-up
   call (effort low, ~22 s); if that fails, a deterministic repair drops bad links and qualifies duplicate titles,
   logged at ERROR. Size bands outside the targets are logged as WARNING. The personal context is stored on each new
   node that hangs from an existing node.
8. **Apply** with `store.apply_ops`, then `applied`. The branch job ends here, so clients refetch and spawn it.
9. **Cross-link pass**, a second job in the `links` slot (effort low, ~4.5 s): candidates are the BM25 top 4 per new
   node from *other* subjects (40 at most); `prompts/links.md` returns 0-8 links with a `why`, stored under the same
   placement id (Undo removes them; Undo also cancels a pass still running). No candidates, no call. A failed pass
   keeps the branch (ERROR log, `linked` event saying so); one cut off by a shutdown is logged at ERROR.

**Expand** (`POST /api/nodes/{id}/expand {text?}`) is a placement of kind `expand`: GENERATE as `deepen` under the
node (the text is the angle), then steps 7-9. It auto-commits; a second click joins the running expand.

Measured (real calls, seed library of 201 nodes): Wine -> new subject, "LBO modeling in depth" -> deepen at the LBO
model, "Kitchen chemistry" -> exists made deepen by the depth policy, Finance -> umbrella adopting Private Equity.
An auto-committed placement applies in 34-47 s without a generate fix-up (the spoken 3D printing request on an empty
library: locate 7.3 s, generate 39.5 s, applied 47.1 s after Add, 44 nodes), and about 67 s with one (Wine on the
201-node seed library: locate 7.7 s, generate 36.7 s, fix-up 22.2 s for "Wine Basics" under "Wine", links 4.5 s).

**Card and galaxy flow.** `locating`: the card shows "Finding a place" and the camera eases out to the library.
`located` (~8 s): the camera flies to the anchor, a ghost star with a dashed edge stands where the branch will land,
and the card shows the path, a one-line rationale and the personal context (editable). Waiting placements offer
**Put it here / Other places / Cancel**; auto-commits offer **Other places / Cancel** while generating. An umbrella
lists the subjects that would move (checked) and related top-level subjects that would not (unchecked). `applied`:
the refetch spawns the branch from the anchor; **Undo** stays on the card and in Recent additions (a row offers it
only while the server would accept it: `undoable` in `GET /api/placements`, re-read each time the list opens, is false
once a node the placement created has a lesson or practice, or later work hangs off it). `linked`:
cross-subject links fade in. `exists` flies to the node and pulses it, with **Open** and **Go deeper anyway**.
Picking another place while generating cancels and regenerates there; after `applied`, "Other places" undoes the
branch first. `located` and `linked` are events only: the stored status stays `generating`/`applied`.

## Galaxy (`web/src/galaxy/`)

A custom Canvas2D renderer (`CanvasGalaxy.ts`, an imperative class mounted by `GalaxyView.tsx`) fed by a link-aware
balloon layout with stable incremental insertion (`layout.ts`, pure TS) and the placement loop's pure core
(`place.ts`). Positions are computed in the client, stored on the server, and never recomputed.

- **Layout.** Galaxy depth = store depth + 1 (depth 0 is the virtual core, id 0). Per depth: collision radius
  `RAD = [34, 22, 11, 7, 4.5, 3.5]`, leaf disk `[60, 40, 26, 17, 10, 8]`, minimum child ring
  `[520, 150, 62, 34, 22, 18]`, spread `[2pi, 2pi, 1.3pi, 1.15pi, pi, pi]`; 46 units between subjects. Children sit
  on the smallest ring that fits their disks (balloon drawing); siblings are ordered toward their links (closed-form
  rotation, exhaustive for <= 5 children, else swap hill climbing), which shortens total cross-link length by 52%
  (library) and 39% (2k set).
- **Insert.** Existing positions never change. A new subtree is laid out locally and placed rigidly at the cheapest
  free candidate (parent ring x {1..3.2}, fan +-0.25 rad; subjects on a polar grid around the core), clearing every
  node by r_a + r_b + 6 (+46 across subjects, d3-quadtree). If nothing is free the radius grows x1.25 per step up to
  a reach where every candidate clears, so it always ends. No automatic relayout and no "tidy up".
- **Hue.** Set once per subject and sent with its position: the first layout steps through 8 hues with stride 3; a
  later subject takes the unused hue farthest from its 3 nearest galaxies (8 base + 4 pale). An umbrella takes the
  hue of its largest adopted subject. Yellow is reserved for selection and hover.
- **Client placement loop.** On load, stream open and every graph refetch: place nodes with no position (parents
  first), frame them (700 ms), spawn them from the nearest placed ancestor (900 ms + 160 ms per level), then
  `POST /api/layout` and adopt the returned rows (insert-only per row, so a second tab adopts the first tab's
  placement). A position this tab sent is trusted only while its POST is in flight; afterwards the graph is the
  truth, so a subtree moved since is placed again.
- **Rendering and semantic zoom.** The look is docs/design.md (Vangelis palette, mono labels, Geist prose); at
  near zoom topic cards carry a stage glyph. Labels fade in by level; a greedy placer on a 96 px grid prevents overlaps, keeps 8 px
  between labels side by side, and keeps labels clear of the legend, the node panel and the ghost. The legend's
  width is limited to the canvas left of the panel or task sheet (it wraps on a narrow canvas). Links aggregate into one arc per subject pair when far,
  single arcs or 56 px stubs when near. Star brightness by stage (new 0.42 ... mastered 1.0 with a halo); the core,
  subjects and areas stay bright.
- **Interaction.** Hover lights the path to the core and the node's links; click selects and opens the node panel,
  and the camera keeps the selected node clear of the panel (or of the wider task sheet). **Cmd-K** searches titles
  (ignored while the Theater is open); an off-screen list of labelled nodes and an `aria-live` line announcing
  inserts are the keyboard and screen-reader path.
- Measured (M3 Max, headless Chrome 1440x900 DPR 2, 1,992 nodes): 60 fps with 0 frames over 20 ms, 1.35-2.55 ms main
  thread per frame at 1x; `layoutAll` 13.3 ms; 0 displacement and 0 overlaps across the random and adversarial
  insert suites.

## Web app wiring (`web/src/App.tsx`)

`App.tsx` owns the graph and mounts the slots; features talk through shared types in `web/src/api.ts`
(`Focus`, `Ghost`, `BusEvent`, `onEvent`) and their own `web/src/<area>/api.ts`.

```ts
GalaxyView(p: { graph; selectedId; onSelect(id | null); focus: Focus | null; ghost: Ghost | null; rightPad: number })
Composer(p: { graph; onGhost(g: Ghost | null); onFocus(f: Focus); onSelect(id) })   // top bar, card, Recent additions
NodePanel(p: { nodeId; graph; onSelect(id | null); onFocus(f); onOpenLesson(lessonId);
               onTaskOpen(open: boolean); onDeleted() })                         // 420 px panel / 760 px task sheet
Theater(p: { lessonId; onClose() })
MicButton(p: { onText(text); lessonId?; disabled? })                               // placed by each owner
```

The graph is refetched (whole snapshot, 150 ms debounce) when the event stream opens, when a job ends (`done` or
`error`; a placement's cross-links arrive with its link-pass job's end), on placement `undone` (Undo, and "Other
places" after a branch was added, run no job), on a graded `attempt` (an Apply or Project pass moves the node's
stage), after a node delete, and when the Theater closes. `rightPad` is 420 with the node panel open and 760 while its Apply/Project
sheet is open.

## Lessons (`edu.pipeline`, `edu.narration`, `edu.render`)

Plan -> critique -> revise -> TTS -> per-scene codegen/static check/probe/repair/render/frame QA -> assemble, plus
the Apply task for a concept lesson. Every stage skips when its outputs exist, so a retried job resumes where it
stopped.

- **Kind and tier.** `concept`: 5-8 min, 3-5 scenes, 650-1050 words, one running example, a prediction checkpoint
  plus 2-3 checks, a final question. `overview`: 2-4 min, 2-3 scenes, 280-520 words, maps the child topics without
  teaching their mechanisms, 1-2 checks. Tiers: basics (every term defined, <= 4 new terms, round numbers, one
  mechanism), intermediate (the field's vocabulary, a simple quantitative model and a case where the simple rule
  changes the answer), advanced (tradeoffs, limits, verified real cases). Rules that vary by place or year name the
  jurisdiction and year; lessons never give personal advice.
- **Planner context** (`_context_text`): kind with its length targets, tier, difficulty, path, summary, learner
  context (nearest first), the request text, builds-on marked LEARNED at stage learned or above, children (overview
  only), siblings ("their own lessons; do not teach them here").
- **Prompts** (`plan.md`, `critique.md`, `scene.md`) carry the script rules adopted from the script-quality study:
  who is listening, stakes, one question held open per scene, one running example with analogies kept local, the
  naive guess failing on screen, show then name, about 2 spoken numbers per 100 words with exact values on screen,
  true or clearly hypothetical stories; and the voice guide from the teacher study (`docs/v2/teachers/REPORT.md`):
  sentences as long as their thought with clauses joined by relation words, few and real questions, a narrator
  "I", topic titles only as on-screen labels, overviews as a chain of questions. The critique flags staccato runs,
  formulaic questions, spoken titles and a stretched metaphor as must-fix.
- **Sentences.** The plan emits `Beat.sentences`, one sentence per entry (a period after a single letter or a
  title does not end a sentence), at most 40 words each (a TTS ceiling, not a style limit), 8-60 words per beat.
  From 25 sentences on, `validate_plan` also requires variety: sentence-length SD >= 6 words and p90 >= 20 (the
  pre-guide plans measured SD 2.3-3.3 and p90 13-14; 3Blue1Brown and Feynman stay above SD 10 and p90 32 in every
  50-sentence window). Problems get one fix-up call. `Beat.narration` joins them.
- **Visual vocabulary.** Every beat names a `diagram` (flow, cycle, cause_effect, timeline, money_flow, stack,
  waterfall, chart, table, schematic, scale, map, math). `edscene` has helpers returning named `VGroup`s:
  `label_box`, `flow`, `timeline`, `stack_bar`, `waterfall`, `bars` (negative values hang below the zero line),
  `table`, `arrow_label`, `callout`. Numbers are data: heights are computed from values.
- **Narration** (`narration.narrate`): synthesize each sentence (6 at a time, cached by text), trim edge silence
  (-45 dB, keep 30 ms), measure the spoken rate over the lesson; above 165 wpm slow every sentence by one shared
  pitch-preserving `atempo` factor, never below 0.8 (ERROR log if that is not enough); join with 350 ms between
  sentences and 600 ms after a beat. Beat wavs are stereo (manim muxes stereo AAC; a mono track played 3 dB quieter).
- **Scenes.** The brief lists each beat's sentences with their times and the diagram kind; `EdScene.sentence(n)`
  waits for sentence n's first word and returns the time to the next one. Codegen effort high; after a codegen at
  most 4 repairs, stopping early when the last 3 failures share a category; frame QA (vision, effort medium) gets one
  repair round and reverts to the pre-QA render if that fails (ERROR log). A scene that still fails fails the
  lesson with the reason stored.
- **Apply task** (the `assignment` stage, concept lessons only): starts once the plan is final and runs alongside
  TTS and the scenes; `edu.assignments.make_spec` writes `assignment.apply.json`. Its failure does not fail the
  lesson: ERROR log, an `assignment` error event (the timeline shows the row failed and keeps going), and the node
  panel's "Get an apply task" writes it through the practice route. A lesson that fails or is cancelled cancels it.
  The lessons row mirrors the lesson's own stage, never `assignment`.
- **Assemble.** Pad each scene's audio to its video, concatenate (video copied, audio re-encoded once so nothing
  drifts), caption cues from each sentence's first word to the next cue (`media.sentence_cues`: a sentence over 100
  characters is split at , ; : then before and/but/because/which/so/when/if, else the middle word, into cues of at
  most 100 characters; the cues share the sentence's span by characters, and each start moves to the end of the
  nearest >= 120 ms pause in the beat wav if that pause lies within 0.4 s of it), checkpoint times from the
  rendered beat ends, options shuffled deterministically per checkpoint with the key kept in shown order.
- **On success** the lesson job imports the Apply set (if `assignment.apply.json` exists) and then the basics set,
  which marks the lesson ready, so a reader that sees the lesson ready also sees its Apply set; the job result is
  `{lesson_id, set_ids: [basics, apply?]}`. A resumed lesson keeps an Apply task it wrote before failing. Not
  handled: if the basics import itself fails after the Apply set was committed, a resume imports a second Apply
  set (the two imports are separate transactions).
- Measured (`say -r 110`): 143-147 wpm including pauses; caption onsets -4 to +34 ms from speech onset. Concept
  lessons took 18.6 min / 14 calls (5 scenes) and 24 min / 19 calls (4 scenes, 5.6 min of video, "First Layer and
  Bed Adhesion" in the end-to-end run). In that run the Apply task (generate 57 s, then a blind check that waited
  about 4.5 min for a background slot behind scene codegen) was written 8 min before the scenes finished, so it added
  no time to the lesson.

Render sandbox (`edu.render`): the profile is rendered from `sandbox.sb` and passed inline; no network; writes only
inside the scene dir and the system temp dir; `~/.ssh`, `~/.config`, `~/.aws` and `.env` files unreadable; exec only
the venv python and the TeX tree; an explicit environment with no API keys; its own process group, killed with every
descendant on exit or timeout (`60 + 3 x expected duration` s). The static check allows only `from edscene import *`,
`numpy` and `math`, bans dunders and file/process APIs by name, and requires exactly one `EdScene` subclass using
`self.beat("<id>")` in beat order.

## Practice ladder, assignments and grading (`edu.assignments`, `edu.numeric`, `edu.ingest`)

| Rung (set) | What | Graded by | Offered on |
|---|---|---|---|
| basics: Check | in-lesson checkpoints | code, instant | every lesson |
| basics: Explain | the lesson's final open question, typed or dictated | `edu.grading`, ~8 s | every lesson |
| advanced: Apply | a worked problem with concrete data: numbers in fields, a short justification, optional files | code for numbers + one Claude call | nodes with a ready concept lesson (written with the lesson) |
| assignment: Project | something real in the learner's own context: photos, PDF, xlsx, docx, text or source files, numbers | same, 15-37 s | nodes with a ready concept lesson, on request |

No rung is locked; the node panel suggests the order. Every free-text answer box carries the `MicButton`.

- **AssignmentSpec:** title, level (apply|project), task (markdown/LaTeX), why_it_matters, estimated_minutes,
  materials, `data[]{name, label, value, unit}`, `steps[]{name, label, expr, unit}`, `numeric_fields[]{id, label,
  unit, expected_expr, rel_tol, abs_tol, weight, critical}`, provided_files, text_prompt/text_required,
  `uploads[]{id, label, kinds, required, max_files}`, `rubric[]{id, kind required|misconception, description,
  evidence text|upload|any, weight, critical}`, reference_solution, hints.
- **The model does no arithmetic in the answer key.** Steps are expressions evaluated by code (a whitelisting AST
  evaluator: `abs min max round sqrt exp ln log10 irr npv`); expected values are code-computed.
- **Prompt rules** beyond the level and the learner's context: do not reuse the lesson's final question (its
  scenario, facts or wrong advice) in any part of the task; ask only for quantities that mean something (never a
  ratio chosen because the units cancel); labels and units in plain text (no LaTeX or `^`; a ratio has unit "", a
  multiple "x"); in the reference solution a computed name stands where its value belongs, never as the left side
  of its own formula. Values show as "2.5x" for unit "x" and bare for "ratio" in the task panel and the solution.
- **Generation** (`make_spec`, effort high, 50-90 s): generate, `validate_spec`, one fix-up, then a **blind check**
  (a numbers-only call that sees only the learner's view must land within every tolerance; asking for working was
  refused by a safeguard). Only a spec that passes is written; otherwise ValueError. A task with nothing to compute
  (a jazz ii-V-I) validates rubric-only and skips the blind check. Apply specs come from the lesson plan and the
  learner context, so both rungs need a ready concept lesson (409 otherwise); each request makes a new set and the
  panel shows the latest.
- **What the learner sees:** `learner_view(spec)` drops steps, expected values, tolerances, rubric, solution and
  hints. Hints come one at a time on request; the reference solution (`learner_solution`: computed values where the
  model wrote step names) after a pass, or on request after a graded attempt (later passes are then assisted). The
  rubric and per-criterion verdicts are never served.
- **Grading** (`POST /api/items/{id}/attempts` -> `202` with the code-checked numbers, then an `attempt` event):
  1. input check (unparseable number, a fraction typed into a % field, a missing required part, a file kind no slot
     takes, more than 8 files; each required slot needs its own file) -> 422, no attempt recorded;
  2. numbers by code;
  3. one Claude call (effort medium, interactive) when the spec has rubric criteria. Learner content reaches it only
     as content blocks: images normalized to <= 2000 px, PDFs as documents, xlsx/docx/text as text documents
     titled `f1: name`, the learner's text as `learner_text`; the instruction text carries each number as code
     parsed it and each file as id and kind;
  4. code checks on every verdict: the cited source exists, evidence kinds are enforced (an upload criterion is
     never met by text, a text criterion never by a photo), quotes are verbatim spans (whitespace-free, case, NFKC
     and curly-quote insensitive, >= 8 characters), photo verdicts carry a visual description; the prompt tells the
     grader that a criterion naming a part the submission lacks (a close-up, a label) is not met, and that its
     verdicts, rationales and notes must agree;
  5. score = weights of met required criteria + numeric fields; pass: score >= 0.7, every critical required
     criterion and critical field met, no misconception met (a misconception marked critical only blocks the pass
     when met). `addressed_to_grader` (an injection attempt) is flagged and logged.
- Measured: correct LBO Apply 1.0 (9.4 s), paydown-ignored 0.05 with both misconceptions matched, a correct photo
  Project 1.0 (24-37 s); 24/24 verdicts identical across repeated runs; 3/3 injections flagged, 0/6 false flags.
- **Uploads** (`POST /api/uploads`, raw body, `?name=`): kind by magic bytes (plain text by suffix, including common
  source files, plus a no-NUL check). Images (JPEG, PNG, WebP, GIF, HEIC) <= 25 MB and 50 MP, EXIF orientation
  applied then stripped by re-encoding; PDF <= 20 MB and 20 pages, not encrypted (PDFKit via `osascript`); XLSX
  <= 10 MB with a zip precheck, rendered as `B15: =B14/B6 -> 2.67` lines, never evaluated; text <= 2 MB and 120k
  characters; .docx text via zip + ElementTree. HTML/SVG, zip, .numbers, .pages, audio, video and 3D models are
  415 with a message saying what to send instead; a refused file of an accepted kind is 422. Normalization runs in
  `python -m edu.ingest` under `sandbox-exec` (no network, writes only to the upload dir, 60 s, process-group
  kill); hostile files (zip bomb, 20000x20000 PNG, billion laughs, XXE, encrypted PDF) are rejected in 0.05-0.24 s.
  The body streams with a 25 MB cap (413) and partial files are deleted. Only re-encoded images are ever served
  back (`/preview`, `nosniff`); client filenames are display text only.

## Voice (`edu.stt`, `edu.tutor`, `web/src/voice`, `web/src/theater`)

- **Capture.** `useRecorder` behind `MicButton` and the Theater's Q key: hold to talk, or a tap under 350 ms for
  hands-free, which stops after 1.5 s of silence (below -45 dBFS after speech began) or at 45 s. The mic opens on
  press and closes on release. MediaRecorder with the first supported of `audio/webm;codecs=opus`, `audio/mp4` at
  32 kb/s. Every transcript lands in its text box for the learner to edit before sending.
- **Speech to text** (`POST /api/transcriptions`, <= 5 MB): ffmpeg decode to 16 kHz -> an energy gate (>= 0.4 s of
  20 ms frames above max(-45 dBFS, p10 + 6 dB) and p90 - p10 >= 6 dB; without it Whisper repeated its prompt on
  silence) -> `small.en` on one resident thread -> the temp file is deleted. With `lesson_id` the prompt is
  `"<plan title>. <colour-role symbols>."`, both as sentences: the title sentence-cased except names (words the
  colour roles or the narration capitalize mid-sentence) and acronyms, the list starting with a capital (Whisper
  copies the prompt's casing: the title-case title "Why Did the Corner Lift? ..." gave "Why Does the Corner Lift
  First? Instead of ..."); without `lesson_id` there is no prompt. Measured on 36 noisy synthetic questions:
  p50 0.18 s, WER 1.4%, jargon recall 94.8%; release to transcript in Chrome ~0.2 s once loaded (the model loads in
  ~1.4 s, started in the background when a lesson opens).
- **Tutor** (`POST /api/lessons/{id}/ask`, streamed): a static block cached with `ttl: "1h"` (title, hook, what the
  learner already studied, goals, misconceptions, colour roles in lowercase, shared setup, the full narration as `[m:ss beat]
  text`, every checkpoint question and the final question), two frames at t-6 s and t, then a dynamic block (where
  playback is paused, the current beat's planned visual, checkpoint states, this lesson's earlier Q&A, the
  transcript). An unanswered check is "not answered yet: do not reveal its answer"; only a prediction the video
  played past is "skipped". `stream_text` (effort low, interactive) yields text; the closing `[[see:<beat>]]` is held
  back and becomes a Replay chip. Measured: first text 1.6-3.1 s and done 4.4-5.5 s after the request; a spoken
  question in the end-to-end run showed its transcript 0.21 s, first answer text 3.1 s and the whole answer 6.1 s
  after the Q key was released. No spoken replies.
- **Theater.** Right rail tabs Chapters | Questions; a stage pill "Listening" / "Paused for your question";
  **Continue from m:ss** (also Space) resumes at the start of the interrupted caption cue (a sentence, or a clause chunk of a long one); nothing
  auto-resumes. Opening the Theater, in any state, moves focus into it; Continue takes focus when it appears.
  Checkpoint pause, scrubber, checkpoint and final cards work as in v1; the final card has a `MicButton`. The
  Theater reads the lesson's basics set when it opens: checkpoints this learner answered in an earlier viewing count
  as answered (no pause, marked in the rail, by the first answer, as the gate counts them), and once the gate is
  decided the final card says so and that answers are now practice. Closing it returns the focus to the control that
  opened it.

## `edu.llm`

```python
async def structured(*, label, system, prompt, schema, effort="high", images=(), attachments=(), prefix=None,
                     web=False, timeout_s=900, lesson_id=None, interactive=False) -> BaseModel
async def stream_text(*, label, system, prefix, prompt, images=(), effort="low", interactive=True,
                      timeout_s=120, lesson_id=None) -> AsyncIterator[str]
```

- Content order for every call: `[prefix (cache_control ephemeral, ttl 1h), images, attachments, prompt]`.
- One `claude -p` subprocess per call in its own session; timeout or cancellation kills the process group.
  `web=True` allows WebSearch/WebFetch (lesson plan, critique, revise), otherwise `--tools ""`.
- Two semaphores: background `EDU_LLM_CONCURRENCY=4`, interactive 3 (placement, grading, tutor), so a learner never
  waits behind lesson codegen.
- `LLMError.kind` in timeout, cli_error, no_structured_output, refusal. A refusal in grading surfaces as a 502 "try
  again" and in the tutor as the stream's error event, both logged at ERROR.

## Jobs and events (`edu.jobs`)

- Slots: **lesson** 2 (plan and critique run one call at a time for minutes, so a second lesson fills the
  background LLM slots meanwhile); **structure** 1 (topic placements and expands, so two adds never build on the same stale
  snapshot); **links** 1 (cross-link passes: they create no nodes, so they do not wait behind a later placement);
  **practice** 1 (Apply/Project written on request). Gradings are background tasks on the interactive semaphore,
  not jobs. One process runs jobs per data dir (flock).
- `start(kind, slot, work, *, node_id, lesson_id, placement_id) -> job_id`; `cancel(job_id)` cancels the task (the
  `claude -p` process group dies with it); a cancelled lesson becomes `failed` ("cancelled") and can be resumed.
- Events on one bus, each stamped with `ts`:
  - job `{type:"job", job_id, kind: lesson|placement|practice, status: start|progress|done|error, message, node_id,
    lesson_id, placement_id, result}`; results: lesson `{lesson_id, set_ids}`, placement `{placement_id, action,
    focus_id, created, moved, links, rejected}`, practice `{set_id, node_id, rung}`;
  - lesson `{type:"lesson", lesson_id, stage: plan|critique|revise|tts|assignment|scenes|assemble, status, message,
    scene_id?}`;
  - placement `{type:"placement", placement_id, kind, status: locating|located|awaiting_choice|generating|applied|
    linked|failed|cancelled|undone, message, card?, node_ids?}`;
  - attempt `{type:"attempt", attempt_id, item_id, set_id, status: graded|failed, score, passed, set_result}`.
- SSE: unnamed events (`EventSource.onmessage`, switch on `type`), ids start at the process start time in
  microseconds, `Last-Event-ID` replays from a buffer of 2000, `: ping` keepalives.

## HTTP API (`edu.server`, routers in `edu.api.*`)

The server binds 127.0.0.1; the Host header must be localhost or 127.0.0.1 (400) and an Origin, when present, must
equal `http://<Host>` (403). Every route takes the `current_user` dependency (user 1). Any other GET serves the built
web app.

| Method + path | Body | Returns |
|---|---|---|
| GET `/api/graph` | – | `{nodes:[{id,parent_id,ord,depth,title,summary,difficulty,expandable,x,y,hue,stage,lesson:{id,kind,tier,status,stage,error,gate_failed}\|null,rollup}], links:[{id,src_id,dst_id,kind,why}]}` |
| GET `/api/nodes/{id}` | – | the graph node + `learner_context`, `path`, `children`, links with titles, `lessons`, `practice_sets` with this user's result, `placement:{id,text}` |
| POST `/api/nodes` | `{title, parent_id?, summary?, difficulty?}` | node; 404 unknown parent |
| PATCH `/api/nodes/{id}` | `{parent_id?, ord?, title?, summary?, learner_context?, expandable?}` | node; 409 move into own subtree |
| DELETE `/api/nodes/{id}` | – | `{deleted:n}`; 409 while a lesson in the subtree is queued/running |
| POST `/api/links`, DELETE `/api/links/{id}` | `{src_id,dst_id,kind,why?}` | link / `{ok}`; 404; 409 duplicate, ancestor/descendant, cycle |
| POST `/api/layout` | `{positions:[{id,x,y,hue?}]}` | the stored rows (insert-only) |
| POST `/api/topics` | `{text, via?}` | `{placement_id, job_id}` |
| POST `/api/nodes/{id}/expand` | `{text?}` | `{placement_id, job_id}` (the running one if any); 409 at depth 7 |
| GET `/api/placements`, `/api/placements/{id}` | `?limit=` | rows with `decision` (the list also `undoable`); one row adds `card` |
| POST `/api/placements/{id}/choose` | `{pick:"proposed"\|0\|1\|2, umbrella_child_ids?, learner_context?}` | `{job_id}`; 409 wrong status; 422 a pick that does not fit |
| POST `/api/placements/{id}/cancel`, `/undo` | – | `{ok}`; 409 |
| POST `/api/nodes/{id}/lesson` | – | `{lesson_id, job_id}`: new, join, resume a failed one under its id, or retake after a failed gate |
| GET `/api/lessons/{id}` | – | `{status, stage, error, kind, tier, set_id, manifest\|null}`; 409 when a ready lesson's files are missing |
| POST `/api/lessons/{id}/checkpoints/{cid}` | `{choice, rewatched}` | `{correct, correct_choice, feedback, first_attempt}`; 409 until ready |
| POST `/api/lessons/{id}/final` | `{answer, via?}` | grade + `reference_answer`, `gate`, `first_attempt`; 502 grading failed (attempt kept) |
| POST `/api/nodes/{id}/practice` | `{rung:"advanced"\|"assignment"}` | `{job_id}`; 409 without a ready concept lesson |
| GET `/api/sets/{id}` | – | `{id,node_id,rung,lesson_id,items:[{id,local_id,kind,prompt,attempts,hints_shown,reveal}],result}` |
| POST `/api/items/{id}/attempts` | `{answer:{choice}\|{text}\|{text?,numbers?}, upload_ids?, via?}` | mcq/written graded now; assignment `202 {id, status:"grading", numbers}` then an `attempt` event; 422; 502 |
| GET `/api/attempts/{id}` | – | the attempt (served grade, `files`) |
| POST `/api/items/{id}/hints`, `/solution` | – | `{n, hint}` (404 when none left) / `{reference_solution}` (409 before a graded attempt) |
| POST `/api/uploads`, GET `/api/uploads/{id}/preview` | raw body, `?name=` | `{id, kind, name, bytes, preview, warnings}`; 413, 415, 422 / the re-encoded image |
| POST `/api/transcriptions` | raw audio, `?lesson_id=` | `{text, speech, voiced_s, audio_s, stt_s}`; 413 over 5 MB, 422 unreadable |
| POST `/api/lessons/{id}/ask` | `{t, question, via}` | `text/event-stream`: `delta`..., then `done {qa_id, see_beat, see_time}` or `error` |
| GET `/api/lessons/{id}/questions` | – | the lesson's tutor_qa rows |
| GET `/api/events` | – | SSE (above) |
| GET `/media/lessons/...` | – | `.mp4 .vtt .wav .png` under `data/lessons/` with Range support; nothing else |

## Command line (`edu.cli`)

- `edu serve [--port 8000]`: the web app on 127.0.0.1; Ctrl+C waits at most 3 s for open streams.
- `edu topic "<text>"`: runs a placement without the web app, printing every event of it as a JSON line, and
  follows its jobs to the end, cross-link pass included. Exit 0 when applied, 2 when it waits for a choice (the
  `awaiting_choice` event carries the card; choose in the web app), 1 when it failed.
- `edu lesson <node_id>`: generate, resume or retake a node's lesson, printing its job and lesson events; exit 0
  once ready (a ready lesson prints `{lesson_id, status:"ready"}`), 1 when generation fails.
- `topic` and `lesson` need the data dir's job lock, so they do not run while `edu serve` uses the same data dir.

## Dependencies

- **Python:** FastAPI + uvicorn, pydantic v2, manim 0.21.0, Pillow and numpy (declared explicitly),
  `openpyxl==3.1.5` (imported only in the sandboxed ingest worker), `mlx-whisper>=0.4.3` with
  `[tool.uv] override-dependencies = ["torch; sys_platform == 'never'"]` (torch is never imported on the transcribe
  path; ~330 MB plus a 481 MB model in the Hugging Face cache).
- **Web:** React 19, Vite 8, KaTeX, `d3-quadtree`; dev: oxlint, TypeScript, `playwright-core` (benchmarks and
  screenshots with the installed Chrome).
- **System:** ffmpeg, MacTeX, `/usr/bin/sips`, `osascript`, `sandbox-exec`, `say`, the `claude` CLI.
- Rejected with reasons in the design record: sigma.js/graphology, d3-force, python-multipart, pypdf, pillow-heif,
  model2vec, Parakeet, @xyflow/react and dagre (v1).

## Migration from v1

No converter: `connect()` refuses a v1 database with a message; move `data` aside (`mv data data.v1`) and v2 creates
a fresh one. v1 prerequisite edges would map to `builds_on` links with reversed direction.

## Risks and open questions

- **Measured only on small or synthetic samples:** placement (10 eval + 7 held-out + 5 scaffold requests, one
  judge); STT (synthetic voices and noise); photo grading (computer-drawn photos); scale (placement to 4.4k nodes,
  galaxy fps to 11k).
- **Unmeasured:** OpenAI TTS per sentence (key 401: loudness and choppiness across sentences); Safari recording;
  the fullscreen tutor card (not built); STT latency while Manim renders; two-tab position races (hypothesis:
  needs two structure changes between the tabs' refetches); grading of source-code uploads.
- **Transcription of names outside a lesson:** the composer has no vocabulary prompt, so "Bambu" came back as
  "bamboo" in the E2E run (Claude still stored "owns a Bambu Lab printer"). The card shows the stored context and
  it is editable.
- **Inferred learner context:** from "Bambu X1C calibration" Claude stored "owns a Bambu Lab X1 Carbon", which the
  learner never said; later branches inherit it.
- **Generated facts can be stale or wrong:** placement and the assignment stage run without web; a spec can state a
  computed value in its task text (seen once), which no code check catches.
- **Open questions for Luke (not built):** a tutor inside Apply/Project tasks (today: dictation, hints and
  feedback, no spoken Q&A); Apply/Project for overview nodes; the fisheye library view once the library passes ~4k
  nodes or locate quota matters; whether a placement that needs a generate fix-up may take about 70 s (the design
  bound is 60 s) or the fix-up should rename only the flagged nodes instead of regenerating the branch.
- **Quota** (list prices of subscription calls): a placement $0.11-0.41, a tutor question $0.03-0.07, a photo grading
  $0.12-0.14, a concept lesson about $9 (the end-to-end run's 19 lesson calls: $9.2, codegen $4.4 of it).
  Max-plan session limits were hit once during the build.
- **Accounts later:** every table carries `user_id` and every store function takes it; porting to Postgres means
  dropping STRICT, `LEAST/GREATEST` for the pair index, identity columns, jsonb, row-level security on `user_id`,
  and an owner check on `/media`. The harder problem: generation runs `claude -p` on the learner's own Max
  subscription, which cannot serve other accounts.
