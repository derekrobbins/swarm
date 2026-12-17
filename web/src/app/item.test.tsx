import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import type { History, Item, ItemData, Machine, PollData } from "@/lib/types"

const api = vi.hoisted(() => ({
  getItem: vi.fn<(project: string, n: number) => Promise<ItemData>>(),
  send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>(),
  poll: vi.fn<(after: number | null) => Promise<PollData>>(),
}))
vi.mock("@/lib/api", async (actual) => ({
  ...(await actual<typeof import("@/lib/api")>()),
  getItem: api.getItem,
  send: api.send,
  poll: api.poll,
}))
const nav = vi.hoisted(() => ({ query: "project=a.b-c_d&n=2", router: { push: vi.fn() } }))
vi.mock("next/navigation", () => ({
  useRouter: () => nav.router,
  usePathname: () => "/item",
  useSearchParams: () => new URLSearchParams(nav.query),
}))

import { LiveProvider, usePageTitleValue } from "@/lib/live"
import ItemPage from "./item/page"

const machine: Machine = {
  kinds: ["feature"],
  states: [
    { name: "idea", terminal: false },
    { name: "building", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [
    { name: "propose", help: "Propose a feature", effect: "create" },
    { name: "answer", help: "Answer the question", effect: "set" },
    { name: "approve", help: "Approve it", effect: "move" },
    { name: "reject", help: "Reject it", effect: "move" },
  ],
}

function item(number: number, over: Partial<Item> = {}): Item {
  return {
    number, title: `Item ${number}`, request: `Item ${number}`, kind: "feature", impact: null, state: "idea",
    parent_number: null, claimed: false, stalled: false, stalled_reason: null, awaiting: null, marks: [],
    finished: false, attention: null, ...over,
  }
}

function data(entry: Item, history: Partial<History> = {}): ItemData {
  return {
    seq: 1,
    attention: 0,
    project: {
      project: "a.b-c_d",
      folder: "/work/app",
      items: [item(1, { title: "The parent" }), entry, item(3, { title: "A child", state: "done", finished: true }), item(4, { title: "A blocker", state: "building" })],
      error: null,
      machine,
    },
    entry,
    history: {
      item: { project: "a.b-c_d", number: entry.number, title: entry.title, request: entry.request, state: entry.state },
      facts: {},
      findings: [],
      children: [],
      blockers: [],
      events: [],
      ...history,
    },
  }
}

function Title() {
  return <p data-testid="title">{usePageTitleValue()}</p>
}

async function show(answer: ItemData, query = "project=a.b-c_d&n=2") {
  nav.query = query
  api.getItem.mockResolvedValue(answer)
  render(
    <LiveProvider>
      <Title />
      <ItemPage />
    </LiveProvider>,
  )
  await act(async () => {})
}

beforeEach(() => api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 0 }))
afterEach(() => vi.clearAllMocks())

const section = (name: string) => screen.getByRole("region", { name })

