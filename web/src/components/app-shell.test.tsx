import { act, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import type { HomeData, PollData } from "@/lib/types"

const api = vi.hoisted(() => ({
  poll: vi.fn<(after: number | null) => Promise<PollData>>(),
  getHome: vi.fn<() => Promise<HomeData>>(),
}))
vi.mock("@/lib/api", async (actual) => ({
  ...(await actual<typeof import("@/lib/api")>()),
  poll: api.poll,
  getHome: api.getHome,
}))
vi.mock("next/navigation", () => ({ usePathname: () => "/" }))

import { LiveProvider } from "@/lib/live"
import { AppShell } from "./app-shell"

function shell() {
  return render(
    <LiveProvider>
      <AppShell><p>page</p></AppShell>
    </LiveProvider>,
  )
}

beforeEach(() => {
  vi.useFakeTimers()
  document.title = "Swarm"
  api.getHome.mockResolvedValue({ seq: 1, lines: [], attention: 0, projects: [] })
})
afterEach(() => {
  vi.useRealTimers()
  api.poll.mockReset()
  api.getHome.mockReset()
})

test("shows the not-answering banner while polls fail and clears it after one succeeds", async () => {
  let fail = true
  api.poll.mockImplementation(async () => {
    if (fail) throw new TypeError("Failed to fetch")
    return { seq: 1, lines: [], attention: 0 }
  })
  shell()
  expect(screen.queryByText("Swarm is not answering; retrying.")).not.toBeInTheDocument()
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByText("Swarm is not answering; retrying.")).toBeInTheDocument()
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByText("Swarm is not answering; retrying.")).toBeInTheDocument()
  fail = false
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.queryByText("Swarm is not answering; retrying.")).not.toBeInTheDocument()
  expect(screen.getByText("page")).toBeInTheDocument()
})

test("the title counts what needs you", async () => {
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 2 })
  shell()
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(document.title).toBe("(2) Swarm")
  expect(screen.getByRole("button", { name: /2 need you/ })).toHaveTextContent("2")
})

test("the attention badge is hidden at zero", async () => {
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 0 })
  shell()
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(document.title).toBe("Swarm")
  expect(screen.queryByRole("button", { name: /need/ })).not.toBeInTheDocument()
  expect(screen.getByRole("button", { name: "Activity" })).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Swarm" })).toHaveAttribute("href", "/")
})

test("the attention sheet links each item that needs you", async () => {
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 1 })
  const item = { number: 3, title: "Pick a name", request: "", attention: { why: "command", text: "Which one?", shows: {} } }
  api.getHome.mockResolvedValue({
    seq: 1, lines: [], attention: 1,
    projects: [{ project: "a b", folder: "", error: null, machine: { kinds: [], states: [], commands: [] }, items: [item, { ...item, number: 4, attention: null }] }],
  } as unknown as HomeData)
  shell()
  await act(() => vi.advanceTimersByTimeAsync(0))
  fireEvent.click(screen.getByRole("button", { name: "1 needs you" }))
  await act(() => vi.advanceTimersByTimeAsync(0))
  const link = screen.getByRole("link", { name: /Pick a name/ })
  expect(link).toHaveAttribute("href", "/item?project=a%20b&n=3")
  expect(screen.getAllByRole("link", { name: /Pick a name/ })).toHaveLength(1)
})

test("clicking an item in the attention sheet closes the sheet", async () => {
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 1 })
  const item = { number: 3, title: "Pick a name", request: "", attention: { why: "command", text: "Which one?", shows: {} } }
  api.getHome.mockResolvedValue({
    seq: 1, lines: [], attention: 1,
    projects: [{ project: "a", folder: "", error: null, machine: { kinds: [], states: [], commands: [] }, items: [item] }],
  } as unknown as HomeData)
  shell()
  await act(() => vi.advanceTimersByTimeAsync(0))
  fireEvent.click(screen.getByRole("button", { name: "1 needs you" }))
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByRole("dialog")).toBeInTheDocument()
  const link = screen.getByRole("link", { name: /Pick a name/ })
  // jsdom cannot navigate; stop it after React has seen the click.
  const stay = (e: Event) => e.preventDefault()
  document.addEventListener("click", stay)
  fireEvent.click(link)
  document.removeEventListener("click", stay)
  await act(() => vi.advanceTimersByTimeAsync(500))
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
})
