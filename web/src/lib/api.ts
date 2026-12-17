// The client of Swarm's internal JSON API: views by GET, commands by POST with a JSON body,
// always from the same origin with the session cookie.

import { apiItem, apiProject } from "./hrefs"
import type { HomeData, ItemData, PollData, ProjectData } from "./types"

/** A request the server refused or failed: `message` is its `error`, verbatim when it gave one. */
export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

function onSignIn(): boolean {
  return /^\/sign-in\/?$/.test(location.pathname)
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...init, credentials: "same-origin" })
  const body = await response.json().catch(() => null)
  // On the sign-in page a 401 is the answer to a wrong token, said there, not a reason to go to it.
  if (response.status === 401 && !onSignIn()) {
    // A full load, not a client-side push: the sign-in page starts afresh and goes back after.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    location.assign("/sign-in?back=" + encodeURIComponent(location.pathname + location.search))
  }
  if (!response.ok) {
    const error = body && typeof body.error === "string" ? body.error : `Swarm answered ${response.status}.`
    throw new ApiError(response.status, error)
  }
  return body as T
}

export function getHome(): Promise<HomeData> {
  return request("/api/home")
}

export function getProject(name: string): Promise<ProjectData> {
  return request(apiProject(name))
}

export function getItem(project: string, n: number): Promise<ItemData> {
  return request(apiItem(project, n))
}

/** The activity lines after `after` (all of them for null), with the current attention count. */
export function poll(after: number | null): Promise<PollData> {
  return request(after === null ? "/api/poll" : `/api/poll?after=${after}`)
}

/** Sends a command: `{ok: true, ...}` when Swarm did it; throws `ApiError` when it refused. */
export function send(path: string, body: object): Promise<Record<string, unknown>> {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
}
