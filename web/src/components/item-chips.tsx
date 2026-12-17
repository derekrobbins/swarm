// The small labels that say what an item is at a glance: a flag when it needs you or stalled,
// whether a worker has it, its kind, its state, its impact and its marks, always in that order.

import { cn } from "cn"
import { kindColor } from "@/lib/items"
import type { Item, Machine } from "@/lib/types"

/** One class per label colour, spelled out so Tailwind finds them. */
const KIND_CLASSES = [
  "bg-label-0/12 text-label-0",
  "bg-label-1/12 text-label-1",
  "bg-label-2/12 text-label-2",
  "bg-label-3/12 text-label-3",
  "bg-label-4/12 text-label-4",
  "bg-label-5/12 text-label-5",
  "bg-label-6/12 text-label-6",
  "bg-label-7/12 text-label-7",
]

/** The classes of a kind's chip, in its label colour. */
export function kindClass(kind: string, machine: Machine): string {
  return KIND_CLASSES[kindColor(kind, machine)]
}

const CHIP = "inline-flex h-5 shrink-0 items-center gap-1 rounded-full px-2 text-[11px] leading-none font-medium whitespace-nowrap"

export function Chip({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <span data-chip="" className={cn(CHIP, className)}>
      {children}
    </span>
  )
}

function Dot({ className }: { className: string }) {
  return <span aria-hidden="true" className={cn("size-1.5 rounded-full", className)} />
}

/** The impact as a meter of five short bars. */
export function ImpactMeter({ impact }: { impact: number }) {
  const said = `impact ${impact} of 5`
  return (
    <span data-chip="" role="img" aria-label={said} title={said} className="inline-flex h-5 items-center gap-0.5 px-0.5">
      {[1, 2, 3, 4, 5].map((k) => (
        <span key={k} className={cn("h-2.5 w-1 rounded-full", k <= impact ? "bg-foreground/60" : "bg-foreground/12")} />
      ))}
    </span>
  )
}

export function ItemChips({ item, machine, className }: { item: Item; machine: Machine; className?: string }) {
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1.5", className)}>
      {item.stalled ? (
        <Chip className="bg-danger/10 text-danger">
          <Dot className="bg-danger" />
          stalled
        </Chip>
      ) : item.attention ? (
        <Chip className="bg-attention/12 text-attention">
          <Dot className="bg-attention" />
          needs you
        </Chip>
      ) : null}
      {item.claimed && (
        <Chip className="bg-muted text-muted-foreground">
          <Dot className="animate-pulse bg-ring" />
          under way
        </Chip>
      )}
      {item.kind !== null && <Chip className={kindClass(item.kind, machine)}>{item.kind}</Chip>}
      <Chip className="text-muted-foreground ring-1 ring-border ring-inset">{item.state}</Chip>
      {item.impact !== null && <ImpactMeter impact={item.impact} />}
      {item.marks.map((mark) => (
        <Chip key={mark} className="bg-secondary text-secondary-foreground">
          {mark}
        </Chip>
      ))}
    </span>
  )
}
