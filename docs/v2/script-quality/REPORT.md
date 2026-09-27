# Better lesson scripts for ed-u: what to change

## Recommendation
- **Adopt v1: a rewrite of `plan.md`'s teaching and narration rules.** It is still one writing call, so there is no new stage and no code change.
- **Result:** 6 topics in 6 domains, each variant judged blind against the other three. v1 went **34-8-12** (win-loss-tie) and won 81% of the comparisons that weren't ties. The old prompt went 16-30-8.
- **Against the old prompt head to head:**
  - engagement: v1 won all 6 topics
  - digestibility by ear: v1 won 5, tied 1
  - accuracy and depth: old prompt won 3, v1 won 2, 1 tie
- **Cost:** about +92 s and +$0.18 notional per lesson (median of the six per-topic differences).
- **Do not adopt the heavier pipelines.** The writers' room (v2) and the script doctor (v3) cost 3 to 13 calls, and v1 beat both head to head on every lens.

## Read first: gaps and caveats
- **ed-u's prompts changed during the study.** Other agents rewrote `plan.md`, `scene.md` and `critique.md`: beats now hold a list of `sentences`, sentences are capped at 20 words, and beats carry `diagram` kinds plus lesson kind and tier. The judged v1 was written against the old `plan.md`, so `adopt/plan.md` is v1's rules merged into today's file.
  - The diffs are against snapshots taken at 16:32 (MD5: plan 3a365454, critique 53a74f93, scene fdb41350), kept in `adopt/base/`.
  - All three ed-u files were still unchanged at my last check. If they change, merge with `git merge-file <ed-u file> adopt/base/<f> adopt/<f>`.
- **The ported `plan.md` has only been part-validated.** Its 12 scripts were generated and measured, but the blind judge was blocked by the 429 (see "Validation").
- **The ported `scene.md` wording was never rendered.** The rules themselves won the render test.
- **The `critique.md` changes are untested.**
- **Judge limits:**
  - The judge is the same model as the writer (claude-opus-5-5), and no human rated anything.
  - There is one script per variant per topic.
  - 21 of 108 pair-and-lens verdicts (19.4%) flipped when the two scripts swapped order; those count as ties.
- **The test ran a partial pipeline:** no web research, no critique or revise pass, no checkpoints. Production's research and fact-check pass should improve accuracy for every variant. hypothesis: not tested.
- **Delivery is out of scope.** Pace and pauses were found to matter: the TTS ran 190–211 wpm with almost no pauses, against a 172 wpm channel median. ed-u's in-flight `narration.py` already caps speech at 165 wpm and adds 0.35 s pauses after sentences and 0.6 s after beats.
- **Latencies are inflated.** About 20 `claude -p` processes were running at once.
- **Side effect:** an earlier smoke test's `uv run` re-synced ed-u's `.venv`. Nothing in `/Users/luke/Atlas/Projects/ed-u` was edited.

## Why the old lessons felt dry
The research track measured 31 explainer videos from 10 channels. The old lessons already matched the channels on concrete-first teaching, misconceptions, question rate and simple sentences. They differed on these:

| | old ed-u lessons | channel median |
|---|---|---|
| numbers spoken per 100 words | 4.4 / 9.7 | 2.0 |
| "you" per 1,000 words | 2.7–3.0 | 13.2 |
| turns (but/however/instead) per 1,000 words | 3.6–4.0 | 9.0 |
| humour per 10 min | 0 | 2.0 |
| stakes per 10 min | 0 (bisector) | 1.8 |
| seconds a question stays open before it's answered | 10–39 | 101 |

## What was tested
| variant | what it is | calls |
|---|---|---|
| baseline | this morning's `plan.md` | 1 |
| **v1** | `gen/prompts/plan_v1.md`: 11 teaching rules and "writing for the ear" rules, each with its reason | 1 |
| v2 | v1 plus a writers' room: pitch 3 angles, pick one, write | 3 |
| v3 | v2 plus a script doctor: code measures the script, flagged scenes are rewritten, then a fidelity gate reverts meaning changes | 13 |

