// Facts as a definition list: their names as labels, their values as the configuration put
// them, one line as text and anything longer or structured as preformatted JSON.

import { cn } from "cn"
import { factLabel } from "@/lib/items"
import type { Json } from "@/lib/types"

const PRE = "rounded-md bg-muted/60 px-2.5 py-1.5 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words"

export function FactValue({ value }: { value: unknown }) {
  if (typeof value === "string") return value.includes("\n") ? <pre className={PRE}>{value}</pre> : <>{value}</>
  if (value === null || value === undefined || typeof value !== "object") return <>{JSON.stringify(value ?? null)}</>
  if (Array.isArray(value) ? value.length === 0 : Object.keys(value).length === 0) {
    return <span className="text-muted-foreground italic">empty</span>
  }
  return <pre className={PRE}>{JSON.stringify(value as Json, null, 1)}</pre>
}

/** `empty` is said when there are no facts at all; without it, nothing is shown. */
export function FactList({
  facts,
  empty,
  className,
}: {
  facts: Record<string, unknown>
  empty?: string
  className?: string
}) {
  const names = Object.keys(facts)
  if (!names.length) return empty ? <p className="text-sm text-muted-foreground">{empty}</p> : null
  return (
    <dl className={cn("grid gap-x-6 gap-y-2.5 text-sm sm:grid-cols-[minmax(7rem,max-content)_minmax(0,1fr)]", className)}>
      {names.map((name) => (
        <div key={name} className="grid gap-y-0.5 sm:col-span-2 sm:grid-cols-subgrid">
          <dt title={name} className="text-xs font-medium text-muted-foreground sm:pt-0.5">
            {factLabel(name)}
          </dt>
          <dd className="min-w-0 whitespace-pre-wrap break-words">
            <FactValue value={facts[name]} />
          </dd>
        </div>
      ))}
    </dl>
  )
}
