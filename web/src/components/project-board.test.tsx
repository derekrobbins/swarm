import { render, screen, within } from "@testing-library/react"
import { expect, test } from "vitest"
import type { Item, Machine, ProjectView } from "@/lib/types"
import { ProjectBoard } from "./project-board"

const machine: Machine = {
  kinds: ["feature"],
  states: [
    { name: "idea", terminal: false },
    { name: "review", terminal: false },
    { name: "building", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [{ name: "approve", help: "Approve it", effect: "move" }],
}

function item(number: number, over: Partial<Item> = {}): Item {
  return {
    number, title: `Item ${number}`, request: `Item ${number}`, kind: "feature", impact: null, state: "idea",
    parent_number: null, claimed: false, stalled: false, stalled_reason: null, awaiting: null, marks: [],
    finished: false, attention: null, ...over,
  }
}

function project(items: Item[]): ProjectView {
  return { project: "a.b-c_d", folder: "/work/app", items, error: null, machine }
}

const items = [
  item(1, { state: "building" }),
  item(2),
  ...[3, 4, 5, 6, 7, 8].map((n) => item(n, { state: "done", finished: true })),
]

test("the board lists the states that hold items in the machine's order", () => {
  render(<ProjectBoard project={project(items)} showEmpty={false} />)
  const columns = screen.getAllByRole("region")
  expect(columns.map((c) => c.getAttribute("aria-label"))).toEqual(["idea", "building", "done"])
  const done = columns[2]
  expect(within(done).getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["#8", "#7", "#6", "#5", "#4"])
  expect(within(done).getByText("6")).toBeInTheDocument()
  expect(within(done).getByRole("link", { name: "All 6 in the tree" })).toHaveAttribute("href", "/project?name=a.b-c_d")
  expect(within(columns[0]).queryByText(/All \d+ in the tree/)).not.toBeInTheDocument()
})

test("the board shows every state when asked", () => {
  render(<ProjectBoard project={project(items)} showEmpty />)
  expect(screen.getAllByRole("region").map((c) => c.getAttribute("aria-label"))).toEqual(["idea", "review", "building", "done"])
})

test("a board card links to its item and carries no button", () => {
  render(
    <ProjectBoard
      project={project([
        item(1, { title: "Parent" }),
        item(2, {
          title: "Child",
          parent_number: 1,
          impact: 3,
          marks: ["consequential"],
          attention: { why: "command", text: null, shows: {} },
        }),
      ])}
      showEmpty={false}
    />,
  )
  const card = screen.getByRole("article", { name: "#2" })
  expect(within(card).getByRole("link", { name: "Child" })).toHaveAttribute("href", "/item?project=a.b-c_d&n=2")
  expect(within(card).getByRole("link", { name: "↑ #1" })).toHaveAttribute("href", "/item?project=a.b-c_d&n=1")
  expect(within(card).getByText("#2")).toBeInTheDocument()
  expect(within(card).getByText("needs you")).toBeInTheDocument()
  expect(within(card).getByText("feature")).toBeInTheDocument()
  expect(within(card).getByRole("img", { name: "impact 3 of 5" })).toBeInTheDocument()
  expect(within(card).getByText("consequential")).toBeInTheDocument()
  expect(within(card).queryByRole("button")).not.toBeInTheDocument()
})

test("an empty board says so", () => {
  render(<ProjectBoard project={project([])} showEmpty={false} />)
  expect(screen.getByText("No items yet. Create one above.")).toBeInTheDocument()
})
