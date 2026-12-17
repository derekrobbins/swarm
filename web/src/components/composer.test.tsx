import { act, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"
import type { MachineCommand } from "@/lib/types"

const api = vi.hoisted(() => ({ send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>() }))
vi.mock("@/lib/api", async (actual) => ({ ...(await actual<typeof import("@/lib/api")>()), send: api.send }))
const toast = vi.hoisted(() => ({ success: vi.fn() }))
vi.mock("sonner", async (actual) => ({ ...(await actual<typeof import("sonner")>()), toast }))

import { ApiError } from "@/lib/api"
import { Composer } from "./composer"

const commands: MachineCommand[] = [
  { name: "propose", help: "Propose a feature", effect: "create" },
  { name: "report", help: "Report a bug", effect: "create" },
]

afterEach(() => vi.clearAllMocks())

test("the composer offers one button per create command and sends the text", async () => {
  const user = userEvent.setup()
  const onDone = vi.fn()
  render(<Composer project="a.b c" commands={commands} onDone={onDone} />)

  const field = screen.getByRole("textbox", { name: "New item" })
  const propose = screen.getByRole("button", { name: "propose" })
  const report = screen.getByRole("button", { name: "report" })
  expect(propose).toHaveAttribute("data-variant", "default")
  expect(report).toHaveAttribute("data-variant", "outline")
  expect(screen.getByText("Propose a feature")).toBeInTheDocument()
  expect(screen.getByText("Report a bug")).toBeInTheDocument()

  api.send.mockRejectedValueOnce(new ApiError(400, "That text is empty."))
  await user.type(field, "Fix the login")
  await user.click(report)
  expect(await screen.findByRole("alert")).toHaveTextContent("That text is empty.")
  expect(api.send).toHaveBeenCalledWith("/api/p/a.b%20c/command/report", { text: "Fix the login" })
  expect(field).toHaveValue("Fix the login")

  api.send.mockResolvedValueOnce({ ok: true, created: 12 })
  await user.click(propose)
  await act(async () => {})
  expect(api.send).toHaveBeenLastCalledWith("/api/p/a.b%20c/command/propose", { text: "Fix the login" })
  expect(field).toHaveValue("")
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  expect(toast.success).toHaveBeenCalledWith("Created a.b c#12")
  expect(onDone).toHaveBeenCalled()
})

test("the composer keeps what was typed while the send was out", async () => {
  const user = userEvent.setup()
  let answer: (v: Record<string, unknown>) => void = () => {}
  api.send.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
  render(<Composer project="app" commands={commands} onDone={() => {}} />)
  const field = screen.getByRole("textbox", { name: "New item" })
  await user.type(field, "One")
  await user.click(screen.getByRole("button", { name: "propose" }))
  await user.type(field, " more")
  await act(async () => answer({ ok: true, created: 1 }))
  expect(field).toHaveValue("One more")
})
