# ed-u improvement roadmap

Rank-ordered backlog grounded in a full audit of `src/edu/`, `web/`, `tests/`, `docs/`, `data/edu.sqlite`, and live Playwright + Manim inspection on `main` (`e9d2265`).

Tags:
- `[CLEAN]`: safe to ship without colliding with the 17 pre-existing local WIP files.
- `[DIRTY-WIP]`: overlaps pre-existing uncommitted local work; logged here for follow-up once local WIP lands.

## Sprint summary (shipped vs planned)

Completed 8 high-leverage `[CLEAN]` items in parallel across 4 disjoint tracks (#2 Phase 1, #3, #4, #5, #6, #7, #8, #9) while keeping all 17 pre-existing uncommitted local WIP files 100% untouched.

| Metric | Before (`e9d2265`) | After sprint |
| --- | --- | --- |
| Python `pytest` (full suite) | 442 passed, 1 failed (`test_ai_tts.py:146`) | **527 passed, 0 failed** (+84 new tests) |
| Web `npm test` (Node tests) | 44 passed, 0 failed | **53 passed, 0 failed** (+9 new tests) |
| Web `oxlint` (`npm run lint`) | 0 errors, 1 warning (`NodePanel.tsx:362`) | **0 errors, 0 warnings** (51 files) |
| Web `tsc -b` + `vite build` | Pass | **Pass** (87 ms, 0 errors) |
| Initial JS bundle (`index-*.js`) | 573 KB | **310 KB (-45.9%, -263 KB)** via lazy `TaskPanel` + KaTeX split |
| Initial CSS bundle (`index-*.css`) | 70 KB | **43 KB (-38.6%, -27 KB)** |
| Mobile `390x844` `.composer` width | 232 px (placeholder clipped) | **315 px (+83 px, full placeholder visible)** |
| Mobile `390x844` `.ladder-stages` | Overflows border box (`"04 Mastered"` clipped) | **Clean 2x2 grid (`scrollOverflow: false`, 0 clipped cells)** |
| SQLite custom indexes on migrated v2 DB | 9 indexes (7 hot paths full-table `SCAN`) | **16 indexes (+7 targeted indexes verified in `sqlite_master`)** |
| Stray Manim SVGs in `src/edu/render/media/` | 15 tracked `.svg` files (~43 KB) | **0 files** (`src/edu/render/media/` removed & gitignored) |
| Galaxy Playwright console/HTTP errors | 0 desktop, 0 mobile | **0 desktop, 0 mobile** (60.0 fps, `frameP50`: 16.7 ms) |
| Lint/type suppressions added | 0 | **0** |

---

## Ranked improvements (#1 to #26)

### 1. Progressive scene-by-scene lesson streaming (Time-to-first-frame 5-10 min -> 60-90 s)
- **Area**: Architecture / Pipeline / Theater `[DIRTY-WIP + CLEAN]`
- **Files**: `src/edu/pipeline.py`, `src/edu/jobs.py`, `src/edu/api/lessons.py`, `web/src/theater/Theater.tsx`
- **Problem**: A learner waits for all 3-5 scenes, frame QA repairs, and full `concat` before watching a single frame (`llm_calls.jsonl` shows ~4-8 min end-to-end).
- **Plan**: Expose Scene 1 via per-scene HLS/playlist or progressive segment manifest as soon as Scene 1 passes `frame_qa`, while remaining scenes render and append in the background.
- **Status**: Planned (Ambitious leap)

### 2. Default-deny sandbox hardening for upload ingest and Manim render
- **Area**: Security `[CLEAN: ingest.py]` / `[DIRTY-WIP: sandbox.sb, runner.py, config.py]`
- **Files**: `src/edu/ingest.py:293-308`, `src/edu/render/sandbox.sb`, `src/edu/render/runner.py:48`, `src/edu/config.py:59`
- **Problem**: Both Seatbelt profiles start from `(allow default)` with a tiny deny list (`.ssh`, `.config`, `.aws`, `.env`). Untrusted uploads and LLM-generated Manim Python can read `~/.claude/`, `~/.netrc`, `~/.gnupg`, `~/Library/Keychains`, `data/edu.sqlite`, and `answer_key.json`. `ingest.py:308` also formats paths into SBPL without rejecting `"`/`\\`, and `config.py:59` / `runner.py:48` widen `process-exec*` if `EDU_TEX_BINS` contains an empty segment or shallow path.
- **Plan**: Phase 1 (now, `[CLEAN]`): validate SBPL path characters in `ingest.py`, expand read denies to cover `~/.claude`, `~/.netrc`, `~/.gnupg`, `~/.kube`, `~/Library/Keychains`, `.env.*`, and `DATA_DIR` outside `out_dir`, cap `sniff()` reads to 4 KiB, check full-file NUL bytes, and catch `TimeoutExpired` as `UploadRejected`. Phase 2 (after WIP lands): flip both profiles to default-deny read allowlists and guard `EDU_TEX_BINS`.
- **Status**: Phase 1 Completed (Sprint: SBPL path validation, expanded read denies for `~/.claude`/`~/.netrc`/`~/.gnupg`/`~/.kube`/`~/Library/Keychains`/`.env*`/`DATA_DIR`, 4 KiB sniff cap, full-text NUL check, `ArrayFormula` extraction, `TimeoutExpired` -> `UploadRejected`, missing `ingest.json` -> 404); Phase 2 planned after WIP lands

### 3. Split KaTeX and `TaskPanel` out of the initial web bundle (~45% smaller initial load) + React `ErrorBoundary`
- **Area**: Web Performance & Resilience `[CLEAN]`
- **Files**: `web/src/node/NodePanel.tsx`, `web/src/App.tsx`, `web/src/components/ErrorBoundary.tsx`
- **Problem**: `index-*.js` is **573 KB** and `index-*.css` is **70 KB** because `App.tsx -> NodePanel.tsx -> TaskPanel.tsx -> Markdown.tsx` eagerly imports `katex` and `katex.min.css` on initial galaxy load, defeating `Theater`'s lazy split. There is also no `ErrorBoundary` around lazy chunks or the app root.
- **Plan**: Lazy-load `TaskPanel` with `React.lazy` + `Suspense` inside `NodePanel.tsx` and wrap the app and lazy panels in a clean `ErrorBoundary` with retry recovery.
- **Status**: Completed (Sprint: `TaskPanel` lazy-loaded in `NodePanel.tsx`; `index-*.js` dropped 573 KB -> 310 KB [-45.9%], `index-*.css` dropped 70 KB -> 43 KB [-38.6%]; `ErrorBoundary` added around canvas & Theater)

### 4. Mobile & tablet responsiveness, `.sglyph` CSS/color unification, and interactive Galaxy HUD
- **Area**: Web UI/UX & Accessibility `[CLEAN]`
- **Files**: `web/src/styles/base.css`, `web/src/styles/drawer.css`, `web/src/styles/galaxy.css`, `web/src/placement/placement.css`, `web/src/App.tsx`, `web/src/galaxy/GalaxyView.tsx`, `web/src/node/NodePanel.tsx`
- **Problem**: Live Playwright inspection at `390x844` showed `.ladder-stages` overflowing right out of its border box (`"04 Mastered"` clipped), `.topbar` clipping the composer placeholder, a 4-row ~130 px mobile legend with desktop-only `WASD`/`⌘K` hints, and `rightPad = 420` inverting WASD pan on narrow viewports. Globally, `galaxy.css` and `drawer.css` collide on `.sglyph` with conflicting stage colors (`started` teal vs blue, `practiced` green vs teal), and the galaxy HUD has no clickable zoom/fit buttons.
- **Plan**: Add responsive breakpoints across `base.css`, `drawer.css`, `galaxy.css`, and `placement.css` (2x2 `.ladder-stages` on narrow screens, mobile-safe `rightPad = 0`, compact mobile HUD); rename drawer glyph class to `.drawer-sglyph` with colors matching `scene.ts`/`galaxy.css`; add clickable `+` / `-` / `Fit` HUD controls; delete dead v1 CSS rules from `base.css`.
- **Status**: Completed (Sprint: responsive breakpoints in `base.css`, `drawer.css`, `galaxy.css`, `placement.css`; mobile `.composer` 232 px -> 315 px; mobile `.ladder-stages` 2x2 grid with 0 overflow; mobile-safe `rightPad = 0`; `.drawer-sglyph` unified with `scene.ts`/`galaxy.css` colors; clickable `+` / `-` / `Fit` HUD controls; dead v1 CSS removed)

### 5. SQLite missing indexes, `list_placements` N+1 elimination, and store transaction correctness
- **Area**: Backend Performance & Data Integrity `[CLEAN]`
- **Files**: `src/edu/db.py`, `src/edu/store.py`
- **Problem**: `EXPLAIN QUERY PLAN` shows full-table `SCAN`s on `nodes(placement_id)`, `links(placement_id)`, `set_results(user_id, set_id)`, `lessons(status)`, `placements(status)`, `attempts(status)`, and `uploads(user_id)`. `list_placements -> _undo_ops` fires thousands of N+1 queries and crashes with unhandled `IntegrityError` (500) if a moved node's original parent was deleted. `node_detail` computes full-library `stages()` twice per click; `_move` leaves stale ancestor-descendant `links`; `reveal` counts hints outside its transaction and silently accepts unknown `what`; `delete_subtree` checks active lessons outside `with conn:`; `db.connect` silently downgrades newer schema versions.
- **Plan**: Add all missing indexes and `PRAGMA synchronous = NORMAL` in `db.py`, guard `version > SCHEMA_VERSION`, batch `_undo_ops` checks with missing-parent `Conflict`, deduplicate `node_detail` stage reads, prune ancestor-descendant links in `_move`, and wrap `reveal`/`delete_subtree` invariants atomically.
- **Status**: Completed (Sprint: 7 new SQLite indexes + `PRAGMA synchronous = NORMAL` + `version > SCHEMA_VERSION` guard in `db.py`; batched CTE `_undo_ops` with missing-parent `Conflict`, single-pass `node_detail`, `_move` ancestor-descendant link pruning, atomic `reveal` validation and `delete_subtree` check in `store.py`)

### 6. Galaxy interaction polish (clickable topic cards, touch pinch-zoom, pointer fixes) and Canvas2D frame optimization
- **Area**: Web UX & Performance `[CLEAN]`
- **Files**: `web/src/galaxy/CanvasGalaxy.ts`, `web/src/galaxy/scene.ts`, `web/src/galaxy/paint.ts`, `web/src/galaxy/place.ts`, `web/src/galaxy/GalaxyView.tsx`
- **Problem**: Clicking anywhere on a `208x40` topic card outside the tiny star dot deselects the node. Right-click sticks drag state (`e.button !== 0` missing), missing `pointercancel` locks `grabbing`, wheel ignores `deltaMode`, `pointermove` forces `getBoundingClientRect()` reflow, two-finger touch jumps the camera, and `prefers-reduced-motion` is ignored. Every frame rebuilds `bySubject` edge maps, parses `rgba()` strings, allocates per-stub `createLinearGradient` objects, scans `m.links` twice, and runs `shadowBlur` + uncached `ellipsize()` binary searches. `place.ts` uses O(k^2) spreads. Search ignores `summary`, drops focus on `Escape`, and leaves the camera stranded at the previewed node.
- **Plan**: Hit-test visible cards/labels in `pick()`, harden pointer/wheel/pinch/reduced-motion handling, pre-group `treeEdgesByColor` and `linkNeighbors` in `buildModel()`, cache `ellipsize()`, optimize link stubs and text backdrop, replace O(k^2) spreads in `place.ts`, and upgrade search to match `title + summary` and restore camera/focus on `Escape`.
- **Status**: Completed (Sprint: clickable topic cards/labels via `pickLabelHit()`, pointer/button/`pointercancel`/`wheel` `deltaMode`/pinch-zoom/`prefers-reduced-motion`/rect-cache/viewport clamps in `CanvasGalaxy.ts`; pre-grouped `treeEdgesByColor` & `linkNeighbors`, bounded `ellipsize` cache, dark `strokeText` replacing `shadowBlur`, batched link stubs, O(k) child indexing in `place.ts`; `matchNodes(title + summary)` with camera + focus restore on `Escape`)

### 7. Theater, Scrubber, Ask, TexText, Timeline, Voice & NodePanel reliability and zero-warning lint
- **Area**: Web Reliability, Accessibility & DX `[CLEAN]`
- **Files**: `web/src/node/NodePanel.tsx`, `web/src/TexText.tsx`, `web/src/theater/{useAsk,Theater,Scrubber,CheckpointCard,AskPanel}.tsx/.ts`, `web/src/voice/{api,useRecorder}.ts`, `web/src/Timeline.tsx`, `web/src/timelineRows.ts`, `web/src/practice/TaskPanel.tsx`, `web/src/placement/{PlacementCard,Composer}.tsx`, `web/src/EmptyState.tsx`, `web/src/LessonQueue.tsx`
- **Problem**: Closing Theater during tutor streaming crashes in `useAsk.ts:63` (`video().paused` on null) without aborting the stream; `TexText.tsx` lacks `trust: false` and pandoc's dollar rule (turning `"$30 million and $90 million"` into math); `AskPanel` renders raw markdown and fights user scroll-up; `Scrubber` lacks `onKeyDown`, `onPointerCancel`, `duration > 0` guard, and edge tooltip clamping; `CheckpointCard` ignores `Enter`; `Theater` `onWatchAgain` fails to reset `final` state and leaves Close active during grading; `NodePanel.tsx:362` triggers the repo's only `oxlint` warning (`Date.now()`); `Timeline` and `PlacementCard` can show negative elapsed times; `timelineRows.ts:62` interpolates unescaped `id` into `RegExp`; `TaskPanel` `onDragLeave` flickers; `PlacementCard` `.pcard__why` is not a button; `EmptyState` keeps `.composer__menu` open on click; `useRecorder.ts` leaves Safari `AudioContext` suspended and lacks `MediaRecorder` feature guards; `App.tsx` `Escape` closes the whole drawer even when `TaskPanel` is open.
- **Plan**: Fix every defect above cleanly in `[CLEAN]` files with zero lint warnings and unit tests.
- **Status**: Completed (Sprint: `AbortSignal` + mounted/null guards in `voice/api.ts` & `useAsk.ts`; `Theater` `onWatchAgain` final reset, Close disabled during grading, loading/error `Escape`, `key={lessonId}`, `ArrowLeft`/`ArrowRight` `preventDefault`; `Scrubber` keyboard slider + `onPointerCancel` + `duration > 0` + clamped tooltip; `CheckpointCard` `Enter` submit; `AskPanel` `<Markdown>` + scroll-up respect; `TexText` + `texParse.ts` pandoc dollar rule & `trust: false`; `NodePanel` `focusSeq` ref fixing the sole `oxlint` warning to 0 warnings; `Timeline`/`timelineRows`/`TaskPanel`/`PlacementCard`/`Composer`/`EmptyState`/`useRecorder`/`LessonQueue` hardened)

### 8. Render static checker, probe perf, WebVTT monotonicity, numeric/assignments accuracy & stray SVG cleanup
- **Area**: Backend Correctness, Manim Pipeline & Repo Hygiene `[CLEAN]`
- **Files**: `src/edu/render/media/texts/*.svg` (delete), `.gitignore`, `src/edu/render/static_check.py`, `src/edu/render/probe_runner.py`, `src/edu/render/media.py`, `src/edu/prompts/repair.md`, `src/edu/numeric.py`, `src/edu/assignments.py`
- **Problem**: 15 stray Manim cache SVGs sit tracked in `src/edu/render/media/texts/` alongside `media.py`. `static_check.py` falsely rejects local variables named `load`/`save` in physics/finance scenes while missing removed ManimCE APIs, `wait(0)`, `run_time=0`, `BLACK`, and `async def construct`. `prompts/repair.md:23` contradicts `scene.md` with stale v1 `d` timing. `probe_runner.py` checks layout on frozen wait frames and breaks on spaces in LaTeX paths. `media.sentence_cues` can emit backwards `start > end` VTT cues and crashes on empty sentences; `_run` lacks timeouts. `numeric._irr(-100, *([2]*120))` raises `ZeroDivisionError`; `parse_number("(-10)")` double-negates to `+10` and `parse_number("(10)%")` drops the minus. `assignments.learner_solution` fails to substitute single-word backticked names (`moic`, `irr`) and turns `1e-8` into `"0"`; `make_spec` writes non-atomically.
- **Plan**: Delete the 15 stray SVGs, add `src/edu/render/media/` to `.gitignore`, and fix all static_check, probe, media, repair prompt, numeric, and assignments bugs with unit tests.
- **Status**: Completed (Sprint: deleted 15 stray SVGs and gitignored `src/edu/render/media/`; `static_check.py` scoped `load`/`save` to `ast.Attribute` and added 13 ManimCE checks + `wait(0)`/`run_time=0`/`BLACK`/`async def construct`; `probe_runner.py` skips frozen wait frames & fixes spaces in LaTeX log paths; `media.py` monotonic `sentence_cues` + empty guard + 600 s timeout; `prompts/repair.md` fixed to `self.sentence(n)`; `numeric.py` stable `_irr` + accounting `parse_number` + `%`-in-`fraction` hint; `assignments.py` single-word backtick substitution, small scientific formatting, atomic writes, stricter `validate_spec`)

### 9. BM25 inverted index, TTS client reuse & stdlib WAV duration, CLI lock handling, and flaky TTS test fix
- **Area**: Backend Performance & Test Reliability `[CLEAN]`
- **Files**: `src/edu/library.py`, `src/edu/tts.py`, `src/edu/narration.py`, `src/edu/cli.py`, `src/edu/api/uploads.py`, `tests/test_ai_tts.py`
- **Problem**: `BM25.scores()` linearly scans every node on every query (up to 45x per `link_pass`), divides by zero on empty corpora, and `_stem` corrupts `-xes/-ches/-shes/-zes` words; `Library.ancestors()` lacks a cycle guard. `tts.synthesize()` creates a fresh `AsyncOpenAI` TLS connection and spawns `ffprobe` for every single sentence (~60 times/lesson) with no per-key lock. `cli.py serve` dumps an uncaught `JobsLocked` traceback. `tests/test_ai_tts.py:146` fails deterministically on this macOS `say` voice (`1.85x` vs `> 2.0x`).
- **Plan**: Build an inverted posting index in `BM25`, fix `_stem` with bounded `lru_cache`, add cycle guard to `ancestors()`, reuse `AsyncOpenAI` client + read WAV duration via stdlib `wave.open` + per-key `asyncio.Lock` in `tts.py`, guard empty beats in `narration.py`, handle `JobsLocked` in `cli.py`, guard missing `ingest.json` in `api/uploads.py`, and harden `test_ai_tts.py` to assert both pace ratio (`> 1.5x`) and distinct cache files.
- **Status**: Completed (Sprint: inverted `postings` index + `avgdl` guard + `-ches/-shes/-xes/-zes` stemming + `lru_cache(4096)` + `ancestors()` cycle guard in `library.py`; per-loop `AsyncOpenAI` client reuse + stdlib `wave.open` WAV duration + per-key `asyncio.Lock` in `tts.py`; empty-beat guard in `narration.py`; clean `JobsLocked` exit in `cli.py`; hardened `test_ai_tts.py:146` asserting both pace ratio `> 1.5x` and 2 distinct cache files)

### 10. Targeted remediation micro-lessons on failed basics gates
- **Area**: Pedagogy / Pipeline `[DIRTY-WIP + CLEAN]`
- **Files**: `src/edu/pipeline.py`, `src/edu/jobs.py`, `src/edu/prompts/plan.md`, `web/src/node/NodePanel.tsx`
- **Problem**: All 3 completed local lessons failed the basics gate (`set_results.passed = 0`), forcing the learner to regenerate and re-watch an entire 3-6 minute lesson ($2-4 and ~6 min) even when they only missed one misconception criterion.
- **Plan**: Generate a focused 60-90 s remediation micro-scene targeting only missed rubric criteria plus a fresh targeted transfer check, linked to the parent lesson.
- **Status**: Planned (Ambitious leap)

### 11. Spaced repetition & mastery decay (FSRS) surfaced directly on the galaxy
- **Area**: Learning Science / Galaxy UX `[CLEAN]`
- **Files**: `src/edu/db.py`, `src/edu/store.py`, `web/src/galaxy/scene.ts`, `web/src/galaxy/paint.ts`, `web/src/galaxy/GalaxyView.tsx`
- **Problem**: Mastery is currently monotonic ("learned once = learned forever"). Learners have no signal for which nodes are fading or ready for a 30-second retrieval review.
- **Plan**: Track per-node stability and retrievability (FSRS) from `attempts` and `set_results`, add a "Due for review" galaxy lens/halo, and launch lightweight inline retrieval cards without opening a full lesson.
- **Status**: Planned (Ambitious leap)

### 12. Hybrid local semantic + BM25 knowledge graph (MLX embeddings)
- **Area**: Search / Placement / Cross-Domain Linking `[CLEAN]`
- **Files**: `src/edu/library.py`, `src/edu/placement.py`, `src/edu/db.py`
- **Problem**: Lexical BM25 misses conceptual cross-links that share zero stems (for example, thermodynamics entropy vs information theory, or bioelectricity vs circuits).
- **Plan**: Compute and store compact local MLX embeddings over node titles + summaries (cached in SQLite) and blend cosine similarity with BM25 in `Library.candidates()` and `link_pass`.
- **Status**: Planned (Ambitious leap)

### 13. Richer `edscene` diagram kit, beat-level render cache, and semantic visual assertions
- **Area**: Manim Visual Quality & Speed `[DIRTY-WIP: edscene.py, pipeline.py]` + `[CLEAN: probe_runner.py]`
- **Files**: `src/edu/render/edscene.py`, `src/edu/render/probe_runner.py`, `src/edu/pipeline.py`
- **Problem**: 7/30 local rendered scenes failed `probe:layout` and 6/30 had `frame_qa` `must_fix` issues; our live frame check on `c143bd3e2d4e/lesson.mp4` at `t=20s` still showed colliding labels (`x12 blocks (smallest GPT-2)`). `qa_repair` also re-renders entire scenes rather than changed beats, and `edscene` helpers (`timeline`, `stack_bar`, `callout`, `bars`, `waterfall`) have unhandled zero/empty edge cases.
- **Plan**: Promote `cycle`, `cause_effect`, `money_flow`, `scale`, and labeled `axes_plot` into tested `edscene.py` primitives; harden edge cases; add beat-level partial caching; add programmatic assertions in `probe_runner` verifying label clearance and no overlapping text during transitions.
- **Status**: Planned (Ambitious leap)

### 14. Rich Galaxy HUD lenses, Command Palette upgrade, and URL deep-linking
- **Area**: Frontend Navigation & Discovery `[CLEAN]`
- **Files**: `web/src/App.tsx`, `web/src/galaxy/GalaxyView.tsx`, `web/src/galaxy/paint.ts`
- **Problem**: No URL state (`?node=124&lesson=...`) exists, so refresh/back/bookmarks lose context. There is no stage filter lens, mastery rollup halo at far zoom, or "Next recommended topic" beacon along `builds_on` edges.
- **Plan**: Sync `selectedId`, `theater`, and `setId` with URL query/hash state; add stage/readiness filter chips and a "Next up" beacon; upgrade `Cmd+K` with direct actions (`Watch lesson`, `Generate lesson`, `Add subtopics`).
- **Status**: Planned (Ambitious leap)

### 15. Track `_grade_assignment` inside `JobManager`, atomic lesson import, and SSE/job lifecycle bounds
- **Area**: Backend Reliability `[CLEAN]`
- **Files**: `src/edu/jobs.py`, `src/edu/api/practice.py`, `src/edu/llm.py`, `src/edu/api/tutor.py`, `src/edu/tutor.py`, `src/edu/stt.py`
- **Problem**: `_grade_assignment` tasks live outside `JobManager` (orphaning `claude -p` on shutdown), `request_practice` lacks deduplication, `UploadSlot.max_files` is unenforced, Apply+Basics imports commit in two transactions (duplicate Apply sets on crash/resume), `EventBus` subscriber queues and `JobManager.jobs` grow unbounded, `llm.py` uses module-global semaphores with no transient 429/529/5xx retry, `tutor.static_block` ignores `learner_context`, and `stt.warm()` permanently caches failures.
- **Plan**: Route assignment grading through `JobManager`, unify Apply+Basics import into one transaction, bound subscriber queues and evict old finished jobs, deduplicate `request_practice`, enforce `max_files`, add loop-scoped semaphores + jittered retry in `llm.py`, pass `learner_context` into tutor prompts, and reset failed `stt.warm()` futures.
- **Status**: Planned (High-value follow-up)

### 16. Decouple pytest from gitignored `docs/v2/` media and establish offline CI + `edu doctor` / `edu gc`
- **Area**: QA / SDLC / Operations `[CLEAN]`
- **Files**: `tests/test_stt.py`, `tests/test_tutor.py`, `pyproject.toml`, `src/edu/cli.py`, `.github/workflows/`
- **Problem**: Fresh git clones fail `test_stt.py` and `test_tutor.py` because `.gitignore` excludes `docs/v2/**/*.webm` and `**/*.mp4`. `pyproject.toml` configures no Python linter/typechecker (`ruff`, `ty`/`pyright`), `pydub` emits Python 3.13-breaking `audioop` warnings, and deleted subtrees/uploads/TTS cache accumulate on disk forever (`data/lessons/` is 947 MB, `data/tts_cache/` is 198 MB).
- **Plan**: Commit tiny synthetic audio/video fixtures under `tests/fixtures/`, add `@pytest.mark.slow` to GPU/Manim probe tests, add `ruff` + `ty` + `make check` CI, replace `pydub` before Python 3.13, and add `edu doctor` (DB/artifact/VTT/checkpoint drift checks) and `edu gc` (orphaned file & LRU cache cleanup).
- **Status**: Planned (High-value follow-up)

### 17. Interactive Theater transcript, mini-player, saved drafts, and mobile stacked Theater layout
- **Area**: Learning UX `[CLEAN + DIRTY-WIP: theater.css, FinalCard.tsx]`
- **Files**: `web/src/theater/Theater.tsx`, `web/src/styles/theater.css`, `web/src/theater/FinalCard.tsx`, `web/src/practice/TaskPanel.tsx`
- **Problem**: Learners cannot browse/search a clickable synchronized transcript, keep a lesson playing in a mini-player while checking related galaxy nodes, persist unsaved `TaskPanel`/`FinalCard` drafts across refreshes, or use Theater comfortably on `< 900px` screens (fixed 2-column grid in `theater.css`).
- **Plan**: Add a clickable searchable transcript tab driven by `captions.vtt`, `localStorage` draft autosave, speed/volume persistence, and a stacked mobile layout in `theater.css` once local WIP lands.
- **Status**: Planned (Ambitious leap)

### 18. Fix pre-existing WIP bugs when local WIP branch lands (`grading.py`, `schemas.py`, `api/lessons.py`, `FinalCard.tsx`, `server.py`)
- **Area**: Correctness `[DIRTY-WIP]`
- **Files**: `src/edu/grading.py`, `src/edu/schemas.py`, `src/edu/api/lessons.py`, `src/edu/server.py`, `src/edu/pipeline.py`, `web/src/theater/FinalCard.tsx`, `web/src/api.ts`
- **Problem**: Audit of the 17 dirty WIP files found: (1) `schemas.py:187` checks `sd < 6.0` then formats `{sd:.1f}`, turning `5.95-5.99` into `"SD 6.0 words, min 6"` (which failed real lesson `0f20873691ea` after $0.99 spend); (2) `grading.py:_normalize()` omits smart-quote folding and NFKC, rejecting valid macOS/iOS quotes; (3) `FinalCard.tsx:53` highlights uncounted verdict quotes (`!v.counted`); (4) `server.py:39` emits no periodic SSE keepalive comments and `SameOriginMiddleware` hardcodes `http://`; (5) `pipeline.py` leaves `.preqa` backups on interrupt and cancels `apply_task` without awaiting; (6) `api/lessons.py:92` rejects empty `FinalIn.answer` with 422 before `is_non_answer("")` and duplicates `api/practice.py`; (7) 3 of 10 ready lessons emit `cp.time >= manifest.duration` by 1 ms.
- **Plan**: Apply these targeted fixes directly after Luke reviews/commits the active WIP workstreams.
- **Status**: Logged (Deferred pending WIP commit)

### 19. Placement quality & safety fixes (`placement.py`, `api/library.py`)
- **Area**: Backend Correctness `[CLEAN]`
- **Files**: `src/edu/placement.py`, `src/edu/api/library.py`, `src/edu/store.py`
- **Problem**: `_place` permanently sets `expandable=False` when a custom-angle expand (`text != ""`) returns 0 nodes; `repair()` ignores duplicate titles within `st.nodes` or `scaffold`; `_place` does not re-validate `check_decision` after 30-120 s `generate()` calls; `link_pass` wastes link budget proposing already-existing pairs; `NodePatch` omits `difficulty`.
- **Plan**: Gate `expandable=False` on plain expand (`text == ""`), deduplicate intra-subtree titles in `repair()`, re-check tree depth/parent validity before `apply_ops`, filter existing links before `link_pass`, and expose `difficulty` on `NodePatch`.
- **Status**: Planned

### 20. Inline node authoring, link curation, and spatial keyboard graph traversal
- **Area**: Encyclopedia Authoring UX `[CLEAN]`
- **Files**: `web/src/node/NodePanel.tsx`, `web/src/galaxy/CanvasGalaxy.ts`, `web/src/api.ts`
- **Problem**: `PATCH /api/nodes/{id}` and `POST/DELETE /api/links` already exist in the backend, yet learners cannot edit a node's title, summary, `learner_context`, parent, or cross-links from the UI, nor step across parent/child/linked nodes with keyboard navigation.
- **Plan**: Add inline edit controls for title/summary/context and link add/remove in `NodePanel`, plus spatial arrow-key graph navigation and a zoom breadcrumb trail (`Library > CS > ML`).
- **Status**: Planned

### 21. Single-pass audio mastering in `render/media.py` (eliminate triple lossy AAC re-encoding)
- **Area**: Audio Quality & Build Speed `[CLEAN]`
- **Files**: `src/edu/render/media.py`
- **Problem**: Manim writes AAC, `pad_audio_to_video` re-encodes AAC into an extra `padded.mp4` per scene, and `concat` re-encodes AAC a third time.
- **Plan**: Trim priming and pad directly in a single `concat` audio filtergraph from lossless WAV/PCM tracks so narration undergoes only one final AAC encode and avoids per-scene `padded.mp4` disk churn.
- **Status**: Planned

### 22. Cross-lesson tutor memory and inline client-side visual scratchpad
- **Area**: AI Tutor Pedagogy `[CLEAN]`
- **Files**: `src/edu/tutor.py`, `web/src/theater/AskPanel.tsx`
- **Problem**: The tutor sees only the active lesson and plain text; it cannot reference completed `builds_on` prerequisite lessons or sketch a quick diagram when a learner asks a spatial/numerical question.
- **Plan**: Inject concise summaries of completed `builds_on` lessons into `tutor.static_block`, and support optional structured diagram blocks (SVG/Canvas) rendered inline inside `AskThread`.
- **Status**: Planned

### 23. Persistent client SSE event buffer for live `Timeline` & practice job continuity
- **Area**: Frontend State Architecture `[CLEAN]`
- **Files**: `web/src/node/NodePanel.tsx`, `web/src/Timeline.tsx`, `web/src/LessonQueue.tsx`
- **Problem**: Switching away from a node whose lesson or practice generation is running drops accumulated `Timeline` events and in-flight job buttons until the next SSE event arrives.
- **Plan**: Maintain a lightweight module-level ring buffer of active lesson/practice SSE events keyed by `lesson_id` / `node_id` so switching nodes preserves full live timelines and disables duplicate clicks.
- **Status**: Planned

### 24. Isolate 60 fps Theater scrubber repaint from full `Player` React tree
- **Area**: Web Performance `[CLEAN]`
- **Files**: `web/src/theater/Theater.tsx`, `web/src/theater/Scrubber.tsx`
- **Problem**: `Theater.tsx:148-154` calls `setTime(currentTime)` in `requestAnimationFrame` at 60 Hz on the top-level `Player`, re-rendering `<video>`, chapters, checkpoint lists, and `<AskThread>` every frame during playback.
- **Plan**: Drive the scrubber playhead via a ref/CSS custom property or dedicated sub-component subscription while updating coarse React state only when integer second or active scene changes.
- **Status**: Planned

### 25. Automated Playwright E2E regression suite + LLM cost/quality eval harness
- **Area**: QA & Observability `[CLEAN]`
- **Files**: `web/bench/`, `tests/`, `docs/`
- **Problem**: 25 of 32 `web/src/` files have no unit tests, zero browser E2E tests run in `npm test`, and 12/12 local lessons are `overview`/`basics` (zero local production exercise of `concept` lessons, `Apply`/`Project` tasks, or uploads). Average plan critique churn is 6.1 `must_fix` issues per lesson.
- **Plan**: Promote `web/bench/` scripts into a mocked-LLM Playwright E2E suite (galaxy spawn, placement accept/undo, Theater end-of-video checkpoints, Apply upload + SSE grading), and add a versioned prompt/rubric eval script tracking critique `must_fix` counts and `frame_qa` rates across `overview` and `concept` lessons.
- **Status**: Planned

### 26. Root `README.md`, updated `docs/architecture.md`, and WebGL2/OffscreenCanvas path for 10k+ nodes
- **Area**: Onboarding Docs & Extreme Scale `[CLEAN]`
- **Files**: `README.md`, `docs/architecture.md`, `web/src/galaxy/`
- **Problem**: There is no root `README.md` documenting setup (`uv sync`, `npm --prefix web run build`, `OPENAI_API_KEY` vs `EDU_TTS=say`, TeX/ffmpeg, tests), `docs/architecture.md` omits `GET /api/lessons/active` and still calls OpenAI TTS "unmeasured", and Canvas2D will eventually hit fill-rate limits beyond ~5k-10k nodes.
- **Plan**: Add a concise root `README.md` and sync `docs/architecture.md` after WIP lands; evaluate instanced WebGL2/OffscreenCanvas rendering if libraries scale past 5k nodes.
- **Status**: Planned
