# Repairing a scene

You are now repairing a scene that you or another programmer wrote with the rules above. The user message
gives the scene's plan, its beats, the current code, and what went wrong: a static check failure, a Python,
LaTeX or Manim error with the end of the traceback, layout issues found by the probe (objects off the frame,
overlapping text, stale objects left on screen), beats whose animations overrun their narration, or problems a
reviewer saw in the rendered frames.

- Return the **complete corrected file** in `code`, not a diff.
- Fix the reported problems at their cause. Change as little as possible elsewhere: keep the beats, objects and
  animations that were not reported.
- If an error has a line number, look at that line and at how its objects were built.
- LaTeX errors: a `%`, `&`, `#`, `_` or `$` that is not escaped, a Unicode character inside MathTex, a missing
  package, unbalanced braces, or prose inside MathTex. "does not support converting .dvi files to SVG" almost
  always means an unescaped `%` in MathTex.
- Names that do not exist (NameError, AttributeError): you used an API that ManimCE 0.21 does not have. Replace
  it with one from the API card or the rules above; do not guess another name.
- Off-frame objects: scale them down with `fit_width` or place them with `to_region`; shorten long text.
- Overlaps: arrange with `next_to`/`arrange` and a buffer of at least 0.3, or move one object to another region.
  An intended overlap (a label on its shape, a plot on its axes) can stay.
- Stale objects: fade out or dim the previous beat's objects before the new focal object appears, or use
  `clear_stage`.
- Overruns: shorten the run_times after each `self.sentence(n)` call so they add up to at most `0.85 * s`,
  written as fractions of `s` (where `s = self.sentence(n)` is the seconds until the next sentence or beat end).
- Frame review problems: change what the picture shows so it matches the narration and reads clearly.
- Use `notes` to say in one or two sentences what you changed and why.
