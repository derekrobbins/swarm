"use client"

// What happened to an item, newest first, on a thin rail: moves between states, runs (folded,
// with what went in and came out), and any other event by its type. Times are the browser's own.

import { cn } from "cn"
import { ChevronRightIcon } from "@/components/icons"
import { Chip } from "@/components/item-chips"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { HistoryEvent, NoteEvent, RunEvent, TransitionEvent } from "@/lib/types"

export function HistoryTimeline({ events }: { events: HistoryEvent[] }) {
  if (!events.length) return <p className="text-sm text-muted-foreground">Nothing has happened yet.</p>
  // The server lists them oldest first. Each keeps its place in that order as its key, so a newer
  // event arriving does not remount the older ones (an open run stays open).
  const newest = events.map((event, at) => ({ event, at })).reverse()
  return (
    <ol className="flex flex-col">
      {newest.map(({ event, at }, k) => (
        <Entry key={at} event={event} last={k === newest.length - 1} />
      ))}
    </ol>
  )
}

function Entry({ event, last }: { event: HistoryEvent; last: boolean }) {
  const failed = isRun(event) && event.error !== null
  return (
    <li className={cn("relative min-w-0 pl-6", !last && "pb-5")}>
      {!last && <span aria-hidden="true" className="absolute top-3 bottom-0 left-[3.5px] w-px bg-border" />}
      <span
        aria-hidden="true"
        className={cn(
          "absolute top-1.5 left-0 size-2 rounded-full ring-4 ring-background",
          failed ? "bg-danger" : isTransition(event) ? "bg-accent" : "bg-muted-foreground/45",
        )}
      />
      <time dateTime={event.at} className="block text-xs text-muted-foreground tabular-nums">
        {new Date(event.at).toLocaleString()}
      </time>
      <div className="mt-0.5 min-w-0">
        {isTransition(event) ? <Transition event={event} /> : isRun(event) ? <Run event={event} /> : <Note event={event} />}
      </div>
    </li>
  )
}

function isTransition(event: HistoryEvent): event is TransitionEvent {
  return event.type === "transition"
}

function isRun(event: HistoryEvent): event is RunEvent {
  return event.type === "run"
}

function Detail({ text }: { text: string | null }) {
  if (!text) return null
  return <p className="mt-0.5 text-sm text-muted-foreground whitespace-pre-wrap break-words">{text}</p>
}

function Transition({ event }: { event: TransitionEvent }) {
  return (
    <>
      <p className="text-sm font-medium break-words">
        {event.from !== null && <span>{event.from} </span>}
        <span className="text-muted-foreground">→</span> <span>{event.to}</span>
      </p>
      <Detail text={event.detail} />
    </>
  )
}

function Note({ event }: { event: NoteEvent }) {
  return (
    <>
      <p className="text-sm font-medium break-words">{event.type}</p>
      <Detail text={event.detail} />
    </>
  )
}

function Run({ event }: { event: RunEvent }) {
  const blocks: [string, string][] = []
  if (event.inputs) blocks.push(["inputs", event.inputs])
  if (event.result !== null && event.result !== undefined) blocks.push(["result", JSON.stringify(event.result, null, 1)])
  if (event.error) blocks.push(["error", event.error])
  if (event.log) blocks.push(["log", event.log])
  const failed = event.error !== null
  const head = (
    <>
      <span className="min-w-0 text-sm font-medium break-words">{event.detail}</span>
      {failed && <Chip className="bg-danger/10 text-danger">error</Chip>}
    </>
  )
  if (!blocks.length) return <p className="flex flex-wrap items-center gap-2">{head}</p>
  return (
    <Collapsible className="min-w-0">
      <CollapsibleTrigger className="group -ml-1 flex max-w-full items-start gap-1 rounded-md px-1 py-0.5 text-left outline-none hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/50">
        <ChevronRightIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-90" />
        <span className="flex min-w-0 flex-wrap items-center gap-2">{head}</span>
      </CollapsibleTrigger>
      <CollapsibleContent className="min-w-0">
        <div className="mt-2 flex min-w-0 flex-col gap-3">
          {blocks.map(([name, text]) => (
            <section key={name} aria-label={name} className="min-w-0">
              <h3 className="mb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{name}</h3>
              <pre
                className={cn(
                  "max-h-96 overflow-x-auto overflow-y-auto rounded-md px-3 py-2 font-mono text-xs leading-relaxed whitespace-pre",
                  name === "error" ? "bg-danger/6 text-foreground/90 ring-1 ring-danger/15 ring-inset" : "bg-muted/60",
                )}
              >
                {text}
              </pre>
            </section>
          ))}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
