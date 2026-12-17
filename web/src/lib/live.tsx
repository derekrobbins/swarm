"use client"

// What keeps the UI live: one poll loop for the whole page, the activity it collects, and
// views that reload whenever Swarm's sequence number moves.

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react"
import { ApiError, poll } from "./api"

/** How long after one poll settles the next one starts. */
export const POLL_MS = 2000
/** How many activity lines are kept, newest last. */
export const KEPT_LINES = 200

export type Live = {
  /** Swarm's sequence number as of the last poll; null before the first one answers. */
  seq: number | null
  lines: string[]
  attention: number
  /** True after a poll failed, until one succeeds. */
  down: boolean
}

type LiveContext = Live & {
  /** Counts settled polls, failed or not: a beat for retrying a view that never loaded. */
  beat: number
  title: string
  setTitle: (title: string) => void
}

const Context = createContext<LiveContext>({
  seq: null,
  lines: [],
  attention: 0,
  down: false,
  beat: 0,
  title: "Swarm",
  setTitle: () => {},
})

export function LiveProvider({ children }: { children: ReactNode }) {
  const [live, setLive] = useState<Live>({ seq: null, lines: [], attention: 0, down: false })
  const [title, setTitle] = useState("Swarm")
  const [beat, setBeat] = useState(0)

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let seq: number | null = null

    async function tick() {
      try {
        const answer = await poll(seq)
        if (stopped) return
        seq = answer.seq
        setLive((old) => ({
          seq: answer.seq,
          lines: answer.lines.length ? old.lines.concat(answer.lines).slice(-KEPT_LINES) : old.lines,
          attention: answer.attention,
          down: false,
        }))
      } catch {
        if (stopped) return
        setLive((old) => (old.down ? old : { ...old, down: true }))
      }
      setBeat((b) => b + 1)
      // The next poll is scheduled only now, after this one settled, so polls never overlap.
      timer = setTimeout(tick, POLL_MS)
    }

    timer = setTimeout(tick, 0)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [])

  return <Context.Provider value={{ ...live, beat, title, setTitle }}>{children}</Context.Provider>
}

export function useLive(): Live {
  const { seq, lines, attention, down } = useContext(Context)
  return { seq, lines, attention, down }
}

/** The page's own title, which the shell shows after the count of what needs you. It goes
 *  back to "Swarm" when the page unmounts, so the next page never shows a stale one. */
export function usePageTitle(title: string): void {
  const { setTitle } = useContext(Context)
  useEffect(() => {
    setTitle(title)
    return () => setTitle("Swarm")
  }, [setTitle, title])
}

/** The page title the shell shows, as `usePageTitle` last set it. */
export function usePageTitleValue(): string {
  return useContext(Context).title
}

export type View<T> = {
  data: T | null
  error: ApiError | null
  reload: () => Promise<void>
}

/** A view loaded on mount and again whenever `seq` moves. While a reload is out the old data
 *  stays; when one fails, `data` keeps the last good answer and `error` says why. A view that
 *  has never loaded tries again after every poll, so a failed first load does not wait for
 *  Swarm to log something (an idle Swarm may never). */
export function useView<T>(load: () => Promise<T>): View<T> {
  const { seq, beat } = useContext(Context)
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const loadRef = useRef(load)
  const latest = useRef(0)
  const mounted = useRef(true)

  useEffect(() => {
    loadRef.current = load
  })

  const reload = useCallback(async () => {
    const mine = ++latest.current
    try {
      const answer = await loadRef.current()
      if (!mounted.current || mine !== latest.current) return
      setData(answer)
      setError(null)
    } catch (e) {
      if (!mounted.current || mine !== latest.current) return
      setError(e instanceof ApiError ? e : new ApiError(0, e instanceof Error ? e.message : String(e)))
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload, seq])

  // Read through a ref so that only the beat starts a retry, not the failure itself.
  const stuck = useRef(false)
  useEffect(() => {
    stuck.current = error !== null && data === null
  })
  useEffect(() => {
    if (stuck.current) void reload()
  }, [reload, beat])

  return { data, error, reload }
}