The six topics were leveraged buyouts, searing, tax brackets, 3D-print warping, sad chords and the derivative.
- **Lenses:** engagement, digestibility and accuracy/depth.
- **Pairs:** all 6 pairings of the four variants, each run in both orders, for 216 judge calls (about $33 notional).
- **What the judge saw:** only the hook and each beat's narration and visual, labelled Script A and Script B.
- **Where it is:** `final/aggregate_judges.py` combines the results into `final/aggregate_judges.json`.

## Results

**Each variant against the other three, over 6 topics (win-loss-tie):**

| | engagement | digestibility | accuracy/depth | all | net | 1st on |
|---|---|---|---|---|---|---|
| baseline | 1-16-1 | 4-9-5 | **11-5-2** | 16-30-8 | −14 | 0 |
| **v1** | **13-2-3** | **14-0-4** | 7-6-5 | **34-8-12** | **+26** | 4 (buyouts, searing, warping, chords) |
| v2 | 9-5-4 | 4-8-6 | 3-11-4 | 16-24-14 | −8 | 1 (tax) |
| v3 | 8-8-2 | 3-8-7 | 7-6-5 | 18-22-14 | −4 | 1 (derivative) |

**v1 head to head (topics won / lost / tied):**

| | engagement | digestibility | accuracy/depth |
|---|---|---|---|
| vs baseline | 6/0/0 | 5/0/1 | 2/3/1 (lost tax, warping, derivative) |
| vs v2 | 3/1/2 | 4/0/2 | 3/2/1 |
| vs v3 | 4/1/1 | 5/0/1 | 2/1/3 |

**Why v1 won, from the judges' reasons:**
- **Real stakes and people:** KKR buying RJR Nabisco; Priya's grey steak; Maya weighing a raise; Zeno's arrow against a speeding ticket.
- **One image carried through:** "hand the mortgage to the house"; a smiling face slid down the page.
- **The tempting guess fails on screen:**
  - Slide the chord down a fret and it is "still smiling".
  - The "searing seals in the juices" myth fails on the scale; 14 of 36 searing reasons cited it.
- **Figures stay on screen** while the narration speaks fractions.

**Where v1 was weaker:**
- **Accuracy and depth.**
  - Tax had two real errors: s3b4 says a bracket's tax is unchanged when it rises from $7,600 to $8,000, and a −$3,000 brace spans $14,600 of the scale.
  - Searing overstates "no amount of simmering".
  - The derivative says "secant" only once and switches example four times.
- **Colours used as names**, e.g. "the gold firm… the blue lenders": 26.5 and 27.1 colour words per 1,000 on buyouts and tax, against baseline's 10.0 and 19.1.

**Narration metrics (medians over 6 topics, `final/metrics_judged.json`):**

| | baseline | v1 | v2 | v3 |
|---|---|---|---|---|
| words (min at 150 wpm) | 1032 (6.9) | 1061 (7.1) | 1120 (7.5) | 1208 (8.1) |
| numbers spoken per 100 words (channels 1.6) | 5.75 | **1.28** | 1.48 | 1.48 |
| "you" per 1,000 (channels 13.2) | 6.1 | 8.3 | 9.9 | 13.8 |
| questions per min (channels 0.67) | 0.59 | 1.05 | 1.02 | 1.04 |
| colour words per 1,000 | 9.2 | 11.2 | 23.8 | 25.8 |
| stock phrases per 1,000 | 1.85 | 0 | 0 | 0 |
| lexical targets failed | 7.5 | 6 | 5.5 | **3.5** |

- v3 passed the most lexical targets and still placed third, so these metrics are proxies, not a gate.
- Spoken numbers fell 78% under v1.

**Writing-call cost (medians):**
- baseline: 148 s, $0.31
- v1: 251 s, $0.52
- v2: 363 s summed, $0.79, which is +112 s and +$0.27 over v1
- v3: v2 plus 10 calls, about 64 s wall and $0.61

