// What the runs found out about an item: each claim with the field it bears on, where it came
// from and the words quoted from there. A finding that was dropped is muted, with the reason.

import { cn } from "cn"
import { Chip } from "@/components/item-chips"
import { factLabel } from "@/lib/items"
import type { Finding } from "@/lib/types"

export function FindingsList({ findings }: { findings: Finding[] }) {
  if (!findings.length) return <p className="text-sm text-muted-foreground">No findings.</p>
  return (
    <ul className="flex flex-col divide-y">
      {findings.map((f) => {
        const dropped = !f.kept
        return (
          <li key={f.id} className={cn("flex min-w-0 flex-col gap-1.5 py-3 first:pt-0 last:pb-0", dropped && "text-muted-foreground")}>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <Chip className="bg-secondary text-secondary-foreground">{factLabel(f.field)}</Chip>
              {f.source && <span className="min-w-0 text-xs break-all text-muted-foreground">{f.source}</span>}
            </div>
            <p className={cn("text-sm leading-relaxed font-medium break-words", dropped && "font-normal line-through decoration-muted-foreground/40")}>
              {f.claim}
            </p>
            {f.quote && (
              <blockquote className="border-l-2 border-border pl-3 text-sm leading-relaxed text-muted-foreground italic whitespace-pre-wrap break-words">
                {f.quote}
              </blockquote>
            )}
            {dropped && <p className="text-xs">{`Dropped: ${f.reason ?? "no reason given"}`}</p>}
          </li>
        )
      })}
    </ul>
  )
}
