import { act, fireEvent, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import type { Item, Machine } from "@/lib/types"

const api = vi.hoisted(() => ({ send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>() }))
vi.mock("@/lib/api", async (actual) => ({ ...(await actual<typeof import("@/lib/api")>()), send: api.send }))
const toast = vi.hoisted(() => ({ success: vi.fn() }))
vi.mock("sonner", async (actual) => ({ ...(await actual<typeof import("sonner")>()), toast }))

import { ApiError } from "@/lib/api"
import { NeedsCard } from "./needs-card"

const machine: Machine = {
  kinds: ["bug"],
  states: [
    { name: "review", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [
    { name: "new", help: "Create an item", effect: "create" },
    { name: "answer", help: "Say what to do", effect: "set" },
    { name: "approve", help: "Approve it", effect: "move" },
    { name: "reject", help: "Send it back", effect: "move" },
  ],
}

function item(over: Partial<Item> = {}): Item {
  return {
    number: 7,
    title: "Pick a parser",
    request: "Pick a parser for the config files.",
    kind: "bug",
    impact: 2,
    state: "review",
    parent_number: null,
    claimed: false,
    stalled: false,
    stalled_reason: null,
    awaiting: { command: "answer", yes_no: false, choices: null, shows: {} },
    marks: [],
    finished: false,
    attention: { why: "command", text: null, shows: {} },
    ...over,
  }
}

function card(entry: Item, onDone = vi.fn(), head = true) {
  return render(<NeedsCard project="a.b-c_d" item={entry} machine={machine} head={head} onDone={onDone} />)
}

afterEach(() => {
  api.send.mockReset()
  toast.success.mockReset()
})

test("markup in a title or stall reason is shown as typed", () => {
  const markup = '<script>alert("x")</script> & more'
  const { container } = card(
    item({
      title: markup,
      request: "Something else",
      stalled: true,
      stalled_reason: markup,
      awaiting: null,
      attention: { why: "stalled", text: markup, shows: {} },
    }),
  )
  expect(screen.getAllByText(markup).length).toBe(2)
  expect(container.querySelector("script")).toBeNull()
})

test("a yes/no question sends yes or no as text", async () => {
  api.send.mockResolvedValue({ ok: true })
  const onDone = vi.fn()
  card(item({ awaiting: { command: "answer", yes_no: true, choices: null, shows: {} } }), onDone)
  await userEvent.click(screen.getByRole("button", { name: "yes" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/answer", { text: "yes" })
  await userEvent.click(screen.getByRole("button", { name: "no" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/answer", { text: "no" })
  expect(onDone).toHaveBeenCalledTimes(2)
  expect(toast.success).toHaveBeenCalled()
})

test("a choice sends its position; typed words win and are sent exactly", async () => {
  api.send.mockResolvedValue({ ok: true })
  card(item({ awaiting: { command: "answer", yes_no: false, choices: ["toml", "yaml"], shows: {} } }))
  await userEvent.click(screen.getByRole("radio", { name: "yaml" }))
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/answer", { option: 2 })

  const box = screen.getByLabelText("Or answer in your own words")
  expect(box).toHaveAttribute("placeholder", "Say what to do")
  const words = "--naïve — use both\nand say why"
  fireEvent.change(box, { target: { value: words } })
  await userEvent.click(screen.getByRole("radio", { name: "toml" }))
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/answer", { text: words })
})

test("an open question is labelled Your answer", () => {
  card(item())
  expect(screen.getByLabelText("Your answer")).toHaveAttribute("placeholder", "Say what to do")
})

test("a shown fact equal to one choice marks that choice and is not listed again", () => {
  card(
    item({
      awaiting: {
        command: "answer",
        yes_no: false,
        choices: ["toml", "yaml"],
        shows: { suggested_format: "yaml", other_note: "keep it short" },
      },
    }),
  )
  const yaml = screen.getByRole("radio", { name: /yaml/ })
  const row = yaml.closest("label")!
  expect(row).toHaveTextContent("suggested format")
  // Listed once: as the mark on the choice, not again among the facts.
  expect(screen.getAllByText("suggested format").length).toBe(1)
  expect(screen.getByText("other note")).toBeInTheDocument()
  expect(screen.getByText("keep it short")).toBeInTheDocument()
})

test("a refusal is shown beside the actions and the typed answer stays", async () => {
  api.send.mockRejectedValue(new ApiError(400, "That answer is not allowed."))
  const onDone = vi.fn()
  card(item(), onDone)
  const box = screen.getByLabelText("Your answer")
  fireEvent.change(box, { target: { value: "half an answer" } })
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("That answer is not allowed.")
  expect(box).toHaveValue("half an answer")
  expect(onDone).not.toHaveBeenCalled()
})

test("keeps typed answer across a refetch", () => {
  const onDone = vi.fn()
  const { rerender } = card(item(), onDone)
  fireEvent.change(screen.getByLabelText("Your answer"), { target: { value: "still typing" } })
  rerender(<NeedsCard project="a.b-c_d" item={item({ title: "Pick a parser" })} machine={machine} head onDone={onDone} />)
  expect(screen.getByLabelText("Your answer")).toHaveValue("still typing")
})

test("move commands are offered and sent", async () => {
  api.send.mockResolvedValue({ ok: true })
  card(item())
  expect(screen.queryByRole("button", { name: "new" })).toBeNull()
  await userEvent.click(screen.getByRole("button", { name: "reject" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/reject", {})
})

test("a finished item offers no move", () => {
  card(item({ finished: true, state: "done", awaiting: null, attention: { why: "state", text: "Look it over.", shows: {} } }))
  expect(screen.getByText("Look it over.")).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "approve" })).toBeNull()
  expect(screen.queryByRole("button", { name: "reject" })).toBeNull()
})

test("a stalled item offers retry", async () => {
  api.send.mockResolvedValue({ ok: true })
  const onDone = vi.fn()
  card(
    item({
      stalled: true,
      stalled_reason: "the worker crashed",
      awaiting: null,
      attention: { why: "stalled", text: "the worker crashed", shows: {} },
    }),
    onDone,
  )
  expect(screen.getByText("the worker crashed").tagName).toBe("PRE")
  const retry = screen.getByRole("button", { name: "retry" })
  expect(retry).toHaveAttribute("data-variant", "default")
  await userEvent.click(retry)
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/retry", {})
  await act(async () => {})
  expect(onDone).toHaveBeenCalled()
})

test("with head, the reference and title show unless the request begins with the title", () => {
  const { unmount } = card(item({ title: "Pick a parser", request: "Pick a parser for the config files." }))
  expect(screen.getByRole("link", { name: "a.b-c_d#7" })).toHaveAttribute("href", "/item?project=a.b-c_d&n=7")
  expect(screen.queryByRole("heading", { name: "Pick a parser" })).toBeNull()
  unmount()
  card(item({ title: "Parser", request: "Choose one." }))
  expect(screen.getByRole("heading", { name: "Parser" })).toBeInTheDocument()
})

test("the chosen row is marked checked, which its highlight is styled by", async () => {
  card(item({ awaiting: { command: "answer", yes_no: false, choices: ["toml", "yaml"], shows: {} } }))
  const radio = screen.getByRole("radio", { name: "yaml" })
  await userEvent.click(radio)
  // `has-data-checked:` (shadcn's custom variant) matches [data-state="checked"] in the row.
  expect(radio).toHaveAttribute("data-state", "checked")
  expect(radio.closest("label")!.className).toContain("has-data-checked:")
})

test("the choices are named by the request", () => {
  card(item({ awaiting: { command: "answer", yes_no: false, choices: ["toml", "yaml"], shows: {} } }))
  expect(screen.getByRole("radiogroup", { name: "Pick a parser for the config files." })).toBeInTheDocument()
})

test("words typed while an answer is out are kept when it lands", async () => {
  let settle: (v: Record<string, unknown>) => void = () => {}
  api.send.mockImplementation(() => new Promise((resolve) => (settle = resolve)))
  card(item())
  const box = screen.getByLabelText("Your answer")
  fireEvent.change(box, { target: { value: "first" } })
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  fireEvent.change(box, { target: { value: "first, and more" } })
  await act(async () => settle({ ok: true }))
  expect(box).toHaveValue("first, and more")
})

test("an answer that lands clears what was sent", async () => {
  api.send.mockResolvedValue({ ok: true })
  card(item())
  const box = screen.getByLabelText("Your answer")
  fireEvent.change(box, { target: { value: "done" } })
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  expect(box).toHaveValue("")
})

test("new choices after a refetch forget the chosen position", async () => {
  api.send.mockResolvedValue({ ok: true })
  const onDone = vi.fn()
  const three = item({ awaiting: { command: "answer", yes_no: false, choices: ["a", "b", "c"], shows: {} } })
  const { rerender } = card(three, onDone)
  await userEvent.click(screen.getByRole("radio", { name: "c" }))
  const two = item({ awaiting: { command: "answer", yes_no: false, choices: ["a", "b"], shows: {} } })
  rerender(<NeedsCard project="a.b-c_d" item={two} machine={machine} head onDone={onDone} />)
  expect(screen.getAllByRole("radio").every((r) => r.getAttribute("data-state") === "unchecked")).toBe(true)
  await userEvent.click(screen.getByRole("button", { name: "answer" }))
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b-c_d/7/command/answer", {})
})