**Render check (`render/`)**, scene 1 of buyouts and searing rendered through ed-u's real stages:
- **Continuity improved under v1.** The share of objects kept from one beat to the next rose from 0.46 to 0.82 (searing) and 0.43 to 0.65 (buyouts).
- **Blind visual judge:** v1 won buyouts in both orders; searing was a tie.
- **v1 put too much text on screen**, which produced the `scene.md` change below.
- **That change won 4 of 5 blind A/B comparisons.** On buyouts v1, text objects per beat end fell from 8.8 and 8.1 to 6.2 and 6.3. All 18 codegens rendered without repairs.

## What to adopt (`adopt/`)
- **`plan.md`** (diff: `plan.md.diff`): v1 merged into today's file.
  - v1's rules are kept, with their wording and reasons.
  - Kept today's caption and 20-word sentence rules, and dropped v1's 25–30-word rhythm rule. It conflicts with `schemas.py` `MAX_SENTENCE_WORDS = 20`, and no variant reached the rhythm target anyway (best 6.4 against 7).
  - "Point at the picture by what it is, not its colour", instead of v1's "by colour or position in 3 of 4 beats".
  - "Show the mechanism; the story serves it": every learning-goal idea is shown and named with its standard term. This targets v1's losing lens.
  - One running example and one analogy.
  - The hook must not give the answer away.
  - Real people, companies and figures must be in `sources`.
  - Added after validation, untested: "each `sentences` entry is exactly one sentence". All 23 structural problems in the adopt run were two sentences in one entry. The version that was actually validated is `final/validate/plan_as_validated.md`.
- **`scene.md`** (`scene.md.diff`): the render-tested rules, ported to today's sentence-synced file.
  - The picture stays up until its beat ends.
  - Titles and tags count toward the 6-text budget and are cut first.
- **`critique.md`** (`critique.md.diff`), untested:
  - An unsourced story or real-world figure is `must_fix`.
  - A hook that gives the answer away, or a learning goal whose mechanism is never shown, is `must_fix`.
  - Coordinates read aloud are `must_fix`.
  - `nice_to_have`: arithmetic or more than 2 numbers spoken in one sentence, colours used as names, stock phrases.
  - One line tells the critic to leave the conversational voice alone.

## Validation of the ported `plan.md` (`final/validate.py`)
Setup: today's `plan.md` ("current") against the adopted one, same 6 topics, claude-opus-5-5 at high effort, web off, with production's structural fix-up.
- **Generation:** 12 of 12 scripts written, 0 failed calls.
- **Fix-ups needed:** adopt on 5 of 6 topics, current on 3 of 6.
- **Cost of the write call:**
  - current: 134 s, $0.32
  - adopt: 190 s, $0.45
  - each fix-up: about 50 s, $0.22

| median | current | adopt | judged v1 |
|---|---|---|---|
| words | 759 | 790 | 1061 |
| numbers spoken per 100 words | 6.47 | 2.20 | 1.28 |
| "you" per 1,000 | 8.45 | 9.65 | 8.25 |
| turns per 1,000 | 4.4 | 7.4 | 7.1 |
| questions per min | 0.55 | **1.35** | 1.05 |
| colour words per 1,000 | 2.6 | **0.0** | 11.2 |
| stock phrases per 1,000 | 1.95 | 0 | 0 |

- **Blind judge:** not run; blocked by the 429.
- **My own non-blind read** (hypothesis-grade: same model family, and I wrote the prompt):
  - The adopt scripts keep v1's moves: pension-fund stakes, a rental-house analogy, the coworker's "cliff" failing on screen, and dry asides.
  - Colour naming is gone, and the derivative names secant, limit and tangent.
  - Arithmetic I spot-checked in tax and the derivative is consistent.
- **Watch items:**
  - Adopt asks 1.35 questions per minute, above its own "about one a minute" rule.
  - Sentence-length spread is 2.7, a flat rhythm under the 20-word cap.
  - Today's `plan.md` already beats this morning's baseline on openings, so the adopt-vs-current margin is still unmeasured.