test("the item page shows request, facts, findings, children and blockers", async () => {
  const entry = item(2, { title: "Export rows", request: "Stream the export rows.", parent_number: 1 })
  await show(
    data(entry, {
      facts: { output_format: "json" },
      findings: [
        { id: 1, run_id: 1, field: "risk", claim: "Partners parse by position", source: "docs/partners.md", quote: "parsed by column position", kept: 1, reason: null, created_at: "2026-12-16T10:00:00+00:00" },
        { id: 2, run_id: 1, field: "risk", claim: "Nobody uses the header", source: "a guess", quote: "", kept: 0, reason: "no source says so", created_at: "2026-12-16T10:00:00+00:00" },
      ],
      children: [3],
      blockers: [4],
    }),
  )
  expect(api.getItem).toHaveBeenCalledWith("a.b-c_d", 2)
  expect(screen.getByTestId("title")).toHaveTextContent("#2 Export rows")
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("#2 Export rows")
  expect(screen.getByRole("link", { name: /#1 The parent/ })).toHaveAttribute("href", "/item?project=a.b-c_d&n=1")
  expect(section("Request")).toHaveTextContent("Stream the export rows.")
  expect(section("Facts")).toHaveTextContent("output format")
  expect(section("Facts")).toHaveTextContent("json")
  const findings = section("Findings")
  expect(findings).toHaveTextContent("Partners parse by position")
  expect(findings).toHaveTextContent("docs/partners.md")
  expect(within(findings).getByText("parsed by column position").closest("blockquote")).not.toBeNull()
  expect(findings).toHaveTextContent("Dropped: no source says so")
  const children = section("Children")
  expect(within(children).getByRole("link", { name: /#3 A child/ })).toHaveAttribute("href", "/item?project=a.b-c_d&n=3")
  expect(children).toHaveTextContent("done")
  const blockers = section("Blockers")
  expect(within(blockers).getByRole("link", { name: /#4 A blocker/ })).toBeInTheDocument()
  expect(blockers).toHaveTextContent("building")
  expect(within(section("Actions")).getByRole("button", { name: "approve" })).toBeInTheDocument()
  expect(within(section("Actions")).getByRole("button", { name: "reject" })).toBeInTheDocument()
})

test("an item with nothing to list says so, and a finished item offers no moves", async () => {
  await show(data(item(2, { state: "done", finished: true })))
  expect(section("Facts")).toHaveTextContent("No facts.")
  expect(section("Findings")).toHaveTextContent("No findings.")
  expect(section("Children")).toHaveTextContent("No children.")
  expect(section("Blockers")).toHaveTextContent("No blockers.")
  expect(screen.queryByRole("button", { name: "approve" })).not.toBeInTheDocument()
  expect(screen.queryByRole("link", { name: /↑/ })).not.toBeInTheDocument()
})

test("setting impact sends the number; an item without impact shows –", async () => {
  api.send.mockResolvedValue({ ok: true })
  await show(data(item(2)))
  const loads = api.getItem.mock.calls.length
  const impact = screen.getByRole("combobox", { name: "Impact" }) as HTMLSelectElement
  expect(impact.selectedOptions[0]).toHaveTextContent("–")
  await act(async () => {
    fireEvent.change(impact, { target: { value: "4" } })
  })
  expect(api.send).toHaveBeenCalledWith("/api/p/a.b-c_d/2/impact", { impact: 4 })
  expect(api.getItem).toHaveBeenCalledTimes(loads + 1)
})

test("an item that needs you shows the card and not the separate request or actions", async () => {
  const entry = item(2, {
    title: "Which format",
    request: "Which format should export write?",
    awaiting: { command: "answer", yes_no: false, choices: ["plain", "json"], shows: {} },
    attention: { why: "command", text: null, shows: {} },
  })
  await show(data(entry))
  const card = screen.getByRole("article", { name: "a.b-c_d#2" })
  expect(card).toHaveTextContent("Which format should export write?")
  expect(within(card).getByRole("radio", { name: "json" })).toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "Request" })).not.toBeInTheDocument()
  expect(screen.queryByRole("region", { name: "Actions" })).not.toBeInTheDocument()
})

test("an item that is not there shows the not-found state", async () => {
  api.getItem.mockRejectedValue(new (await import("@/lib/api")).ApiError(404, "Nothing is at this address."))
  nav.query = "project=a.b-c_d&n=9"
  render(
    <LiveProvider>
      <ItemPage />
    </LiveProvider>,
  )
  await act(async () => {})
  expect(screen.getByText("Nothing is at this address.")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/")
})

test("an item removed while open shows not found with a link home", async () => {
  vi.useFakeTimers()
  try {
    let seq = 1
    api.poll.mockImplementation(async () => ({ seq, lines: [], attention: 0 }))
    nav.query = "project=a.b-c_d&n=2"
    api.getItem.mockResolvedValue(data(item(2, { title: "Export rows" })))
    render(
      <LiveProvider>
        <ItemPage />
      </LiveProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("#2 Export rows")

    seq = 2
    api.getItem.mockRejectedValue(new (await import("@/lib/api")).ApiError(404, "Nothing is at this address."))
    await act(() => vi.advanceTimersByTimeAsync(2000))
    expect(screen.getByText("Nothing is at this address.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/")
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})
