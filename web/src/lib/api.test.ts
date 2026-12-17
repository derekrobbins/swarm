import { afterEach, beforeEach, expect, test, vi } from "vitest"
import { ApiError, getHome, getItem, poll, send } from "./api"

const assign = vi.fn()

function answer(status: number, body: unknown) {
  const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }))
  vi.stubGlobal("fetch", fetch)
  return fetch
}

beforeEach(() => {
  window.history.replaceState(null, "", "/project?name=app")
  vi.stubGlobal("location", { ...window.location, pathname: "/project", search: "?name=app", assign })
})

afterEach(() => {
  vi.unstubAllGlobals()
  assign.mockReset()
})

test("a view is fetched from its address and answered as data", async () => {
  const fetch = answer(200, { seq: 1, lines: [], attention: 0, projects: [] })
  expect(await getHome()).toEqual({ seq: 1, lines: [], attention: 0, projects: [] })
  expect(fetch).toHaveBeenCalledWith("/api/home", expect.objectContaining({ credentials: "same-origin" }))
})

test("an item is fetched by its encoded project and number", async () => {
  const fetch = answer(200, {})
  await getItem("a b", 3)
  expect(fetch.mock.calls[0][0]).toBe("/api/p/a%20b/3")
})

test("poll asks for lines after a number, or all of them", async () => {
  const fetch = answer(200, { seq: 0, lines: [], attention: 0 })
  await poll(7)
  await poll(null)
  expect(fetch.mock.calls.map((c) => c[0])).toEqual(["/api/poll?after=7", "/api/poll"])
})

test("a 401 sends the browser to sign-in with where it was", async () => {
  answer(401, { error: "Sign in first." })
  await expect(getHome()).rejects.toThrow()
  expect(assign).toHaveBeenCalledWith("/sign-in?back=%2Fproject%3Fname%3Dapp")
})

test("on the sign-in page a 401 is only an error, not a trip back to sign-in", async () => {
  for (const pathname of ["/sign-in", "/sign-in/"]) {
    vi.stubGlobal("location", { ...window.location, pathname, search: "?back=%2F", assign })
    answer(401, { error: "That is not the token." })
    const error = await send("/api/sign-in", { token: "wrong" }).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.message).toBe("That is not the token.")
  }
  expect(assign).not.toHaveBeenCalled()
})

test("a refusal throws ApiError with the server's message", async () => {
  answer(400, { error: "say what the item is" })
  const error = await send("/api/p/app/command/propose", { text: "" }).catch((e) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect(error.message).toBe("say what the item is")
  expect(error.status).toBe(400)
})

test("a failure without a JSON body still throws ApiError with its status", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>bad gateway</html>", { status: 502 })))
  const error = await getHome().catch((e) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect(error.status).toBe(502)
})

test("send posts JSON from the same origin", async () => {
  const fetch = answer(200, { ok: true, created: "app#3" })
  expect(await send("/api/p/app/command/propose", { text: "hi" })).toEqual({ ok: true, created: "app#3" })
  expect(fetch).toHaveBeenCalledWith("/api/p/app/command/propose", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: "hi" }),
  })
})