- **To finish after 8:10 pm ET:**
  `cd .../script-quality/final && env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN uv run --no-sync --project /Users/luke/Atlas/Projects/ed-u python validate.py judge && python3 validate.py report`
  This writes `final/validate/report.json` from 108 calls: current vs adopt, v1 vs adopt, current vs v1.

## What not to adopt
- **The v2 writers' room.** It ranked below v1 overall and head to head. Its one win (tax) came from real stakes, which the prompt now asks for.
- **The v3 script doctor.** It made scripts 6–11% longer, raised colour naming, and added label-reading lines. v1 beat it 4-1 on engagement and 5-0 on digestibility. In the smoke test, one doctor edit made the narrator endorse the misconception; the fidelity gate caught it.
- **Lexical targets as a gate.** They are fine for diagnosis, but they don't predict judge wins.
- **Colour-based pointing and the "3 of 4 beats" quota.**
- **v1's rhythm rule.**
- **The wider `scene.md` rewrite.** It went 2-2-2 in blind A/B, against 4-1-0 for the narrow version adopted.

## Next tests
1. **Watch the renders yourself.** Buyouts and searing scene 1, baseline and v1, are in `render/runs/`. About 10 minutes of human judgement answers the self-preference worry.
2. **Finish the validation judge** with the command above.
3. **Run one full production lesson with the adopted prompts** (web research, critique, revise) on tax. It is where v1 made errors, so it shows whether the critique catches them without flattening the voice.
4. **Test longer holds.** hypothesis: 0.8 s beat gaps and 2 s holds after reveals would help. Only the `narration.py` constants change.

## The first minute of narration, side by side (about 140–160 words, roughly 60 s)

**Leveraged buyouts, baseline:**
> A buyer pays 100 million dollars for a company but puts in only 30 million of its own. Five years later it sells for 132 million, yet the buyer walks away with 92 million. How? Let's build that deal from scratch. Here is our company, drawn as a teal block, and each year it earns 10 million dollars of profit. In our simplified example, buyers value this company at ten times its yearly earnings, so the price is 100 million dollars. That number ten is called the multiple. The buyer here is a private equity firm. Instead of paying the whole price itself, it puts in just 30 million dollars. That slice is its equity. The other 70 million is borrowed from lenders, such as banks. Funding a purchase mostly with borrowed money like this is what makes the deal a leveraged buyout.

**Leveraged buyouts, v1 (the judged winner):**
> In 1988, the investment firm KKR bought RJR Nabisco, the maker of Oreo cookies and Camel cigarettes, for about $25 billion. Very little of that money was KKR's own. Most of it was borrowed, which made the deal a giant bet. If the company did well, KKR's small pot of money could multiply. If it stumbled, a huge food and tobacco business would be buried in debt. So who actually owes all that borrowed money? You'd probably say KKR, the same way you owe your own car loan. To see it clearly, let's shrink the deal to a simplified, made up example. Here is a bakery chain for sale at $100 million. A buyout firm puts in $30 million of its own cash. That gold slice on top is the firm's equity, and it buys ownership of the entire bakery.

"That gold slice" is the colour-as-name habit the adopted prompt removes.

**Leveraged buyouts, adopted `plan.md` (not yet judged):**
> A firm puts $30 million into a deal and buys a $100 million company. Five years later, it walks away with about three times its money. So where did the other $70 million come from? And who has to pay it back? The answer matters to more than the firm. Pension funds put workers' retirement savings into deals like this. And the company's own staff live with whatever the deal leaves behind. Here the company is a chain of car washes with a steady yearly profit. The seller asks ten times that profit. You can see the firm's own money filling the top slice of the price. That slice is the equity, the owner's stake. Lenders fill the rest with a loan, called the debt. It's more than twice the size of the equity.

**Sad chords, baseline:**
> Strum an E major chord, then lift a single finger off the G string. The chord turns into E minor, and suddenly it sounds sad. What did that one finger actually change? Here is that chord as a diagram. The six horizontal lines are the strings, highest string on top, and the vertical lines are the frets. The dots are your fingers: two on the second fret, one on the first fret of the G string. The little circles on the left mean those strings ring open. Each fret raises a string's pitch by the smallest step in Western music, called a semitone. One fret, one semitone. So lifting that finger lowered one note by exactly one semitone. Every other note in the chord stayed exactly where it was. A tiny change with a big mood shift. To understand it, we need to know what job that note was doing inside the chord.

