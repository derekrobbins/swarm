import { act, fireEvent, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import type { HomeData, Item, Machine, PollData, ProjectView } from "@/lib/types"

const api = vi.hoisted(() => ({
  getHome: vi.fn<() => Promise<HomeData>>(),
  send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>(),
  poll: vi.fn<(after: number | null) => Promise<PollData>>(),
}))
vi.mock("@/lib/api", async (actual) => ({
  ...(await actual<typeof import("@/lib/api")>()),
  getHome: api.getHome,
  send: api.send,
  poll: api.poll,
}))
const router = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }))
vi.mock("sonner", async (actual) => ({ ...(await actual<typeof import("sonner")>()), toast: { success: vi.fn() } }))

import { ApiError } from "@/lib/api"
import { LiveProvider } from "@/lib/live"
import Home from "./page"

const machine: Machine = {
  kinds: ["task"],
  states: [
    { name: "todo", terminal: false },
    { name: "done", terminal: true },
  ],
  commands: [{ name: "answer", help: "Say what to do", effect: "set" }],
}

function item(over: Partial<Item> = {}): Item {
  return {
    number: 1,
    title: "Plain",
    request: "Plain request",
    kind: "task",
    impact: null,
    state: "todo",
    parent_number: null,
    claimed: false,
    stalled: false,
    stalled_reason: null,
    awaiting: null,
    marks: [],
    finished: false,
    attention: null,
    ...over,
  }
}

function project(over: Partial<ProjectView> = {}): ProjectView {
  return { project: "a.b-c_d", folder: "/work/app", items: [], error: null, machine, ...over }
}

function home(over: Partial<HomeData> = {}): HomeData {
  return { seq: 1, lines: [], attention: 0, projects: [], ...over }
}

async function show(data: HomeData) {
  api.getHome.mockResolvedValue(data)
  render(<Home />)
  await act(async () => {})
}

beforeEach(() => {
  api.getHome.mockReset()
  api.send.mockReset()
  api.poll.mockReset()
  router.push.mockReset()
})
afterEach(() => vi.clearAllMocks())

test("home lists what needs you first and counts each project", async () => {
  const asks = item({
    number: 3,
    title: "Pick a parser",
    request: "Which parser should we use?",
    awaiting: { command: "answer", yes_no: false, choices: null, shows: {} },
    attention: { why: "command", text: null, shows: {} },
  })
  await show(home({ attention: 1, projects: [project({ items: [asks] })] }))

  const needs = screen.getByRole("region", { name: /needs you/i })
  const projects = screen.getByRole("region", { name: /projects/i })
  expect(needs.compareDocumentPosition(projects) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(within(needs).getByRole("article", { name: "a.b-c_d#3" })).toBeInTheDocument()

  const card = within(projects).getByRole("article", { name: "a.b-c_d" })
  expect(within(card).getByRole("link", { name: "a.b-c_d" })).toHaveAttribute("href", "/project?name=a.b-c_d")
  expect(within(card).getByText("1 needs you")).toBeInTheDocument()
  for (const [n, label] of [["0", "under way"], ["1", "resting"], ["0", "finished"]]) {
    const term = within(card).getByText(label)
    expect(term.parentElement).toHaveTextContent(`${n}${label}`)
  }
})

test("home names a project whose configuration cannot be read", async () => {
  await show(home({ projects: [project({ project: "broken", error: "bad yaml at line 3", machine: { kinds: [], states: [], commands: [] } })] }))
  const needs = screen.getByRole("region", { name: /needs you/i })
  expect(within(needs).getByText("cannot be read")).toBeInTheDocument()
  expect(within(needs).getByText("Swarm is skipping this project until its configuration can be read.")).toBeInTheDocument()
  expect(within(needs).getByText("bad yaml at line 3")).toHaveClass("font-mono")
  expect(screen.queryByText("Nothing needs you.")).not.toBeInTheDocument()
})

test("an empty home says so in each section", async () => {
  await show(home())
  expect(screen.getByText("Nothing needs you.")).toBeInTheDocument()
  expect(screen.getByText("No projects yet. Name one here, or use: swarm new <name>")).toBeInTheDocument()
  expect(screen.getByText("Nothing yet. Lines appear here while Swarm works.")).toBeInTheDocument()
  expect(screen.queryByText(/need(s)? you$/)).not.toBeInTheDocument()
})

test("a project with nothing for you shows no badge", async () => {
  await show(home({ projects: [project({ items: [item({ claimed: true }), item({ number: 2, finished: true, state: "done" })] })] }))
  const card = screen.getByRole("article", { name: "a.b-c_d" })
  expect(within(card).queryByText(/needs? you/)).not.toBeInTheDocument()
  expect(within(card).getByText("under way").parentElement).toHaveTextContent("1under way")
  expect(within(card).getByText("finished").parentElement).toHaveTextContent("1finished")
})

test("creating a project goes to its page; a refusal stays beside the field", async () => {
  const user = userEvent.setup()
  await show(home())
  const field = screen.getByRole("textbox", { name: /new project/i })

  api.send.mockRejectedValueOnce(new ApiError(400, "A project named app exists."))
  await user.type(field, "app")
  await user.click(screen.getByRole("button", { name: "Create" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("A project named app exists.")
  expect(api.send).toHaveBeenCalledWith("/api/projects", { name: "app" })
  expect(router.push).not.toHaveBeenCalled()
  expect(field).toHaveValue("app")

  api.send.mockResolvedValueOnce({ ok: true, name: "a.b c" })
  await user.clear(field)
  await user.type(field, "a.b c")
  await user.click(screen.getByRole("button", { name: "Create" }))
  await act(async () => {})
  expect(router.push).toHaveBeenCalledWith("/project?name=a.b%20c")
})

test("a needs card keeps what was typed when the home view refetches", async () => {
  vi.useFakeTimers()
  try {
    const asks = item({
      number: 3,
      awaiting: { command: "answer", yes_no: false, choices: null, shows: {} },
      attention: { why: "command", text: null, shows: {} },
    })
    const other = item({ number: 9, stalled: true, stalled_reason: "boom", attention: { why: "stalled", text: "boom", shows: {} } })
    let seq = 1
    api.poll.mockImplementation(async () => ({ seq, lines: [], attention: 1 }))
    api.getHome.mockResolvedValue(home({ projects: [project({ items: [asks] })] }))
    render(
      <LiveProvider>
        <Home />
      </LiveProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(0))
    fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), { target: { value: "use toml" } })

    // A new item lands before it; the card under its stable key keeps the text.
    seq = 2
    api.getHome.mockResolvedValue(home({ projects: [project({ items: [other, asks] })] }))
    await act(() => vi.advanceTimersByTimeAsync(2000))
    expect(screen.getByRole("article", { name: "a.b-c_d#9" })).toBeInTheDocument()
    expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue("use toml")
  } finally {
    vi.useRealTimers()
  }
})
