import { render, screen } from "@testing-library/react"
import { expect, test } from "vitest"
import { FactList } from "./fact-list"

test("facts are named, one line as text, the rest in pre, empties as the word", () => {
  const { container } = render(
    <FactList facts={{ short_note: "one line", long_note: "a\nb", shape: { x: [1] }, none: [], map: {} }} />,
  )
  expect(screen.getByText("short note")).toBeInTheDocument()
  expect(screen.getByText("one line").tagName).not.toBe("PRE")
  const pres = [...container.querySelectorAll("pre")].map((p) => p.textContent)
  expect(pres).toEqual(["a\nb", '{\n "x": [\n  1\n ]\n}'])
  expect(screen.getAllByText("empty").length).toBe(2)
})