**Sad chords, v1:**
> Hold an E major chord and strum it. Now lift the finger on the G string, the one nearest the nut, and strum again. Bright has turned gloomy. Picture a friend at a campfire asking for something sad, while every shape you know sounds cheerful. Songwriters face this all the time. So what would you have to change to make a chord sad? Sad music sounds low and heavy, right? So let's slide every note of the chord down a fret and see if it darkens. But what comes out is still bright and happy, just lower. It's like sliding a smiling face down the page. It's still smiling. Look at the spaces between these white dots, before and after the slide. Everything moved together, so every gap kept exactly the same size. Which means height was never the point. The mood lives in the spacing inside the chord, and that lifted finger must have changed it.

## Files
All paths are under `/private/tmp/claude-501/-Users-luke-Atlas-Projects-ed-u/a75e8904-63bc-4245-9a14-7ac0ff0fd8b8/scratchpad/script-quality/`:
- `samples.md` — the six judged v1 scripts, narration only; the one narration error is annotated
- `adopt/plan.md`, `adopt/critique.md`, `adopt/scene.md` — the prompts to adopt
- `adopt/plan.md.diff`, `adopt/critique.md.diff`, `adopt/scene.md.diff` — their diffs against the snapshots
- `adopt/base/` — the 16:32 snapshots the diffs apply to
- `final/aggregate_judges.py` → `final/aggregate_judges.json`
- `final/collect_metrics.py` → `final/metrics_judged.json`
- `final/validate.py` → `final/validate/` (12 scripts, `plan_as_validated.md`; `report.json` appears once the judge runs)
- `final/validate_gen.log`, `final/validate_judge.log` — the logs, including the 429 errors
- `final/make_samples.py` — the script that writes `samples.md`

---

# Appendix: render check (verbatim from the render-check agent)

**Visual check of the winning script variant (v1) against baseline, plus a tested scene.md fix**

v1 is the overall winner. On the two topics I rendered, its first scenes look better on LBO and are mixed on searing. I recommend a narrow scene.md change (diff below). It won 4 of 5 blind visual comparisons against the current prompt.

**Deviations and gaps (read these first)**
- **Voice:** `OPENAI_API_KEY` is set but OpenAI rejected it with a 401, so narration used `EDU_TTS=say`. The scratch copy's `tts.py` ignores `config.TTS_SAY_RATE`, so in the copy only I made it pass `-r 110`. On a 40-word sentence, default `say` ran at 231 words per minute and `-r 110` at 178. This changes scene timing only.
- **Missing plan fields:** the judged scripts have no color roles, shared setup or checkpoints. I filled color roles and shared setup with one identical extraction call per script (`render/roles.md`), cached so every condition got the same ones. Checkpoints are empty, so no prediction pauses appear in the briefs.
- **Frame QA was not run**, because your stage list stops at the render. In production, frame QA might fix some of the defects below.
- **Sample sizes are small:** one codegen sample per condition, except LBO v1, which has two under each prompt.
- **The judge is the same model family as the writer.** It saw only beat-end frames, so it could not judge motion.
- **My rejected first attempt (v2) borrowed its examples from the test scenes**, which may have flattered its text numbers. The recommended version (v3) uses neutral examples.
- Nothing was written in `/Users/luke/Atlas/Projects/ed-u`.

**1. Overall winner: v1**

Totals across 6 topics and 3 lenses (W-L-T = wins-losses-ties):

| variant | engagement | digestibility | accuracy/depth | all W-L-T | net | mean | 1st in |
|---|---|---|---|---|---|---|---|
| baseline | 1-16-1 | 4-9-5 | **11-5-2** | 16-30-8 | −14 | 7.13 | 0 of 6 |
| **v1** | **13-2-3** | **14-0-4** | 7-6-5 | **34-8-12** | **+26** | **7.82** | 4 of 6 |
| v2 | 9-5-4 | 4-8-6 | 3-11-4 | 16-24-14 | −8 | 7.36 | 1 (tax) |
| v3 | 8-8-2 | 3-8-7 | 7-6-5 | 18-22-14 | −4 | 7.40 | 1 (derivative) |

