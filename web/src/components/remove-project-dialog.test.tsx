import { act, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, expect, test, vi } from "vitest"

const api = vi.hoisted(() => ({ send: vi.fn<(path: string, body: object) => Promise<Record<string, unknown>>>() }))
vi.mock("@/lib/api", async (actual) => ({ ...(await actual<typeof import("@/lib/api")>()), send: api.send }))
const toast = vi.hoisted(() => ({ success: vi.fn() }))
vi.mock("sonner", async (actual) => ({ ...(await actual<typeof import("sonner")>()), toast }))
const router = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock("next/navigation", () => ({ useRouter: () => router }))

import { ApiError } from "@/lib/api"
import { RemoveProjectDialog } from "./remove-project-dialog"

const notice = "This deletes project a.b c, its 3 items and their history, and will keep its folder /work/app."
// Worded unlike `notice` on purpose: the dialog shows what Swarm sent, not an edit of the other.
const deleting = "This deletes project a.b c, its 3 items, their history and its folder /work/app."

afterEach(() => vi.clearAllMocks())

test("removal needs the name and says what it deletes; a refusal keeps the typed name", async () => {
  const user = userEvent.setup()
  render(<RemoveProjectDialog name="a.b c" folder="/work/app" notice={notice} deletingNotice={deleting} />)
  await user.click(screen.getByRole("button", { name: "Remove project" }))

  const dialog = screen.getByRole("dialog")
  expect(dialog).toHaveTextContent(notice)
  expect(screen.getByText("/work/app").tagName).toBe("CODE")
  const field = screen.getByRole("textbox", { name: "Type a.b c to confirm" })
  const box = screen.getByRole("checkbox", { name: "Delete its folder too" })
  const remove = screen.getByRole("button", { name: "Remove a.b c" })
  expect(remove).toBeDisabled()

  await user.type(field, "a.b")
  expect(remove).toBeDisabled()
  await user.type(field, " c")
  await user.click(box)
  expect(dialog).toHaveTextContent(deleting)
  expect(screen.getByText("/work/app").tagName).toBe("CODE")
  expect(remove).toBeEnabled()

  api.send.mockRejectedValueOnce(new ApiError(400, "Workers are on #2. Remove a.b c here once they finish"))
  await user.click(remove)
  expect(await screen.findByRole("alert")).toHaveTextContent("Workers are on #2.")
  expect(api.send).toHaveBeenCalledWith("/api/p/a.b%20c/remove", { confirm: "a.b c", delete_folder: true })
  expect(screen.getByRole("dialog")).toBeInTheDocument()
  expect(field).toHaveValue("a.b c")
  expect(box).toBeChecked()
  expect(router.push).not.toHaveBeenCalled()

  api.send.mockResolvedValueOnce({ ok: true })
  await user.click(remove)
  await act(async () => {})
  expect(toast.success).toHaveBeenCalledWith("Removed a.b c")
  expect(router.push).toHaveBeenCalledWith("/")
})
