# ed-u post-sprint verification evidence

Verified on `main` after the 4-helper parallel clean sprint with all 17 pre-existing uncommitted WIP files preserved untouched.

## Automated checks (100% green)

- Python `pytest` (full suite including Manim E2E renders, sandbox containment, MLX Whisper STT, TTS, ingest, numeric, assignments, store, DB, API, CLI): **527 passed, 0 failed** in 97.44 s.
- Web `npm test` (`node --test 'tests/*.test.ts'`): **53 passed, 0 failed**.
- Web `npm run lint` (`oxlint`, 116 rules across 51 files): **0 warnings, 0 errors**.
- Web `npm run build` (`tsc -b && vite build`): **0 errors**, built in 87 ms.
- Lint/type suppression grep across all created/modified team files: **0 matches**.

## Production bundle comparison (`web/dist/assets/`)

- `index-*.js`: 573 KB -> **310 KB** (`-45.9%`, `-263 KB`)
- `index-*.css`: 70 KB -> **43 KB** (`-38.6%`, `-27 KB`)
- Lazy chunks now loaded on demand: `Markdown-*.js` (256 KB), `Markdown-*.css` (29 KB), `TaskPanel-*.js` (14 KB), `Theater-*.js` (33 KB), `Theater-*.css` (18 KB).

## Live re-experience on http://127.0.0.1:18203 (isolated scratch DB copy, server stopped cleanly)

- Console errors: `[]` (desktop `1440x900` and mobile `390x844`).
- Failed HTTP requests (>= 400): `[]`.
- Galaxy benchmark (`web/bench/measure.mjs`, 1440x900 DPR 2, 1x CPU, 151 nodes): `fps: 60`, `frameP50: 16.7 ms`, `frameMax: 16.8 ms`, `over20ms: 0`, `drawP50: 0.2 ms`.
- Desktop visual verification: crisp dark text outline on galaxy labels replacing `shadowBlur`, clickable `+` / `-` / `Fit` HUD controls present both idle and with drawer open, `Cmd+K` search returns both title and summary matches (`resultCount: 2` for `"Transformer Block"`), Theater streams `1920x1080` 60 fps `lesson.mp4` with captions cleanly.
- Mobile (`390x844`) visual verification:
  - `.composer` width expanded `232 px -> 315 px` (`"Add a topic to your library"` fits cleanly with no clipping).
  - Bottom HUD drops desktop-only keyboard shortcuts (`WASD`, `⌘K`), displays compact legend + divider + `+` / `-` / `Fit` + `Search` with zero orphaned border.
  - `NodePanel` `.ladder-stages` renders as a crisp 2x2 grid (`178x35` cells, `scrollOverflow: false`, `overflowRight: false`), fixing the clipped `"04 Mastered"` overflow.
  - `StageGlyph` uses `.drawer-sglyph` with unified teal/green/gold palette matching the galaxy legend.
- Migrated scratch SQLite database confirmed all 7 new indexes (`attempts_status`, `lessons_active`, `links_placement`, `nodes_placement`, `placements_status`, `set_results_user_passed`, `uploads_user`) are created idempotently on existing v2 databases.
