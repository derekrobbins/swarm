"use client"

// A project's items as a tree: children under their parents, open top-level items first and
// the finished ones folded away beneath them.

import Link from "next/link"
import { cn } from "cn"
import { ItemChips } from "@/components/item-chips"
import { ChevronRightIcon } from "@/components/icons"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { itemHref } from "@/lib/hrefs"
import { shownTitle } from "@/lib/items"
import type { Item, Machine, ProjectView } from "@/lib/types"

type Ctx = { project: string; machine: Machine; children: Map<number, Item[]> }

export function ProjectTree({ project }: { project: ProjectView }) {
  const numbers = new Set(project.items.map((i) => i.number))
  const top: Item[] = []
  const children = new Map<number, Item[]>()
  for (const i of project.items) {
    const p = i.parent_number
    // An item whose parent is not listed (or is itself) stands at the top, so none is lost.
    if (p === null || p === i.number || !numbers.has(p)) top.push(i)
    else children.set(p, [...(children.get(p) ?? []), i])
  }
  // A parent cycle with no root above it would hang from nothing: each such group stands at the
  // top from its lowest number, cut from its own parent, so every item is shown once.
  const reached = new Set<number>()
  const reach = (i: Item) => {
    if (reached.has(i.number)) return
    reached.add(i.number)
    for (const c of children.get(i.number) ?? []) reach(c)
  }
  top.forEach(reach)
  for (const i of [...project.items].sort((a, b) => a.number - b.number)) {
    if (reached.has(i.number)) continue
    const p = i.parent_number as number
    children.set(p, (children.get(p) ?? []).filter((c) => c !== i))
    top.push(i)
    reach(i)
  }
  const open = top.filter((i) => !i.finished)
  const finished = top.filter((i) => i.finished)
  const ctx: Ctx = { project: project.project, machine: project.machine, children }

  return (
    <div className="flex flex-col gap-3">
      {open.length ? (
        <Rows items={open} ctx={ctx} className="rounded-xl border bg-card p-1.5 shadow-xs" />
      ) : (
        <p className="text-sm text-muted-foreground">
          {finished.length ? "No open items." : "No items yet. Create one above."}
        </p>
      )}
      {finished.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger className="group flex items-center gap-1.5 rounded-md py-1 text-sm font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
            <ChevronRightIcon className="size-4 transition-transform group-data-[state=open]:rotate-90" />
            {`Finished (${finished.length})`}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <Rows items={finished} ctx={ctx} className="mt-2 rounded-xl border bg-card/60 p-1.5" />
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  )
}

function Rows({ items, ctx, className, seen = new Set() }: { items: Item[]; ctx: Ctx; className?: string; seen?: Set<number> }) {
  return (
    <ul className={cn("flex flex-col", className)}>
      {items.map((i) => (
        <Row key={i.number} item={i} ctx={ctx} seen={seen} />
      ))}
    </ul>
  )
}

function Row({ item, ctx, seen }: { item: Item; ctx: Ctx; seen: Set<number> }) {
  // A parent cycle would otherwise recurse for ever: an item already above this one is not shown again.
  const below = seen.has(item.number) ? [] : (ctx.children.get(item.number) ?? [])
  const reason = item.stalled ? (item.attention?.text ?? item.stalled_reason) : null
  return (
    <li aria-label={`#${item.number} ${shownTitle(item)}`}>
      <div
        className={cn(
          "flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-lg px-2 py-2 transition-colors hover:bg-muted/50",
          item.finished && "text-muted-foreground",
        )}
      >
        <span className="w-9 shrink-0 text-right text-xs text-muted-foreground tabular-nums">#{item.number}</span>
        <Link
          href={itemHref(ctx.project, item.number)}
          className="min-w-0 flex-1 rounded-sm text-sm font-medium break-words underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {shownTitle(item)}
        </Link>
        <ItemChips item={item} machine={ctx.machine} className="basis-full justify-start pl-12 sm:basis-auto sm:justify-end sm:pl-0" />
        {reason && (
          <p className="basis-full pl-12 text-xs leading-relaxed text-danger whitespace-pre-wrap break-words line-clamp-3">
            {reason}
          </p>
        )}
      </div>
      {below.length > 0 && (
        <Rows
          items={below}
          ctx={ctx}
          seen={new Set([...seen, item.number])}
          className="ml-[1.9rem] border-l border-border/70 pl-2 sm:ml-[1.9rem]"
        />
      )}
    </li>
  )
}
