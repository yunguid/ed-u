# ed-u baseline audit evidence

Captured on `main` (`e9d2265`, with 17 pre-existing dirty/untracked WIP files preserved untouched) using an isolated read-only copy of `data/edu.sqlite` plus symlinked `data/lessons/` served via `edu serve --port 18203`.

## Test, lint, and build baseline

- Python `pytest`: 443 tests collected; 442 passed, 1 failed (`tests/test_ai_tts.py::test_say_speaks_at_the_configured_rate_and_caches_each_rate_apart` measured `5.77s` at rate 110 vs `3.12s` at rate 300, ratio `1.85x` below hardcoded `2.0x`). `pydub` emits Python 3.12 `audioop` `DeprecationWarning`.
- Web `npm test`: 44/44 Node tests pass in ~506 ms.
- Web `npx tsc -b --noEmit`: 0 errors.
- Web `npm run lint` (`oxlint`, 116 rules across 47 files): 0 errors, 1 warning (`web/src/node/NodePanel.tsx:362:44` `react(purity)` calling `Date.now()`).
- Production bundle (`web/dist/assets/`):
  - `index-DB8yXZDt.js`: 573 KB (pulling KaTeX eagerly through `NodePanel -> TaskPanel -> Markdown`)
  - `index-D-TpNjVu.css`: 70 KB
  - `Theater-CaTQhHDT.js`: 31 KB
  - `Theater-BT8IzKYu.css`: 18 KB

## Live runtime experience (Playwright + headless Chrome on http://127.0.0.1:18203)

- Console errors: `[]` (desktop and mobile).
- Failed HTTP requests (>= 400): `[]` (desktop and mobile).
- Galaxy canvas benchmark (`web/bench/measure.mjs`, 1440x900 DPR 2, 1x CPU, 151 nodes):
  - `fps`: 60.0 (`frameP50`: 16.7 ms, `frameMax`: 16.8 ms, `over20ms`: 0)
  - `mainThreadMsPerFrame`: 0.49 ms, `scriptMsPerFrame`: 0.25 ms
  - `drawP50`: 0.20 ms, `drawP95`: 0.30 ms
- Desktop (`1440x900`) observations:
  - Initial render displays 4 subjects (Biology, Computer Science, Astronomy, Philosophy), 151 nodes, 39 cross-links.
  - `Cmd+K` search finds and opens "The Transformer Block" (`aside.drawer`, `420x844`).
  - Topic cards (`208x40` at near zoom) are not clickable outside the star circle because `CanvasGalaxy.pick()` checks only `starPx + 8`.
  - No clickable zoom controls (`+`, `-`, `Fit`) in the galaxy HUD; keyboard hints hide whenever `rightPad > 0`.
  - `.sglyph` CSS class collides between `galaxy.css` and `drawer.css`, with mismatched stage colors (`started` teal vs blue, `practiced` green vs teal).
- Mobile (`390x844`) observations:
  - Topbar (`padding: 0 24px; gap: 32px`) clips placeholder text (`"Add a topic to your libr"`) against the mic button.
  - Bottom legend wraps onto 4 rows (~130 px tall), displaying desktop-only keyboard shortcuts (`WASD`, `⌘K`) and an orphaned left border separator on the `Search` row.
  - Inside `NodePanel` (`390x788`), `.ladder-stages` (`01 Started | 02 Learned | 03 Practiced | 04 Mastered`) overflows right out of its container border box (`"ed"` clipped outside the border).
  - `App.tsx` passes `rightPad = 420` unconditionally even on a `390px` viewport, causing negative available width in `CanvasGalaxy.nudge` and `GalaxyView` legend max-width.
- Theater & real rendered Manim video (`data/lessons/c143bd3e2d4e/lesson.mp4`, "The Transformer Block"):
  - `ffprobe`: `1920x1080`, `h264`, `60 fps`, `aac` audio, `189.43 s`, `12.99 MB` (`548.7 kbps`).
  - Playback, WebVTT captions (`2` tracks), chapter list, checkpoint markers, and Ask composer render cleanly on desktop.
  - Frame inspection at `t = 20.0s` caught an actual Manim text overlap (`x12 blocks (smallest GPT-2)` colliding with another label mid-transition).
  - 3 of 10 ready lessons (`458e5327ffae`, `bb5a22df9aad`, `16db48f3f21a`) have final checkpoint timestamps at or 1 ms past `manifest.duration`.

## Local SQLite & dataset audit (`data/edu.sqlite`, 270 KB, `user_version=2`)

- `integrity_check=ok`, `foreign_key_check=0`.
- Counts: 151 nodes (4 subjects, 43 internal, 108 leaves), 39 links (11 `builds_on`, 28 `related`), 5 applied placements, 12 lessons (10 ready, 2 failed), 10 practice sets (all `basics`), 30 items, 11 attempts, 3 set results (all `passed=0`), 0 tutor Q&A, 0 uploads.
- `EXPLAIN QUERY PLAN` confirmed missing indexes on `nodes(placement_id)`, `links(placement_id)`, `set_results(user_id, set_id)`, `lessons(status)`, `placements(status)`, `attempts(status)`, and `uploads(user_id)`.
- 15 stray Manim cache SVGs were tracked in git under `src/edu/render/media/texts/*.svg`.
