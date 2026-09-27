# How great teachers talk, and what ed-u's narration changes

Corpus: 17 transcripts, 147k words, 7 teachers: Feynman (Messenger 1–2, Fun to Imagine, FLP ch. 4), 3Blue1Brown
(3 videos), Strang 18.06, Lewin 8.01, Kagan, Bloom, Sandel. Compared against 7 ed-u overview plans and the 6 v1
concept scripts. The scripts in this folder regenerate every table (`analyze.py`, `qstats.py`, `chunks.py`,
`analogy.py`). **Caveat:** lecture caption files split speech at pauses, which shortens those speakers' sentences.
3B1B (scripted narration over animation, the closest format to ed-u) and Feynman's edited transcripts are weighted
highest.

## Key measurements

| | Feynman | 3B1B | lecturers | ed-u plans | ed-u v1 |
|---|---|---|---|---|---|
| sentence words, mean / SD | 25.6 / 18.4 | 24.5 / 13.2 | 11–16 / 8–12 | 10.0 / **2.9** | 11.8 / 5.3 |
| p90 sentence words | 50 | 42 | 21–31 | **14** | 19 |
| sentences over 25 words | 39% | 42% | 5–17% | **0%** | 1% |
| lag-1 autocorrelation of length | +.07 | +.11 | +.07–.17 | −.07 | **−.33** |
| "because" per 1,000 words | 1.3–3.6 across teachers | | | 0.6 | |
| questions per 1,000 words | 2.8 | 3.4 | 5–16 (room management) | 9.4 (a9e0: 15.5) | 7.3 |
| questions starting "So" | 3% | 3% | 2–6% | **41%** | 41% |
| "Surely…?" questions | 0 | 0 | 0 | 12% | 4% |
| question followed by a reframing question | 27% | 26% | 25–36% | 9% | 7% |
| "I" per 1,000 words | 11.6 | 10.4 | 11–38 | **0** | 0 |
| analogy vehicle, share of 150-word windows | 6–19% | 17% | 6–32% | **75%** | 57% |
| Title-Case topic names mid-sentence per 1,000 words | 0–0.6 (people, places, books) | | | 2.7 | |

Clause chunks are 5–9 words for everyone, ed-u included. Teachers join clauses with the word that states the
relation; ed-u splits each clause into its own sentence. 78–91% of teachers' long sentences split at clause
boundaries into caption cues of 100 characters or less.

## Voice guide
1. Let a sentence be as long as its thought: median about 15–20 words, some up to about 35.
2. Keep clauses short (5–9 words) and join them with the word that states the relation: because, which means, so, but.
3. Land a result with a short sentence after a build-up; never alternate short and long mechanically.
4. Few questions, only real ones: about one per scene outside checkpoints; never ask one you won't answer.
5. Before answering a question, often ask it again from a second angle.
6. No "So…?" openers or "Surely X?" strawmen; voice the listener's reasoning in full ("You might say…") and argue with it.
7. The narrator has an "I" and thinks aloud: a hedge or self-correction every 300–500 words ("actually", "I mean", "I think the cleanest way to see it is").
8. Pronouns have jobs, not quotas: "you" for what the listener knows or would guess, "we" for reasoning on screen, "I" for choices.
9. Describe first, then name; or deflate a name the moment it appears.
10. Topic names are not proper nouns: refer to a part by the question it answers, in lowercase; titles only in on-screen labels.
11. One running example; analogies stay local, return at most once to say where they break.
12. Restate the key idea once in new words and flag it ("in other words", "the point is").
13. State the problem in plain words within about 100 words. Overviews lay out parts as a chain of questions, each answer raising the next, and give one or two links real time.

Original example passages written to these rules are in `examples/`.

## Changes to ed-u (adopted)
- Drop the 20-word sentence cap; keep a TTS sanity ceiling of about 40 words. Validate variety instead (warn on a sentence-length SD under about 6 or a p90 under about 20).
- Move the two-line (100 character) limit from writing into caption cue building: split long sentences at clause boundaries.
- Limit a beat by words, not sentence count.
- In plan.md: replace the length, splitting, comma, "you"-rate and question-rate rules with the guide above; unban "in other words"; rewrite the analogy and overview rules; allow one plain sentence stating the question.
