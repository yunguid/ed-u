/** Client functions and types for the placement routes (edu.api.placements). */
import { call } from '../api'

export type PlacementAction = 'new_subject' | 'attach' | 'deepen' | 'exists' | 'umbrella'
/** What the placements table stores; located and linked are event statuses only. */
export type StoredStatus = 'locating' | 'awaiting_choice' | 'generating' | 'applied' | 'failed' | 'cancelled' | 'undone'
export type PathStep = { id: number; title: string }
/** A subject an umbrella would adopt (or could): total = nodes in its subtree. */
export type SubjectBrief = { id: number; title: string; total: number }

/** placements.decision: the Locate output after code policies, plus the learner's pick and edits. */
export type Decision = {
  action: PlacementAction
  anchor_id: number | null
  topic_title: string
  personal_context: string
  umbrella_child_ids: number[]
  scaffold: string[]
  related_ids: number[]
  alternatives: { action: PlacementAction; anchor_id: number | null; why_not: string }[]
  confidence: number
  rationale: string
  raw_action: PlacementAction | null
  policy: string[]
  /** The alternative being generated; null = the proposal. */
  chosen: number | null
}

/** Preview data for the placement card, computed by the server against the current library. */
export type Card = {
  /** The place being generated (the proposal or the chosen alternative). */
  action: PlacementAction
  topic_title: string
  rationale: string
  confidence: number
  raw_action: PlacementAction | null
  policy: string[]
  chosen: number | null
  /** Root first, ending at the anchor; null for a top-level place. */
  anchor: PathStep[] | null
  scaffold: string[]
  /** Stored on the new branch; editable. */
  personal_context: string
  /** Already stored on the anchor and its ancestors, nearest first. */
  inherited_context: string[]
  proposal: { action: PlacementAction; anchor: PathStep[] | null }
  alternatives: { action: PlacementAction; anchor: PathStep[] | null; why_not: string }[]
  umbrella: { moves: SubjectBrief[]; others: SubjectBrief[] } | null
}

export type PlacementRow = {
  id: number
  kind: 'topic' | 'expand'
  text: string
  status: StoredStatus
  focus_id: number | null
  error: string | null
  decision: Decision | null
  created_at: number
  /** Whether POST /api/placements/{id}/undo would accept it now. */
  undoable: boolean
}
export type PlacementDetail = PlacementRow & { anchor_id: number | null; updated_at: number; card: Card | null }
export type Started = { placement_id: number; job_id: string }
/** 'proposed' or an index into the card's alternatives. */
export type Pick = 'proposed' | number

export const addTopic = (text: string, via: 'voice' | 'typed') => call<Started>('POST', '/api/topics', { text, via })

/** Go one level deeper under a node (text: an optional angle). Returns the running expand of that node if any. */
export const expandNode = (nodeId: number, text = '') => call<Started>('POST', `/api/nodes/${nodeId}/expand`, { text })

export const listPlacements = (limit: number) => call<PlacementRow[]>('GET', `/api/placements?limit=${limit}`)
export const getPlacement = (id: number) => call<PlacementDetail>('GET', `/api/placements/${id}`)

/** 409 unless awaiting_choice, generating (it restarts there) or undone; 422 when the pick does not fit. */
export const choosePlacement = (id: number, pick: Pick, edits: { umbrella_child_ids?: number[]; learner_context?: string } = {}) =>
  call<{ job_id: string }>('POST', `/api/placements/${id}/choose`, { pick, ...edits })

export const cancelPlacement = (id: number) => call<{ ok: boolean }>('POST', `/api/placements/${id}/cancel`)
/** 409 once later work depends on the placement (a lesson on a node it created, a node added under it). */
export const undoPlacement = (id: number) => call<{ ok: boolean }>('POST', `/api/placements/${id}/undo`)
