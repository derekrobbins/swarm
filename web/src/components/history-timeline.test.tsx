import { fireEvent, render, screen, within } from "@testing-library/react"
import { expect, test } from "vitest"
import type { HistoryEvent, RunEvent } from "@/lib/types"
import { HistoryTimeline } from "./history-timeline"

function run(over: Partial<RunEvent> = {}): RunEvent {
  return {
    at: "2026-12-16T10:05:00+00:00", type: "run", state: "building", skill: "build", runs_on: "local",
    model: null, server: null, attempt: 1, outcome: "done", inputs: "the request", result: { ok: true, n: [1] },
    error: null, log: null, ended_at: "2026-12-16T10:06:00+00:00", detail: "build ran on local", ...over,
  }
}

test("history is newest first and each time is shown in local time with its ISO value", () => {
  const events: HistoryEvent[] = [
    { at: "2026-12-16T09:00:00+00:00", type: "transition", from: null, to: "idea", detail: "proposed" },
    { at: "2026-12-16T09:30:00+00:00", type: "answer", detail: "said json" },
    { at: "2026-12-16T10:00:00+00:00", type: "transition", from: "idea", to: "building", detail: "approved" },
  ]
  render(<HistoryTimeline events={events} />)
  const entries = screen.getAllByRole("listitem")
  expect(entries).toHaveLength(3)
  expect(entries[0]).toHaveTextContent("idea → building")
  expect(entries[0]).toHaveTextContent("approved")
  expect(entries[1]).toHaveTextContent("answer")
  expect(entries[1]).toHaveTextContent("said json")
  expect(entries[2]).toHaveTextContent("→ idea")
  expect(entries[2]).toHaveTextContent("proposed")
  const time = entries[0].querySelector("time")!
  expect(time).toHaveAttribute("dateTime", "2026-12-16T10:00:00+00:00")
  expect(time).toHaveTextContent(new Date("2026-12-16T10:00:00+00:00").toLocaleString())
})

test("a failed run is marked and its log is inside its block", () => {
  render(
    <HistoryTimeline
      events={[
        run(),
        run({ at: "2026-12-16T11:00:00+00:00", outcome: "error", error: "boom", log: "line one\nline two", detail: "build failed" }),
      ]}
    />,
  )
  const [failed, ok] = screen.getAllByRole("listitem")
  expect(within(failed).getByText("error", { selector: "[data-chip]" })).toBeInTheDocument()
  expect(within(ok).queryByText("error", { selector: "[data-chip]" })).not.toBeInTheDocument()
  const summary = within(failed).getByRole("button", { name: /build failed/ })
  expect(summary).toHaveAttribute("aria-expanded", "false")
  fireEvent.click(summary)
  expect(summary).toHaveAttribute("aria-expanded", "true")
  const log = within(failed).getByRole("region", { name: "log" })
  const block = log.querySelector("pre")!
  expect(block).toHaveTextContent(/line one\s+line two/)
  expect(block.className).toContain("overflow-x-auto")
  expect(within(failed).getByRole("region", { name: "error" })).toHaveTextContent("boom")
  fireEvent.click(within(ok).getByRole("button", { name: /build ran on local/ }))
  expect(within(ok).getByRole("region", { name: "result" }).querySelector("pre")!.textContent).toBe(
    JSON.stringify({ ok: true, n: [1] }, null, 1),
  )
  expect(within(ok).getByRole("region", { name: "inputs" })).toHaveTextContent("the request")
})

test("an open run stays open when a newer event arrives", () => {
  const events: HistoryEvent[] = [
    run({ detail: "build ran on local" }),
    run({ at: "2026-12-16T10:10:00+00:00", detail: "check ran on local" }),
  ]
  const { rerender } = render(<HistoryTimeline events={events} />)
  fireEvent.click(screen.getByRole("button", { name: /build ran on local/ }))
  expect(screen.getByRole("button", { name: /build ran on local/ })).toHaveAttribute("aria-expanded", "true")
  rerender(
    <HistoryTimeline
      events={[...events, { at: "2026-12-16T10:20:00+00:00", type: "transition", from: "idea", to: "building", detail: null }]}
    />,
  )
  expect(screen.getByRole("button", { name: /build ran on local/ })).toHaveAttribute("aria-expanded", "true")
  expect(screen.getByRole("button", { name: /check ran on local/ })).toHaveAttribute("aria-expanded", "false")
})
