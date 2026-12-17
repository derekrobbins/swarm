// What the pages work out from a project's items and its machine. Nothing here names a state,
// kind or command: they all come from the payloads.

import type { Item, Machine, ProjectView } from "./types"

/** How many label colours there are: `--color-label-0` to `--color-label-7`. */
export const LABELS = 8
/** How many of a terminal state's items the board shows, newest first. */
export const TERMINAL_SHOWN = 5

/** Finished items are in a terminal state; under way, claimed by a worker and not finished; the rest are resting. */
export function counts(items: Item[]): { underWay: number; resting: number; finished: number } {
  const finished = items.filter((i) => i.finished).length
  const underWay = items.filter((i) => i.claimed && !i.finished).length
  return { underWay, resting: items.length - finished - underWay, finished }
}

/** A kind's label colour, 0 to 7: its place among the machine's kinds, so that one machine's
 *  kinds differ while the colours last; a kind the machine lacks, by a hash of its name (CRC-32,
 *  as the server-rendered pages used). Either way one kind has one colour on every page. */
export function kindColor(kind: string, machine: Machine): number {
  const place = machine.kinds.indexOf(kind)
  return (place >= 0 ? place : crc32(kind)) % LABELS
}

/** A fact's name as a label: its underscores as spaces. */
export function factLabel(name: string): string {
  return name.replaceAll("_", " ")
}

export function needsYou(n: number): string {
  return n === 1 ? "1 needs you" : `${n} need you`
}

export type BoardColumn = {
  state: string
  terminal: boolean
  /** Every item in the state, in the project's order. */
  items: Item[]
  /** The items the column shows: all of them, or a terminal state's newest few. */
  shown: Item[]
  /** How many of `items` the column does not show. */
  hiddenCount: number
}

/** A project's items in one column per state: the machine's order with its terminal states
 *  last, and a state the machine lacks but items are in after the machine's non-terminal ones
 *  (when the machine has no states at all, because the configuration cannot be read, a state
 *  whose items are finished counts as terminal).
 *  A state with no items is left out unless `showEmpty`. */
export function boardColumns(project: ProjectView, machine: Machine, showEmpty: boolean): BoardColumn[] {
  const states = new Map<string, boolean>(machine.states.map((s) => [s.name, s.terminal]))
  // A machine that cannot be read has no states: then a state is terminal when its items are finished.
  const unread = machine.states.length === 0
  for (const i of project.items) if (!states.has(i.state)) states.set(i.state, unread && i.finished)
  const ordered = [...states].filter(([, terminal]) => !terminal).concat([...states].filter(([, terminal]) => terminal))
  const columns: BoardColumn[] = []
  for (const [state, terminal] of ordered) {
    const items = project.items.filter((i) => i.state === state)
    if (!items.length && !showEmpty) continue
    const shown = terminal ? [...items].sort((a, b) => b.number - a.number).slice(0, TERMINAL_SHOWN) : items
    columns.push({ state, terminal, items, shown, hiddenCount: items.length - shown.length })
  }
  return columns
}

let table: Uint32Array | undefined

function crc32(text: string): number {
  if (!table) {
    table = new Uint32Array(256)
    for (let n = 0; n < 256; n++) {
      let c = n
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
      table[n] = c >>> 0
    }
  }
  let crc = 0xffffffff
  for (const byte of new TextEncoder().encode(text)) crc = table[(crc ^ byte) & 0xff] ^ (crc >>> 8)
  return (crc ^ 0xffffffff) >>> 0
}

/** How many characters of the request's first line the server takes as a title it lacks. */
export const TITLE_WIDTH = 80

/** An item's title as the pages show it. The server's title is the item's own title or its
 *  request's first line, either cut to `TITLE_WIDTH` code points (`items.item_label`). It was cut
 *  only when it is exactly that long and the request's first line is longer and begins with it;
 *  then it ends with "…", so it reads as cut. */
export function shownTitle(item: { title: string | null; request: string }): string {
  const title = item.title ?? ""
  // Python's str.splitlines boundaries.
  const firstLine = item.request.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)[0]
  const cut = [...title].length === TITLE_WIDTH && [...firstLine].length > TITLE_WIDTH && firstLine.startsWith(title)
  return cut ? `${title.trimEnd()}…` : title
}