- v1 is also the simplest improved pipeline: one writing call with a different prompt.
- It never lost on digestibility.
- The trade-off: baseline still leads on accuracy and depth.

**2. Frame-by-frame comparison: first scene, baseline vs v1, current scene.md**

I rendered all 4 scenes at 1080p60 through the real stages (TTS, codegen, static check, sandboxed probe, repair loop, render). All rendered on the first attempt with no repairs.

*Searing, baseline (8 beats, 96 s)*
- Beat 1: a boiled steak in a pot of water next to a pan steak with purple strips.
- Beat 2: adds a "?" and a caption sentence.
- Beat 3: the steak scales up and fades, then a row of teal "amino acids" dots appears. The food never returns in this scene.
- Beat 4: the "reactive end" label sits in the caption band, about 4 units away from its dot, on a long leader line.
- Beats 5–8: bonding with heat squiggles, a branching tree, labels, and an "amino acid + sugar + heat → new compounds" row.
- Overall: a clean chemistry diagram, but 5 of 8 frames have no food in them.

*Searing, v1 (6 beats, 67 s)*
- Beat 1: two identical grey blocks. The "seared" one differs only by thin purple edge lines. The "deep brown crust" in the narration is not visible. This is the weakest frame of all the scenes.
- Beat 2: "$40 of beef" tag and a "?".
- Beat 3: a shell outline with droplets and arrows, labelled "seals in juices?".
- Beat 4: two equal "juice lost" bars, and a red X through the claim. The myth is broken on screen.
- Beats 5–6: the crust is highlighted, then "roasted / nutty / savoury" appears, crowded against the right edge of the frame.

*LBO, baseline (7 beats, 80 s)*
- Beat 1: the end frame is black. The puzzle bars (100M to 132M, 30M to 92M) fade out before the narrator asks "How?".
- Beat 2: a small "Company" square with a sentence label, "Earnings: 10M per year".
- Beats 3–5: a stacked bar of equity on top of debt, with an "illustrative numbers" tag that stays for the rest of the scene.
- Beat 6: three crossing labelled arrows run over the "Debt 70M" label, with 9 prose labels on screen.
- Beat 7: "30M" repeated right next to "Equity 30M".

*LBO, v1 (9 beats, 104 s)*
- Beat 1: a $25B bar that is almost all blue, with a thin gold "KKR's money" slice. The proportion itself carries the fact.
- Beat 3: a dashed "owes?" arrow from the debt to KKR puts the wrong guess on screen.
- Beats 4–7: Firm → owns → Bakery Co. → owes → Lenders, with the stacked bar alongside. Beat 7 ends with 15 text objects on screen.
- Beat 8: a house linked to the bar by lines for down payment, mortgage and rent.
- Beat 9: the "mortgage" label slides onto the house ("hand the mortgage to the house"), so the reveal happens on screen.
- Defects: 6 of 9 end frames break the 6-text limit, and the "$30M"/"$70M" labels touch the bar's edge.

**3. Did the visuals improve with v1?**

Measured with `render/measure.py` and `textload.py`:

| | searing baseline | searing v1 | LBO baseline | LBO v1 |
|---|---|---|---|---|
| Objects carried over from the previous beat | 0.46 | **0.82** | 0.43 | **0.65** |
| Words of on-screen text per beat end | 7.1 | **4.8** | 9.7 | 10.7 |
| Text objects per beat end | 3.5 | 3.3 | 4.7 | 8.8 |
| Empty end frames | 0 | 0 | 1 | 0 |

The blind visual judge, run in both A/B orders:
- **LBO:** v1 wins overall in both orders.
- **Searing:** the two orders disagreed, so it is a tie. v1 wins continuity and clutter; baseline wins on matching the narration. Both orders pointed out that v1's crust is not brown.

