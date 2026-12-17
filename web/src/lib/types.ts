// The payloads of Swarm's /api/ endpoints (src/swarm/web/api.py), with the Python key names
// kept as they are. A fact's value is whatever JSON the configuration put there.

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json }

/** A command an item waits on: the operator answers it with text or one of its choices. */
export type Awaiting = {
  command: string
  yes_no: boolean
  choices: Json | null
  shows: Record<string, Json>
}

/** Why an item needs the operator: it stalled, waits on a command, or rests in a state that asks for them. */
export type Attention = {
  why: "stalled" | "command" | "state"
  text: string | null
  shows: Record<string, Json>
}

/** An item as `swarm status` lists it. */
export type Item = {
  number: number
  title: string
  request: string
  kind: string | null
  impact: number | null
  state: string
  parent_number: number | null
  claimed: boolean
  stalled: boolean
  stalled_reason: string | null
  awaiting: Awaiting | null
  marks: string[]
  finished: boolean
  attention: Attention | null
}

export type MachineCommand = {
  name: string
  help: string
  effect: "create" | "set" | "move"
}

export type MachineState = {
  name: string
  terminal: boolean
}

/** A project's kinds, states and commands in its configuration's order; all empty when it cannot be read. */
export type Machine = {
  kinds: string[]
  states: MachineState[]
  commands: MachineCommand[]
}

export type ProjectView = {
  project: string
  folder: string
  items: Item[]
  error: string | null
  machine: Machine
}

export type HomeData = {
  seq: number
  lines: string[]
  attention: number
  projects: ProjectView[]
}

export type ProjectData = {
  seq: number
  attention: number
  project: ProjectView
  /** What removing deletes, as Swarm says it: keeping the folder, and deleting it too. */
  removal_notice: string
  removal_notice_deleting: string
}

export type TransitionEvent = {
  at: string
  type: "transition"
  from: string | null
  to: string
  detail: string | null
}

export type RunEvent = {
  at: string
  type: "run"
  state: string
  skill: string
  runs_on: string
  model: string | null
  server: string | null
  attempt: number
  outcome: string | null
  inputs: string | null
  result: Json
  error: string | null
  log: string | null
  ended_at: string | null
  detail: string
}

/** Anything else that happened to an item, such as an answer or a retry, named by its `type`. */
export type NoteEvent = {
  at: string
  type: string
  detail: string | null
}

export type HistoryEvent = TransitionEvent | RunEvent | NoteEvent

export type Finding = {
  id: number
  run_id: number | null
  field: string
  claim: string
  source: string
  quote: string
  kept: number
  reason: string | null
  created_at: string
}

/** An item's history; `events` is oldest first. */
export type History = {
  item: { project: string; number: number; title: string | null; request: string; state: string }
  facts: Record<string, Json>
  findings: Finding[]
  children: number[]
  blockers: number[]
  events: HistoryEvent[]
}

export type ItemData = {
  seq: number
  attention: number
  project: ProjectView
  entry: Item
  history: History
}

export type PollData = {
  seq: number
  lines: string[]
  attention: number
}
