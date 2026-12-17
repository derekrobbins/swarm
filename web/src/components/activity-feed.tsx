"use client"

import { useEffect, useRef } from "react"
import { useLive } from "@/lib/live"

/** What Swarm has been doing, oldest first, kept scrolled to the newest line. Only the feed
 *  itself scrolls: the page around it stays where the operator left it. */
export function ActivityFeed() {
  const { lines } = useLive()
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight
  }, [lines])

  if (!lines.length) {
    return <p className="px-4 py-6 text-sm text-muted-foreground">Nothing yet. Lines appear here while Swarm works.</p>
  }
  return (
    <div ref={box} className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">
      <ol className="space-y-1 font-mono text-xs leading-relaxed text-muted-foreground">
        {lines.map((line, i) => (
          <li key={i} className="break-words whitespace-pre-wrap">{line}</li>
        ))}
      </ol>
    </div>
  )
}