So the better script gives more continuous, story-led visuals. On LBO it also gives more on-screen text.

**4. Recommended scene.md diff (tested)**

```diff
@@ Beats section, after "Show each thing as the narration mentions it..."
+- The picture a beat talks about stays up until that beat ends. Remove or replace old objects at the start of
+  the next beat, never as the last animation of a beat, even when the brief says something fades "at the end of
+  the beat". No beat ends on an empty stage.
@@ rule 4
-4. **Short text.** At most about 6 words per line and 6 text objects on screen at once. On-screen text labels
-   and summarizes; it never repeats the narration sentence. Prefer a labeled picture to a sentence.
+4. **Short text.** At most about 6 words per line and 6 text objects on screen at once, counting titles, tags
+   and formulas. Spend that budget on the labels the current narration needs, and keep the ones that name the
+   objects and relations it is talking about (which curve is which, what an arrow means). Cut standing chrome
+   first: a title, or a tag such as "illustrative" or "not to scale", goes after the beat that introduced it,
+   and each object gets one label (`slope 2`, not `2` beside `slope = 2`). On-screen text labels and
+   summarizes; it never repeats the narration sentence. Prefer a labeled picture to a sentence.
```

Evidence from 5 new renders on the same briefs as the current-prompt renders:
- **LBO v1:** text objects per beat end fell from 8.8 and 8.1 to 6.2 and 6.3, the worst frame from 15 to 10, and frames over the 6-text limit from 6 and 5 of 9 to 2 and 2.
- **LBO baseline:** the black end frame of beat 1 is fixed (it now shows the puzzle), and no frame is over the limit (was 2).
- **Blind A/B against the current prompt:** 4 wins, 1 loss, 0 ties. The loss is searing baseline, where the new code dropped the "boiled"/"seared" labels that the current code had added on its own.
- All 18 codegens across every condition rendered with no repairs, so the change did not hurt reliability.

**What I tried and rejected (v2, a wider version):** it added a "keep the stage / zoom" recipe, a "physical things look like themselves" rule, and "label only what the narration names".
- Blind A/B: 2 wins, 2 losses, 2 ties. It removed labels that carry the key relations ("owns 100%", "owes"), which hurt legibility with the sound off.
- The zoom recipe had no effect: the zoom still scaled, faded and cut to a new picture, and continuity moved by at most 0.04.
- The look rule changed 0 of 4 renders. The brief's shared setup explicitly says both slices are GREY at 0.8 opacity, and codegen follows it.

**5. The physical-look problem belongs in plan.md, not scene.md**

`plan_v1.md` says "Represent real-world things abstractly" and "Name each object's color by its color role", and the color roles allow only 7 palette colors, none of them brown. I added one rule after that bullet (in `render/gen_look.py`): a physical object's body may use a natural color such as `DARK_BROWN`, `GREY_BROWN` or `MAROON`. I regenerated the searing script with it once.
- The new visual spec asks for a MAROON steak with a DARK_BROWN crust next to a GREY_BROWN slab.
- The beat-1 render now shows the brown-versus-grey contrast at a glance.
- Hypothesis: that this generalises. It is one sample, and the whole script changed with it.

Motion was not a clear problem: 55–66% of each scene is moving, and I have no benchmark from real explainers to compare against.

Everything is in `/private/tmp/claude-501/-Users-luke-Atlas-Projects-ed-u/a75e8904-63bc-4245-9a14-7ac0ff0fd8b8/scratchpad/script-quality/render/`:
- `prompts/scene_v3.diff` (recommended), `prompts/scene_v3.md`, `prompts/scene_v2.diff` (rejected)
- `measure_all.json`, `judge/*.json` (blind visual verdicts with reasons), `sheets/*.png` (contact sheets of beat-end frames)
- `data/lessons/<topic>_<variant>_<tag>/scenes/s1/` (each scene's code, `render.mp4`, `frames/`, `brief.txt`, `measure.json`)
- Scripts: `aggregate.py`, `drive.py`, `measure.py`, `textload.py`, `judge_visual.py`, `gen_look.py`
