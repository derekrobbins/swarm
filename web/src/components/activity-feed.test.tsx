import { act, render } from "@testing-library/react"
import { afterEach, expect, test, vi } from "vitest"
import type { PollData } from "@/lib/types"

const api = vi.hoisted(() => ({ poll: vi.fn<(after: number | null) => Promise<PollData>>() }))
vi.mock("@/lib/api", async (actual) => ({ ...(await actual<typeof import("@/lib/api")>()), poll: api.poll }))

import { LiveProvider } from "@/lib/live"
import { ActivityFeed } from "./activity-feed"

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

test("the feed scrolls itself to the newest line and leaves the page where it is", async () => {
  vi.useFakeTimers()
  api.poll.mockResolvedValue({ seq: 1, lines: ["one", "two"], attention: 0 })
  const scrolled = vi.fn()
  Element.prototype.scrollIntoView = scrolled
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(500)
  const { container } = render(
    <LiveProvider>
      <ActivityFeed />
    </LiveProvider>,
  )
  await act(() => vi.advanceTimersByTimeAsync(0))
  const box = container.querySelector("ol")!.parentElement!
  expect(box.scrollTop).toBe(500)
  expect(scrolled).not.toHaveBeenCalled()
})
