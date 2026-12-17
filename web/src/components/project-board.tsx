"use client"

// A project's items as a board: one column per state in the machine's order, terminal states
// last with their newest few. Cards only link; every action is on the item's own page.

import Link from "next/link"
import { Chip, ImpactMeter, kindClass } from "@/components/item-chips"
import { itemHref, projectHref } from "@/lib/hrefs"
import { boardColumns, shownTitle } from "@/lib/items"
import type { Item, Machine, ProjectView } from "@/lib/types"

export function ProjectBoard({ project, showEmpty }: { project: ProjectView; showEmpty: boolean }) {
  if (!project.items.length) return <p className="text-sm text-muted-foreground">No items yet. Create one above.</p>
  const columns = boardColumns(project, project.machine, showEmpty)
  return (
    // Its own sideways scroll, snapping by column on small screens; the page never scrolls sideways.
    <div className="scroll-fade-x -mx-4 snap-x snap-mandatory scroll-px-4 overflow-x-auto px-4 pb-4 sm:-mx-6 sm:scroll-px-6 sm:px-6 md:snap-none">
      <div className="flex w-max items-start gap-3">
        {columns.map((c) => (
          <section
            key={c.state}
            aria-label={c.state}
            className="flex w-72 shrink-0 snap-start flex-col gap-2 rounded-xl bg-muted/50 p-2 dark:bg-muted/30"
          >
            <h2 className="flex items-baseline justify-between gap-2 px-1.5 pt-1 pb-0.5 text-xs font-medium text-muted-foreground">
              <span className="truncate">{c.state}</span>
              <span className="tabular-nums text-muted-foreground/70">{c.items.length}</span>
            </h2>
            {c.shown.map((i) => (
              <Card key={i.number} item={i} project={project.project} machine={project.machine} />
            ))}
            {c.hiddenCount > 0 && (
              <Link
                href={projectHref(project.project)}
                className="rounded-md px-1.5 py-1 text-xs text-muted-foreground underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                {`All ${c.items.length} in the tree`}
              </Link>
            )}
          </section>
        ))}
      </div>
    </div>
  )
}

function Card({ item, project, machine }: { item: Item; project: string; machine: Machine }) {
  const flag = item.stalled ? (
    <Chip className="bg-danger/10 text-danger">
      <span aria-hidden="true" className="size-1.5 rounded-full bg-danger" />
      stalled
    </Chip>
  ) : item.attention ? (
    <Chip className="bg-attention/12 text-attention">
      <span aria-hidden="true" className="size-1.5 rounded-full bg-attention" />
      needs you
    </Chip>
  ) : null
  const top = flag || item.claimed || item.kind !== null
  return (
    <article
      aria-label={`#${item.number}`}
      className="relative flex flex-col gap-2 rounded-lg border border-border/70 bg-card p-3 text-card-foreground shadow-xs transition-[box-shadow,translate,border-color] has-[a:hover]:-translate-y-px has-[a:hover]:border-foreground/15 has-[a:hover]:shadow-sm"
    >
      {top && (
        <div className="flex flex-wrap items-center gap-1.5">
          {flag}
          {item.claimed && (
            <Chip className="bg-muted text-muted-foreground">
              <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-ring" />
              under way
            </Chip>
          )}
          {item.kind !== null && <Chip className={kindClass(item.kind, machine)}>{item.kind}</Chip>}
        </div>
      )}
      <Link
        href={itemHref(project, item.number)}
        // Stretched over the card, so the whole card opens the item.
        className="rounded-sm text-sm leading-snug font-medium break-words outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {shownTitle(item)}
      </Link>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="tabular-nums">#{item.number}</span>
        {item.parent_number !== null && (
          <Link
            href={itemHref(project, item.parent_number)}
            className="relative z-10 rounded-sm tabular-nums underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {`↑ #${item.parent_number}`}
          </Link>
        )}
        {(item.impact !== null || item.marks.length > 0) && (
          <span className="ml-auto inline-flex flex-wrap items-center gap-1.5">
            {item.impact !== null && <ImpactMeter impact={item.impact} />}
            {item.marks.map((m) => (
              <Chip key={m} className="bg-secondary text-secondary-foreground">
                {m}
              </Chip>
            ))}
          </span>
        )}
      </div>
    </article>
  )
}
