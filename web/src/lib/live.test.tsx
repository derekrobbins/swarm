import { act, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"
import type { PollData } from "./types"

const api = vi.hoisted(() => ({ poll: vi.fn<(after: number | null) => Promise<PollData>>() }))
vi.mock("./api", async (actual) => ({ ...(await actual<typeof import("./api")>()), poll: api.poll }))

import { LiveProvider, useLive, usePageTitle, usePageTitleValue, useView } from "./live"

function Probe() {
  const live = useLive()
  return (
    <p data-testid="live">
      {live.seq ?? "none"}|{live.lines.length}|{live.lines[0] ?? ""}|{live.down ? "down" : "up"}
    </p>
  )
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  api.poll.mockReset()
})

test("polls after the previous poll settles, not on a fixed clock", async () => {
  let settle: (data: PollData) => void = () => {}
  api.poll.mockImplementation(() => new Promise((resolve) => (settle = resolve)))
  render(<LiveProvider><Probe /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(api.poll).toHaveBeenCalledTimes(1)
  expect(api.poll).toHaveBeenLastCalledWith(null)

  // The first poll is slow: no second poll starts while it is out.
  await act(() => vi.advanceTimersByTimeAsync(10000))
  expect(api.poll).toHaveBeenCalledTimes(1)

  await act(async () => settle({ seq: 4, lines: [], attention: 0 }))
  await act(() => vi.advanceTimersByTimeAsync(1999))
  expect(api.poll).toHaveBeenCalledTimes(1)
  await act(() => vi.advanceTimersByTimeAsync(1))
  expect(api.poll).toHaveBeenCalledTimes(2)
  expect(api.poll).toHaveBeenLastCalledWith(4)
})

test("a new seq makes views reload; an unchanged one does not", async () => {
  const seqs = [1, 1, 2]
  api.poll.mockImplementation(async () => ({ seq: seqs.shift() ?? 2, lines: [], attention: 0 }))
  const load = vi.fn(async () => "data")
  function View() {
    const { data } = useView(load)
    return <p>{data ?? "loading"}</p>
  }
  render(<LiveProvider><View /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByText("data")).toBeInTheDocument()
  const afterFirst = load.mock.calls.length // on mount, and for the first seq

  await act(() => vi.advanceTimersByTimeAsync(2000)) // seq 1 again
  expect(load).toHaveBeenCalledTimes(afterFirst)

  await act(() => vi.advanceTimersByTimeAsync(2000)) // seq 2
  expect(load).toHaveBeenCalledTimes(afterFirst + 1)
})

test("a view keeps its last data and reports a 404 that arrives after it loaded", async () => {
  const { ApiError } = await import("./api")
  const seqs = [1, 2]
  api.poll.mockImplementation(async () => ({ seq: seqs.shift() ?? 2, lines: [], attention: 0 }))
  let gone = false
  const load = vi.fn(async () => {
    if (gone) throw new ApiError(404, "Nothing is at this address.")
    return "data"
  })
  function View() {
    const { data, error } = useView(load)
    return <p>{data ?? "loading"}|{error?.status ?? "fine"}</p>
  }
  render(<LiveProvider><View /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByText("data|fine")).toBeInTheDocument()
  gone = true
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByText("data|404")).toBeInTheDocument()
})

test("a view whose first load failed tries again on the next poll, though seq stays", async () => {
  const { ApiError } = await import("./api")
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 0 })
  let fail = true
  const load = vi.fn(async () => {
    if (fail) throw new ApiError(0, "Failed to fetch")
    return "data"
  })
  function View() {
    const { data, error } = useView(load)
    return <p>{data ?? "loading"}|{error?.message ?? "fine"}</p>
  }
  render(<LiveProvider><View /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByText("loading|Failed to fetch")).toBeInTheDocument()
  fail = false
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByText("data|fine")).toBeInTheDocument()

  // Once it has data, an unchanged seq loads nothing more.
  const calls = load.mock.calls.length
  await act(() => vi.advanceTimersByTimeAsync(4000))
  expect(load).toHaveBeenCalledTimes(calls)
})

test("down while polls fail, up again after one succeeds", async () => {
  let fail = true
  api.poll.mockImplementation(async () => {
    if (fail) throw new TypeError("Failed to fetch")
    return { seq: 1, lines: [], attention: 0 }
  })
  render(<LiveProvider><Probe /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByTestId("live")).toHaveTextContent("down")
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByTestId("live")).toHaveTextContent("down")
  fail = false
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByTestId("live")).toHaveTextContent("up")
})

test("activity keeps only the newest 200 lines", async () => {
  const batch = (from: number) => Array.from({ length: 150 }, (_, i) => `line ${from + i}`)
  const answers = [
    { seq: 150, lines: batch(0), attention: 0 },
    { seq: 300, lines: batch(150), attention: 0 },
  ]
  api.poll.mockImplementation(async () => answers.shift() ?? { seq: 300, lines: [], attention: 0 })
  render(<LiveProvider><Probe /></LiveProvider>)
  await act(() => vi.advanceTimersByTimeAsync(0))
  expect(screen.getByTestId("live")).toHaveTextContent("150|150|line 0|up")
  await act(() => vi.advanceTimersByTimeAsync(2000))
  expect(screen.getByTestId("live")).toHaveTextContent("300|200|line 100|up")
})

test("a page's title goes back to Swarm when the page unmounts", () => {
  api.poll.mockResolvedValue({ seq: 1, lines: [], attention: 0 })
  function Page() {
    usePageTitle("Item 7")
    return null
  }
  function Shown() {
    return <p data-testid="title">{usePageTitleValue()}</p>
  }
  function Harness({ page }: { page: boolean }) {
    return <LiveProvider>{page && <Page />}<Shown /></LiveProvider>
  }
  const { rerender } = render(<Harness page />)
  expect(screen.getByTestId("title")).toHaveTextContent("Item 7")
  rerender(<Harness page={false} />)
  expect(screen.getByTestId("title")).toHaveTextContent("Swarm")
})
