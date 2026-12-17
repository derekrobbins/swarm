import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import type { Item, Machine, PollData, ProjectData, ProjectView } from "@/lib/types"

const api = vi.hoisted(() => ({
  getProject: vi.fn<(name: string) => Promise<ProjectData>>(),
  send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>(),
  poll: vi.fn<(after: number | null) => Promise<PollData>>(),
}))
vi.mock("@/lib/api", async (actual) => ({
  ...(await actual<typeof import("@/lib/api")>()),
  getProject: api.getProject,
  send: api.send,
  poll: api.poll,
}))
const nav = vi.hoisted(() => ({ query: "name=a.b-c_d", router: { push: vi.fn() } }))
vi.mock("next/navigation", () => ({
  useRouter: () => nav.router,
  usePathname: () => "/project",
  useSearchParams: () => new URLSearchParams(nav.query),
}))

import { ApiError } from "@/lib/api"
import { LiveProvider, usePageTitleValue } from "@/lib/live"
import Project from "./project/page"

const machine: Machine = {
  kinds: ["feature"],
  states: [
    { name: "idea", terminal: false },
    { name: "review", terminal: false },
    { name: "building", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [
    { name: "propose", help: "Propose a feature", effect: "create" },
    { name: "approve", help: "Approve it", effect: "move" },
  ],
}

function item(number: number, over: Partial<Item> = {}): Item {
  return {
    number, title: `Item ${number}`, request: `Item ${number}`, kind: "feature", impact: null, state: "idea",
    parent_number: null, claimed: false, stalled: false, stalled_reason: null, awaiting: null, marks: [],
    finished: false, attention: null, ...over,
  }
}

function data(over: Partial<ProjectView> = {}): ProjectData {
  return {
    seq: 1,
    attention: 0,
    project: {
      project: "a.b-c_d",
      folder: "/work/app",
      items: [item(1, { claimed: true }), item(2), item(3, { state: "done", finished: true })],
      error: null,
      machine,
      ...over,
    },
    removal_notice: "This deletes project a.b-c_d, its 3 items and their history, and will keep its folder /work/app.",
    removal_notice_deleting: "This deletes project a.b-c_d, its 3 items and their history, and will delete its folder /work/app.",
  }
}

function Title() {
  return <p data-testid="title">{usePageTitleValue()}</p>
}

async function show(answer: ProjectData, query = "name=a.b-c_d") {
  nav.query = query
  api.getProject.mockResolvedValue(answer)
  render(
    <LiveProvider>
      <Title />
      <Project />
    </LiveProvider>,
  )
  await act(async () => {})
}

beforeEach(() => api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 0 }))
afterEach(() => vi.clearAllMocks())

test("the project page heads with its name, its counts and the view it shows", async () => {
  await show(data())
  expect(api.getProject).toHaveBeenCalledWith("a.b-c_d")
  expect(screen.getByRole("heading", { level: 1, name: "a.b-c_d" })).toBeInTheDocument()
  expect(screen.getByTestId("title")).toHaveTextContent("a.b-c_d")
  expect(screen.getByText("1 under way · 1 resting · 1 finished")).toBeInTheDocument()
  const views = screen.getByRole("navigation", { name: "View" })
  expect(within(views).getByRole("link", { name: "Tree" })).toHaveAttribute("aria-current", "page")
  expect(within(views).getByRole("link", { name: "Board" })).toHaveAttribute("href", "/project?name=a.b-c_d&view=board")
  expect(within(views).getByRole("link", { name: "Board" })).not.toHaveAttribute("aria-current")
  expect(screen.getByRole("textbox", { name: "New item" })).toBeInTheDocument()
  expect(screen.getByRole("listitem", { name: "#2 Item 2" })).toBeInTheDocument()
  expect(screen.queryByText(/empty states/)).not.toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Project settings" })).toHaveAttribute("aria-expanded", "false")
})

