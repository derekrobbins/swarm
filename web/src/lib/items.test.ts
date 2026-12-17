import { describe, expect, it, test } from "vitest"
import { boardColumns, counts, factLabel, kindColor, needsYou, shownTitle } from "./items"
import type { Item, Machine, ProjectView } from "./types"

function item(number: number, fields: Partial<Item> = {}): Item {
  return {
    number, title: `item ${number}`, request: `item ${number}`, kind: null, impact: null, state: "idea",
    parent_number: null, claimed: false, stalled: false, stalled_reason: null, awaiting: null, marks: [],
    finished: false, attention: null, ...fields,
  }
}

const machine: Machine = {
  kinds: ["feature", "bug"],
  states: [
    { name: "idea", terminal: false },
    { name: "done", terminal: true },
    { name: "building", terminal: false },
    { name: "rejected", terminal: true },
  ],
  commands: [],
}

function project(items: Item[]): ProjectView {
  return { project: "app", folder: "/tmp/app", items, error: null, machine }
}

test("counts splits under way, resting and finished", () => {
  const items = [
    item(1, { claimed: true }),
    item(2),
    item(3, { finished: true, state: "done" }),
    item(4, { finished: true, claimed: true, state: "done" }),
    item(5, { stalled: true }),
  ]
  expect(counts(items)).toEqual({ underWay: 1, resting: 2, finished: 2 })
})

test("boardColumns orders by machine, terminal last, unknown after, newest 5 in terminal", () => {
  const done = [1, 2, 3, 4, 5, 6, 7].map((n) => item(n, { state: "done", finished: true }))
  const items = [...done, item(8, { state: "building" }), item(9, { state: "limbo" }), item(10), item(11)]
  const columns = boardColumns(project(items), machine, false)
  expect(columns.map((c) => [c.state, c.terminal])).toEqual([
    ["idea", false], ["building", false], ["limbo", false], ["done", true],
  ])
  const doneColumn = columns[3]
  expect(doneColumn.items.map((i) => i.number)).toEqual([1, 2, 3, 4, 5, 6, 7])
  expect(doneColumn.shown.map((i) => i.number)).toEqual([7, 6, 5, 4, 3])
  expect(doneColumn.hiddenCount).toBe(2)
  expect(columns[0].shown.map((i) => i.number)).toEqual([10, 11])
  expect(columns[0].hiddenCount).toBe(0)
})

test("boardColumns shows empty states only when asked", () => {
  const columns = boardColumns(project([item(1)]), machine, true)
  expect(columns.map((c) => c.state)).toEqual(["idea", "building", "done", "rejected"])
  expect(columns[1].items).toEqual([])
  expect(boardColumns(project([item(1)]), machine, false).map((c) => c.state)).toEqual(["idea"])
})

test("kindColor is the kind's place in the machine", () => {
  expect(kindColor("feature", machine)).toBe(0)
  expect(kindColor("bug", machine)).toBe(1)
})

test("kindColor is stable for an unknown kind", () => {
  const colour = kindColor("chore", machine)
  expect(colour).toBe(kindColor("chore", { ...machine, kinds: [] }))
  expect(Number.isInteger(colour) && colour >= 0 && colour < 8).toBe(true)
  // the same colour the server-rendered pages gave it: zlib.crc32(b"chore") % 8
  expect(colour).toBe(2)
})

test("factLabel turns underscores into spaces", () => expect(factLabel("stalled_reason_x")).toBe("stalled reason x"))

test("needsYou agrees in number", () => {
  expect(needsYou(1)).toBe("1 needs you")
  expect(needsYou(2)).toBe("2 need you")
})

test("boardColumns falls back to finished when the machine cannot be read", () => {
  const empty: Machine = { kinds: [], states: [], commands: [] }
  const done = [1, 2, 3, 4, 5, 6].map((n) => item(n, { state: "done", finished: true }))
  const columns = boardColumns({ ...project([...done, item(7, { state: "idea" })]), machine: empty }, empty, false)
  expect(columns.map((c) => [c.state, c.terminal])).toEqual([["idea", false], ["done", true]])
  expect(columns[1].shown.map((i) => i.number)).toEqual([6, 5, 4, 3, 2])
  expect(columns[1].hiddenCount).toBe(1)
})

describe("shownTitle", () => {
  const long = "Which output format should the export command write by default, given that most users pipe it?"
  const eighty = long.slice(0, 80)

  it("ends a title the server cut at 80 characters from a longer first line with an ellipsis", () => {
    expect(shownTitle({ title: eighty, request: long })).toBe(
      "Which output format should the export command write by default, given that most…",
    )
    expect(shownTitle({ title: eighty, request: `${long}\n\nMore detail.` })).toBe(
      "Which output format should the export command write by default, given that most…",
    )
  })

  it("counts characters as the server does, by code point", () => {
    const wide = "😀".repeat(80)
    expect(shownTitle({ title: wide, request: `${wide}😀` })).toBe(`${wide}…`)
  })

  it("leaves an 80-character title whose request is exactly that", () => {
    expect(shownTitle({ title: eighty, request: eighty })).toBe(eighty)
  })

  it("leaves an 80-character title whose request continues only on later lines", () => {
    expect(shownTitle({ title: eighty, request: `${eighty}\nKeep the columns.` })).toBe(eighty)
  })

  it("leaves a title that is the short first line of a longer request", () => {
    expect(shownTitle({ title: "Rework the export", request: "Rework the export\n\nKeep the columns." })).toBe("Rework the export")
  })

  it("leaves a real title that happens to begin the request", () => {
    expect(shownTitle({ title: "Add a greeting", request: "Add a greeting for new users" })).toBe("Add a greeting")
  })

  it("leaves a title that is not taken from the request", () => {
    expect(shownTitle({ title: "Greeting", request: "Add a greeting for new users" })).toBe("Greeting")
  })

  it("leaves an empty or missing title empty", () => {
    expect(shownTitle({ title: "", request: "anything" })).toBe("")
    expect(shownTitle({ title: null, request: "anything" })).toBe("")
  })
})
