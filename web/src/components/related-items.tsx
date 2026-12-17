// Other items of the project by number — an item's children or its blockers — each with its
// title and state, as the project's own list has them.

import Link from "next/link"
import { cn } from "cn"
import { Chip } from "@/components/item-chips"
import { itemHref } from "@/lib/hrefs"
import { shownTitle } from "@/lib/items"
import type { Item } from "@/lib/types"

export function RelatedItems({
  project,
  numbers,
  items,
  empty,
}: {
  project: string
  numbers: number[]
  items: Item[]
  empty: string
}) {
  if (!numbers.length) return <p className="text-sm text-muted-foreground">{empty}</p>
  const byNumber = new Map(items.map((i) => [i.number, i]))
  return (
    <ul className="-mx-2 flex flex-col">
      {numbers.map((n) => {
        const item = byNumber.get(n)
        return (
          <li key={n}>
            <Link
              href={itemHref(project, n)}
              className={cn(
                "flex min-w-0 items-baseline gap-2.5 rounded-lg px-2 py-1.5 text-sm outline-none transition-colors hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/50",
                item?.finished && "text-muted-foreground",
              )}
            >
              <span className="shrink-0 text-xs text-muted-foreground tabular-nums">#{n}</span>{" "}
              <span className="min-w-0 flex-1 break-words">{item ? shownTitle(item) : ""}</span>{" "}
              {item && (
                <Chip className="self-center text-muted-foreground ring-1 ring-border ring-inset">{item.state}</Chip>
              )}
            </Link>
          </li>
        )
      })}
    </ul>
  )
}
