import { act, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, expect, test, vi } from "vitest"

const search = vi.hoisted(() => ({ params: new URLSearchParams() }))
vi.mock("next/navigation", () => ({ useSearchParams: () => search.params, usePathname: () => "/sign-in" }))

import { localPath } from "@/lib/hrefs"
import SignIn from "./sign-in/page"

const assign = vi.fn()
const fetchMock = vi.fn<typeof fetch>()

function answer(status: number, body: object) {
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }))
}

async function signIn(token: string) {
  const user = userEvent.setup()
  render(<SignIn />)
  await act(async () => {})
  const field = screen.getByLabelText("Token")
  expect(field).toHaveAttribute("type", "password")
  await user.type(field, token)
  await user.click(screen.getByRole("button", { name: "Sign in" }))
  await act(async () => {})
}

beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock)
  vi.stubGlobal("location", { ...window.location, pathname: "/sign-in", search: "", assign })
})
afterEach(() => {
  vi.unstubAllGlobals()
  fetchMock.mockReset()
  assign.mockReset()
})

test("sign-in returns only to a local back path", async () => {
  search.params = new URLSearchParams({ back: "//evil.example" })
  answer(200, { ok: true })
  await signIn("s3cret")
  expect(fetchMock).toHaveBeenCalledWith("/api/sign-in", expect.objectContaining({ method: "POST", body: JSON.stringify({ token: "s3cret" }) }))
  expect(assign).toHaveBeenCalledWith("/")
})

test("sign-in goes back to the page that sent it there", async () => {
  search.params = new URLSearchParams({ back: "/project?name=a.b-c_d" })
  answer(200, { ok: true })
  await signIn("s3cret")
  expect(assign).toHaveBeenCalledWith("/project?name=a.b-c_d")
})

test("only a single-slash local path counts as a back path", () => {
  expect(localPath("/item?project=a&n=1")).toBe("/item?project=a&n=1")
  for (const bad of [null, "", "//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", "evil", "/x\\y", " /x", "/\t/evil.example"]) {
    expect(localPath(bad)).toBe("/")
  }
})

test("a wrong token is said inline", async () => {
  search.params = new URLSearchParams({ back: "/" })
  answer(401, { error: "That is not the token." })
  await signIn("wrong")
  expect(screen.getByRole("alert")).toHaveTextContent("That is not the token.")
  expect(assign).not.toHaveBeenCalled()
  expect(screen.getByLabelText("Token")).toHaveValue("wrong")
})
