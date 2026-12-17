import { render, screen } from "@testing-library/react"
import { expect, test } from "vitest"
import type { Item, Machine } from "@/lib/types"
import { ItemChips } from "./item-chips"

const machine: Machine = {
  kinds: ["bug", "feature"],
  states: [{ name: "open", terminal: false }],
  commands: [],
}

function item(over: Partial<Item> = {}): Item {
  return {
    number: 3,
    title: "A title",
    request: "A request",
    kind: "feature",
    impact: 4,
    state: "open",
    parent_number: null,
    claimed: true,
    stalled: false,
    stalled_reason: null,
    awaiting: null,
    marks: ["urgent", "later"],
    finished: false,
    attention: { why: "command", text: null, shows: {} },
    ...over,
  }
}

function chipTexts(container: HTMLElement): string[] {
  return [...container.querySelectorAll("[data-chip]")].map((e) => e.getAttribute("aria-label") ?? e.textContent ?? "")
}

test("chips come in the fixed order", () => {
  const { container } = render(<ItemChips item={item()} machine={machine} />)
  expect(chipTexts(container)).toEqual(["needs you", "under way", "feature", "open", "impact 4 of 5", "urgent", "later"])
  expect(screen.getByLabelText("impact 4 of 5")).toBeInTheDocument()
  // The kind takes its label colour from its place among the machine's kinds, by a class.
  expect(screen.getByText("feature").className).toContain("text-label-1")
})

test("a stalled item is flagged stalled, not needs you", () => {
  const { container } = render(
    <ItemChips item={item({ stalled: true, claimed: false, kind: null, impact: null, marks: [] })} machine={machine} />,
  )
  expect(chipTexts(container)).toEqual(["stalled", "open"])
})

test("an item that needs nothing has no flag", () => {
  const { container } = render(<ItemChips item={item({ attention: null, claimed: false })} machine={machine} />)
  expect(chipTexts(container)[0]).toBe("feature")
})
