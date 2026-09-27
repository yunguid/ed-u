import type { Checkpoint, CheckpointResult, Scene } from '../api.ts'
import type { PracticeSet } from '../practice/api.ts'

/**
 * How far before its time a checkpoint's paused video rests. A checkpoint's time is the end of the beat it follows,
 * which is also the first frame of the next beat (at a scene's end, the next scene's empty stage), and `pauseOnExit`
 * stops a few ms past it (0.8-9.7 ms measured in Chrome 153). 5 ms back lands inside the beat's last frame
 * (16.7 ms long at the pipeline's 60 fps) even with the manifest's times rounded to the millisecond.
 */
const REST_BEFORE = 0.005

/** Where the video rests while checkpoint `c` is asked: on the last frame and caption of the beat it follows. */
export function restTime(c: Checkpoint): number {
  return Math.max(0, c.time - REST_BEFORE)
}

/** The scene whose beat checkpoint `c` follows, so a check at the end of a scene is listed with that scene. */
export function checkpointScene(scenes: Scene[], c: Checkpoint): Scene {
  return scenes.findLast(s => restTime(c) >= s.start) ?? scenes[0]
}

/** Scored (`check`) checkpoints not answered in this viewing, earliest first. Predictions are not scored. */
export function unansweredChecks(checkpoints: Checkpoint[], answered: ReadonlySet<string>): Checkpoint[] {
  return checkpoints.filter(c => c.kind === 'check' && !answered.has(c.id)).sort((a, b) => a.time - b.time)
}

/** The earliest unanswered check at or before `t`: one the playhead reached without its card being answered. */
export function skippedCheck(checkpoints: Checkpoint[], answered: ReadonlySet<string>, t: number): Checkpoint | undefined {
  return unansweredChecks(checkpoints, answered).find(c => c.time <= t)
}

/** What earlier viewings settled, read from the lesson's basics set: each checkpoint's first graded answer (the one
 * the gate counts) and the gate's result once it is decided (null before). */
export type Earlier = { results: Record<string, CheckpointResult>; passed: boolean | null }

export function earlierAnswers(set: PracticeSet): Earlier {
  const results: Record<string, CheckpointResult> = {}
  for (const item of set.items) {
    if (item.kind !== 'mcq' && item.kind !== 'prediction') continue
    const first = item.attempts.find(a => a.status === 'graded')
    if (!first || !item.reveal) continue
    results[item.local_id] = {
      correct: Boolean(first.passed),
      correct_choice: item.reveal.correct_choice!,
      feedback: item.reveal.feedback!,
      first_attempt: true,
    }
  }
  return { results, passed: set.result ? set.result.passed : null }
}