test("the board shows every state when asked, with a count of the empty ones", async () => {
  await show(data(), "name=a.b-c_d&view=board")
  expect(screen.getByRole("link", { name: "Board" })).toHaveAttribute("aria-current", "page")
  expect(screen.getAllByRole("region").map((c) => c.getAttribute("aria-label"))).toEqual(["idea", "done"])
  expect(screen.getByRole("link", { name: "Show empty states (2)" })).toHaveAttribute(
    "href",
    "/project?name=a.b-c_d&view=board&empty=show",
  )
})

test("the board with empty=show lists every state and offers to hide them", async () => {
  await show(data(), "name=a.b-c_d&view=board&empty=show")
  expect(screen.getAllByRole("region").map((c) => c.getAttribute("aria-label"))).toEqual(["idea", "review", "building", "done"])
  expect(screen.getByRole("link", { name: "Hide empty states" })).toHaveAttribute("href", "/project?name=a.b-c_d&view=board")
})

test("a project without create commands has no composer; one that cannot be read says why", async () => {
  await show(data({ error: "bad yaml at line 3", machine: { kinds: [], states: [], commands: [] } }))
  expect(screen.queryByRole("textbox", { name: "New item" })).not.toBeInTheDocument()
  const banner = screen.getByRole("alert")
  expect(banner).toHaveTextContent("cannot be read")
  expect(banner).toHaveTextContent("bad yaml at line 3")
})

test("a project removed while open shows not found with a link home", async () => {
  vi.useFakeTimers()
  try {
    let seq = 1
    api.poll.mockImplementation(async () => ({ seq, lines: [], attention: 0 }))
    nav.query = "name=a.b-c_d"
    api.getProject.mockResolvedValue(data())
    render(
      <LiveProvider>
        <Project />
      </LiveProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(screen.getByRole("heading", { level: 1, name: "a.b-c_d" })).toBeInTheDocument()

    seq = 2
    api.getProject.mockRejectedValue(new ApiError(404, "Nothing is at this address."))
    await act(() => vi.advanceTimersByTimeAsync(2000))
    expect(screen.getByText("Nothing is at this address.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/")
    expect(screen.queryByRole("heading", { level: 1, name: "a.b-c_d" })).not.toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})

test("a project removed from its own page goes home without a flash of not found", async () => {
  vi.useFakeTimers()
  try {
    let seq = 1
    api.poll.mockImplementation(async () => ({ seq, lines: [], attention: 0 }))
    nav.query = "name=a.b-c_d"
    api.getProject.mockResolvedValue(data())
    render(
      <LiveProvider>
        <Project />
      </LiveProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    fireEvent.click(screen.getByRole("button", { name: "Project settings" }))
    fireEvent.click(screen.getByRole("button", { name: "Remove project" }))
    fireEvent.change(screen.getByRole("textbox", { name: "Type a.b-c_d to confirm" }), { target: { value: "a.b-c_d" } })
    api.send.mockResolvedValueOnce({ ok: true })
    fireEvent.click(screen.getByRole("button", { name: "Remove a.b-c_d" }))
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(nav.router.push).toHaveBeenCalledWith("/")

    // The navigation has not landed yet when the next poll finds the project gone.
    seq = 2
    api.getProject.mockRejectedValue(new ApiError(404, "Nothing is at this address."))
    await act(() => vi.advanceTimersByTimeAsync(2000))
    expect(screen.queryByText("Nothing is at this address.")).not.toBeInTheDocument()
    // The open dialog hides the page from the accessibility tree; it is there all the same.
    expect(screen.getByRole("heading", { level: 1, name: "a.b-c_d", hidden: true })).toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})

test("a page without a project name shows not found", async () => {
  await show(data(), "")
  expect(screen.getByText("Nothing is at this address.")).toBeInTheDocument()
  expect(api.getProject).not.toHaveBeenCalled()
})
