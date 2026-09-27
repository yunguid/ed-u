/** Client functions and types for the practice ladder and upload routes (edu.api.practice, edu.api.uploads). */
import { ApiError, call } from '../api.ts'

export type Rung = 'basics' | 'advanced' | 'assignment'
export type UploadKind = 'image' | 'pdf' | 'spreadsheet' | 'text'

/** learner_view(spec): all the learner sees of an Apply/Project task before grading. */
export type TaskView = {
  title: string
  level: 'apply' | 'project'
  task: string
  why_it_matters: string
  estimated_minutes: number
  materials: string[]
  data: { name: string; label: string; value: number; unit: string }[]
  provided_files: { filename: string; media_type: string; content: string }[]
  numeric_fields: { id: string; label: string; unit: string }[]
  text_prompt: string
  text_required: boolean
  uploads: { id: string; label: string; kinds: UploadKind[]; required: boolean; max_files: number }[]
}

/** A numeric field checked by code; expected only once the solution is open (a pass, or asked for). */
export type NumberCheck = { id: string; ok: boolean; expected?: number }
/** What the server shows of an assignment grade: never the rubric or per-criterion verdicts. */
export type TaskGrade = {
  score: number
  passed: boolean
  feedback: string
  next_step: string
  submission_notes: string[]
  addressed_to_grader: boolean
  model_called: boolean
  numbers: NumberCheck[]
}
export type Attempt = {
  id: number
  item_id: number
  status: 'grading' | 'graded' | 'failed'
  score: number | null
  passed: boolean | null
  error: string | null
  created_at: number
  graded_at: number | null
  answer: { text?: string; numbers?: Record<string, string>; uploads?: string[]; choice?: number }
  meta: { via?: 'voice' | 'typed'; assisted?: boolean; hints_seen?: number }
  grade: TaskGrade | Record<string, unknown> | null
  /** The uploads this answer sent (answer.uploads), as POST /api/uploads described them. */
  files: Upload[]
}
export type SetItem = {
  id: number
  local_id: string
  kind: 'prediction' | 'mcq' | 'written' | 'assignment'
  prompt: TaskView | Record<string, unknown>
  attempts: Attempt[]
  hints_shown: string[]
  reveal: { reference_solution?: string; reference_answer?: string; correct_choice?: number; feedback?: string[] } | null
}
export type SetResult = { passed: boolean; score?: number; attempt_id?: number; mcq_accuracy?: number | null }
export type PracticeSet = {
  id: string
  node_id: number
  rung: Rung
  lesson_id: string | null
  items: SetItem[]
  result: SetResult | null
}
export type Upload = { id: string; kind: UploadKind; name: string; bytes: number; preview: string | null; warnings: string[] }
export type Submitted = { id: number; status: 'grading'; numbers: NumberCheck[] }

export const practice = {
  /** Starts a practice job that writes a new Apply (advanced) or Project (assignment) set; 409 without a ready concept lesson. */
  request: (nodeId: number, rung: 'advanced' | 'assignment') =>
    call<{ job_id: string }>('POST', `/api/nodes/${nodeId}/practice`, { rung }),
  set: (id: string) => call<PracticeSet>('GET', `/api/sets/${id}`),
  attempt: (id: number) => call<Attempt>('GET', `/api/attempts/${id}`),
  /** 202: graded in the background, then an `attempt` event; 422 with a reason when the answer cannot be graded as entered. */
  submitTask: (
    itemId: number,
    body: { answer: { text: string; numbers: Record<string, string> }; upload_ids: string[]; via: 'voice' | 'typed' },
  ) => call<Submitted>('POST', `/api/items/${itemId}/attempts`, body),
  /** The next hint; 404 when none are left. */
  hint: (itemId: number) => call<{ n: number; hint: string }>('POST', `/api/items/${itemId}/hints`),
  /** 409 before a graded attempt; afterwards, later passes are assisted and do not pass the set. */
  solution: (itemId: number) => call<{ reference_solution: string }>('POST', `/api/items/${itemId}/solution`),
  /** The raw file as the body; the server decides the kind from its bytes (415 unsupported, 413 too large, 422 refused). */
  upload: async (file: File): Promise<Upload> => {
    const res = await fetch(`/api/uploads?name=${encodeURIComponent(file.name)}`, {
      method: 'POST',
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      body: file,
    })
    const body = await res.json().catch(() => null)
    if (!res.ok) throw new ApiError(res.status, typeof body?.detail === 'string' ? body.detail : `${res.status} ${res.statusText}`)
    return body as Upload
  },
}
