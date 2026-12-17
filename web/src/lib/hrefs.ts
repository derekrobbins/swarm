// Addresses of the UI's pages and of the API's views. A static export cannot know project
// names or item numbers, so pages take them in the query string. Every name is encoded with
// encodeURIComponent, so that a space is %20 and a slash cannot start a new segment.

const q = encodeURIComponent

export function projectHref(name: string, view?: "board", showEmpty?: boolean): string {
  return `/project?name=${q(name)}` + (view ? `&view=${view}` : "") + (showEmpty ? "&empty=show" : "")
}

export function itemHref(project: string, n: number): string {
  return `/item?project=${q(project)}&n=${n}`
}

export function apiProject(name: string): string {
  return `/api/p/${q(name)}`
}

export function apiItem(name: string, n: number): string {
  return `${apiProject(name)}/${n}`
}

/** A `set` or `move` command on an item; the command's name is encoded like a project's. */
export function apiCommand(name: string, n: number, command: string): string {
  return `${apiItem(name, n)}/command/${q(command)}`
}

export function apiRetry(name: string, n: number): string {
  return `${apiItem(name, n)}/retry`
}

/** Where to go after signing in: `back` when it is a path on this site (one leading slash, no
 *  backslash, no scheme or host), else home. Anything else could send the operator elsewhere. */
export function localPath(back: string | null): string {
  if (!back || !back.startsWith("/") || back.startsWith("//") || back.includes("\\")) return "/"
  try {
    const base = "http://swarm.invalid"
    return new URL(back, base).origin === base ? back : "/"
  } catch {
    return "/"
  }
}

/** A project's `create` command; the command's name is encoded like a project's. */
export function apiCreate(name: string, command: string): string {
  return `${apiProject(name)}/command/${q(command)}`
}

export function apiRemove(name: string): string {
  return `${apiProject(name)}/remove`
}
