import { percent, type FinalResult, type Verdict } from '../api.ts'

/** The lesson gate's thresholds (docs/architecture.md, Mastery). */
export const GATE_CHECK_ACCURACY = 0.75
export const PASS_SCORE = 0.7

export type VerdictView = { label: string; tone: 'good' | 'bad' | 'unclear' | 'neutral'; note: string | null }

export function verdictView(v: Verdict): VerdictView {
  if (v.verdict === 'met' && !v.counted)
    return {
      label: 'Not counted',
      tone: 'neutral',
      note:
        v.kind === 'misconception'
          ? 'The grader quoted words that are not in your answer, so this is not held against you.'
          : 'The grader quoted words that are not in your answer, so this earns no credit.',
    }
  if (v.verdict === 'unclear') return { label: 'Unclear', tone: 'unclear', note: null }
  const met = v.verdict === 'met'
  if (v.kind === 'misconception') return met ? { label: 'Present', tone: 'bad', note: null } : { label: 'Avoided', tone: 'good', note: null }
  return met ? { label: 'Met', tone: 'good', note: null } : { label: 'Not met', tone: 'bad', note: null }
}

/**
 * edu.grading's `" ".join(text.casefold().split())`, with the source span of each output character.
 * Upper- then lower-casing stands in for casefold (it folds ß to ss, as casefold does).
 */
function normalize(text: string): { norm: string; start: number[]; end: number[] } {
  let norm = ''
  const start: number[] = []
  const end: number[] = []
  let gap = false
  let i = 0
  for (const ch of text) {
    const j = i + ch.length
    if (/\s/.test(ch)) gap = norm.length > 0
    else {
      if (gap) {
        norm += ' '
        start.push(i)
        end.push(i)
        gap = false
      }
      const folded = ch.toUpperCase().toLowerCase()
      norm += folded
      for (let k = 0; k < folded.length; k++) {
        start.push(i)
        end.push(j)
      }
    }
    i = j
  }
  return { norm, start, end }
}

/** Where each quote occurs in `text`, matched as the server matches evidence quotes; overlapping spans are merged. */
export function highlightRanges(text: string, quotes: string[]): [number, number][] {
  const hay = normalize(text)
  const ranges: [number, number][] = []
  for (const q of quotes) {
    const needle = normalize(q).norm
    const at = needle ? hay.norm.indexOf(needle) : -1
    if (at >= 0) ranges.push([hay.start[at], hay.end[at + needle.length - 1]])
  }
  ranges.sort((a, b) => a[0] - b[0])
  const merged: [number, number][] = []
  for (const r of ranges) {
    const last = merged.at(-1)
    if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1])
    else merged.push([...r])
  }
  return merged
}

/** Why the lesson gate failed, one sentence per failed condition; empty when it passed. */
export function gateReasons(r: FinalResult): string[] {
  if (r.gate.passed) return []
  const reasons: string[] = []
  const checks = r.gate.mcq_accuracy
  if (checks !== null && checks < GATE_CHECK_ACCURACY)
    reasons.push(
      `Quick checks: ${percent(checks)} right on the first try. Passing needs ${percent(GATE_CHECK_ACCURACY)}, and a check you never answered counts as wrong.`,
    )
  if (!r.passed) {
    if (r.score < PASS_SCORE) reasons.push(`Final answer: ${percent(r.score)}. Passing needs ${percent(PASS_SCORE)}.`)
    const misconceptions = r.verdicts.filter(v => v.kind === 'misconception' && v.verdict === 'met' && v.counted)
    for (const v of misconceptions) reasons.push(`Your answer shows a misconception: ${v.description}`)
    if (r.score >= PASS_SCORE && misconceptions.length === 0) reasons.push('Your answer misses a point the rubric marks as essential.')
  }
  return reasons
}
