# ed-u visual design

The look follows **Vangelis** (`~/cursor-projs/vangelis`, origin/main): a warm near-black stage, gruvbox cream text,
one burnt-orange accent used sparingly, brass for "you are here", monospace chrome with wide tracking, square
shoulders, 1px low-alpha hairlines, no gradients and no glow. The interactive components (pill buttons, suggestion
chips, the chat composer, the transcript, the thinking shimmer, numbered option rows) follow **Quikirr Insights**
(`quikirr-insights-next`, `docs/CHAT_UX_STYLE_GUIDE.md`), recoloured into the Vangelis palette.

Tokens live in `web/src/styles/base.css` `:root`; the canvas mirrors them in `web/src/galaxy/scene.ts` `C`.
The lesson videos keep manim's own colours; the UI does not need to match them.

## Rules

- **Colour.** Layers `--chrome` < `--surface` < `--surface-2` < `--surface-3`; `--inset` (cream 5%) fills inputs and
  rows. Text `--text` / `--text-2` / `--text-3`. `--accent` (#d65d0e) marks the primary action, the active tab, the
  selected option, the playhead: at most one or two accent marks per view. `--brass` marks location (current chapter,
  the selected node's path). States: `--green` correct/done, `--red` wrong/error, `--yellow` in progress.
  Tints are `color-mix(in srgb, <colour> N%, transparent)`.
- **A control draws a border or a fill, never both.** Borders are 1px `--line` (rest) or `--line-strong` (hover,
  emphasis).
- **Shape.** Containers (panels, cards, rows, inputs, menus): `--radius` 4px, 2px for small marks. Buttons, chips,
  icon buttons and the send/mic circles: pills (999px). The chat composer shell: 12px.
- **Depth.** Flat. `--shadow-float` only for floating overlays; menus and popovers use the hard slab shadow
  `--shadow-slab` (no blur). Blur only on modal scrims.
- **Type.** `--sans` (Geist) for prose, questions, answers, buttons and body copy. `--mono` (system mono) for the
  wordmark, titles and headings (500-700, tracking 0.02-0.04em), labels and eyebrows (`.eyebrow`: 11px, tracking
  0.14em, `--text-3`), timestamps and numbers (tabular). Never uppercase; wide tracking does the work. No serif.
- **Tabs.** Flat text tabs, numbered: `01 Chapters`; mono 12px, tracking 0.12em; the index is `--text-3`, and
  `--accent` on the active tab, which also gets a 2px accent underline.
- **Motion.** Hovers 100-150ms `--ease-out`; reveals 240-320ms `--ease`; presses `scale(0.98)`. Every animation has a
  `prefers-reduced-motion` branch.

## Components

- `.btn--primary`: accent fill, ink text. `.btn--quiet`: hairline pill, accent-tinted on hover. `.btn--small` 28px.
- `.chip`: suggestion chip; `aria-pressed="true"` inverts to ink on cream.
- **Composer** (topbar "add a topic", tutor "ask"): a 12px shell on `--surface-2` with a `--line-strong` border;
  focus-within turns the border accent 50% and adds a 3px accent-12% ring. Inside: the text field (transparent,
  13px/20px, grows with `field-sizing: content` up to 112px), then 32px circles: mic (ghost, hairline) and send
  (cream fill, ink icon; disabled `--surface-3` / `--text-3`).
- **Transcript.** The learner's message: a right-aligned bubble, 16px radius, cream 8% fill, 13px/20px. The tutor's
  answer: plain prose, no bubble, 14px/22px. While waiting: `.shimmer` "Thinking" plus a mono elapsed timer.
- **Option rows** (quiz): 44px rows on `--inset`, 4px radius, hairline; a 24px mono key (1, 2, 3) on cream 8%.
  Selected: accent 50% border, accent 12% fill, key filled accent with ink text. Correct green, wrong red, the same
  way. The number keys pick an option.
