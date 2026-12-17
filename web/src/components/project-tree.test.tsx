import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { expect, test } from "vitest"
import type { Item, Machine, ProjectView } from "@/lib/types"
import { ProjectTree } from "./project-tree"

const machine: Machine = {
  kinds: ["feature"],
  states: [
    { name: "idea", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [],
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

test("the tree nests children under their parents and labels each item", () => {
  render(
    <ProjectTree
      project={project([
        item(1, { title: "Parent" }),
        item(2, { title: "Child", parent_number: 1, stalled: true, stalled_reason: "the build broke" }),
        item(3, { title: "Grandchild", parent_number: 2 }),
        item(4, { title: "Sibling" }),
      ])}
    />,
  )
  const parentRow = screen.getByRole("listitem", { name: "#1 Parent" })
  const childRow = within(parentRow).getByRole("listitem", { name: "#2 Child" })
  expect(within(childRow).getByRole("listitem", { name: "#3 Grandchild" })).toBeInTheDocument()
  expect(within(parentRow).queryByRole("listitem", { name: "#4 Sibling" })).not.toBeInTheDocument()

  expect(within(parentRow).getAllByRole("link", { name: "Parent" })[0]).toHaveAttribute("href", "/item?project=a.b-c_d&n=1")
  expect(within(childRow).getByText("#2")).toBeInTheDocument()
  expect(within(childRow).getByText("stalled")).toBeInTheDocument()
  expect(within(childRow).getByText("the build broke")).toBeInTheDocument()
  expect(within(parentRow).getAllByText("feature").length).toBe(3)
})

test("finished top-level items are collapsed under Finished (N)", async () => {
  const user = userEvent.setup()
  render(
    <ProjectTree
      project={project([
        item(1, { title: "Shipped", state: "done", finished: true }),
        item(2, { title: "Open one" }),
        item(3, { title: "Also shipped", state: "done", finished: true }),
      ])}
    />,
  )
  const open = screen.getByRole("listitem", { name: "#2 Open one" })
  const toggle = screen.getByRole("button", { name: "Finished (2)" })
  expect(open.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(toggle).toHaveAttribute("aria-expanded", "false")
  expect(screen.queryByRole("link", { name: "Shipped" })).not.toBeInTheDocument()

  await user.click(toggle)
  expect(screen.getByRole("link", { name: "Shipped" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Also shipped" })).toBeInTheDocument()
})

test("an empty tree says why", () => {
  const { rerender } = render(<ProjectTree project={project([])} />)
  expect(screen.getByText("No items yet. Create one above.")).toBeInTheDocument()
  rerender(<ProjectTree project={project([item(1, { finished: true, state: "done" })])} />)
  expect(screen.getByText("No open items.")).toBeInTheDocument()
})

test("items whose parents form a cycle are each shown once", () => {
  render(
    <ProjectTree
      project={project([
        item(1, { title: "One", parent_number: 2 }),
        item(2, { title: "Two", parent_number: 1 }),
        item(3, { title: "Three", parent_number: 2 }),
      ])}
    />,
  )
  const one = screen.getByRole("listitem", { name: "#1 One" })
  const two = within(one).getByRole("listitem", { name: "#2 Two" })
  expect(within(two).getByRole("listitem", { name: "#3 Three" })).toBeInTheDocument()
  for (const name of ["One", "Two", "Three"]) expect(screen.getAllByRole("link", { name })).toHaveLength(1)
})
