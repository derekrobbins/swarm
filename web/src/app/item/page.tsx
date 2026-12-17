"use client"

// An item: what it needs of the operator, its request, facts, findings and history beside its
// details, the moves it can make and the items it leads to or waits on. The project and number
// come in the query string.

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Suspense, useId, useState, type ReactNode } from "react"
import { toast } from "sonner"
import { CommandError } from "@/components/command-error"
import { FactList } from "@/components/fact-list"
import { FindingsList } from "@/components/findings-list"
import { HistoryTimeline } from "@/components/history-timeline"
import { ChevronDownIcon } from "@/components/icons"
import { ItemChips } from "@/components/item-chips"
import { NeedsCard } from "@/components/needs-card"
import { NothingHere } from "@/components/nothing-here"
import { RelatedItems } from "@/components/related-items"
import { Button } from "@/components/ui/button"
import { getItem, send } from "@/lib/api"
import { apiCommand, apiItem, itemHref, projectHref } from "@/lib/hrefs"
import { shownTitle } from "@/lib/items"
import { usePageTitle, useView } from "@/lib/live"
import type { Item, ItemData } from "@/lib/types"

export default function ItemPage() {
  return (
    // useSearchParams needs a Suspense boundary in a static export.
    <Suspense>
      <FromQuery />
    </Suspense>
  )
}

function FromQuery() {
  const params = useSearchParams()
  const project = params.get("project")
  const raw = params.get("n") ?? ""
  const n = /^[0-9]{1,9}$/.test(raw) ? Number(raw) : 0
  if (!project || n < 1) return <NothingHere />
  // Keyed by the address, so another item starts with nothing of this one's.
  return <ItemView key={`${project}#${n}`} project={project} n={n} />
}

function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function ItemView({ project, n }: { project: string; n: number }) {
  const { data, error, reload } = useView(() => getItem(project, n))
  usePageTitle(data ? `#${n} ${shownTitle(data.entry)}` : `#${n}`)

  // Also when it goes after the page loaded: the item was removed underneath it.
  if (error?.status === 404) return <NothingHere />
  if (!data) {
    return (
      <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6">
        {error ? <CommandError message={error.message} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
      </main>
    )
  }
  return <Loaded data={data} reload={reload} />
}

function Loaded({ data, reload }: { data: ItemData; reload: () => Promise<void> }) {
  const { entry, history } = data
  const view = data.project
  const name = view.project
  const machine = view.machine
  const parent = entry.parent_number !== null ? view.items.find((i) => i.number === entry.parent_number) : undefined
  const card = entry.attention !== null
  // The card shows the request itself when it waits on an answer.
  const cardShowsRequest = card && entry.awaiting !== null
  const moves = !card && !entry.finished ? machine.commands.filter((c) => c.effect === "move") : []

  return (
    <main className="mx-auto flex w-full max-w-6xl min-w-0 flex-col gap-8 px-4 py-8 sm:px-6 sm:py-10">
      <header className="flex min-w-0 flex-col gap-2.5">
        <nav aria-label="Breadcrumb" className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <Link href={projectHref(name)} className="rounded-sm underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50">
            {name}
          </Link>
          {entry.parent_number !== null && (
            <>
              <span aria-hidden="true">/</span>
              <Link
                href={itemHref(name, entry.parent_number)}
                className="min-w-0 truncate rounded-sm underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                {`↑ #${entry.parent_number}${parent ? ` ${shownTitle(parent)}` : ""}`}
              </Link>
            </>
          )}
        </nav>
        <h1 className="text-2xl leading-tight font-semibold tracking-tight break-words">
          <span className="font-normal text-muted-foreground tabular-nums">#{entry.number}</span> {shownTitle(entry)}
        </h1>
        <ItemChips item={entry} machine={machine} />
      </header>

      <div className="grid min-w-0 gap-10 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:gap-12">
        <div className="flex min-w-0 flex-col gap-10">
          {card && <NeedsCard project={name} item={entry} machine={machine} head={false} onDone={reload} />}
          {!cardShowsRequest && (
            <Section title="Request">
              <p className="text-[0.95rem] leading-relaxed whitespace-pre-wrap break-words">{entry.request}</p>
            </Section>
          )}
          <Section title="Facts">
            <FactList facts={history.facts} empty="No facts." />
          </Section>
          <Section title="Findings">
            <FindingsList findings={history.findings} />
          </Section>
          <Section title="History">
            <HistoryTimeline events={history.events} />
          </Section>
        </div>

        <aside className="flex min-w-0 flex-col gap-8 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-6rem)] lg:self-start lg:overflow-y-auto lg:pb-2">
          <Section title="Details">
            <Details project={name} item={entry} onDone={reload} />
          </Section>
          {moves.length > 0 && (
            <Section title="Actions">
              <Moves project={name} item={entry} moves={moves.map((c) => ({ name: c.name, help: c.help }))} onDone={reload} />
            </Section>
          )}
          <Section title="Children">
            <RelatedItems project={name} numbers={history.children} items={view.items} empty="No children." />
          </Section>
          <Section title="Blockers">
            <RelatedItems project={name} numbers={history.blockers} items={view.items} empty="No blockers." />
          </Section>
        </aside>
      </div>
    </main>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <h2 id={id} className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
        {title}
      </h2>
      {children}
    </section>
  )
}

function Details({ project, item, onDone }: { project: string; item: Item; onDone: () => Promise<void> }) {
  const id = useId()
  const [sending, setSending] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const shown = sending ?? item.impact

  async function setImpact(impact: number) {
    setSending(impact)
    setError(null)
    try {
      await send(`${apiItem(project, item.number)}/impact`, { impact })
      toast.success(`impact ${impact} · ${project}#${item.number}`)
      await onDone()
    } catch (e) {
      setError(message(e))
    } finally {
      setSending(null)
    }
  }

  const row = "flex min-h-8 items-center justify-between gap-4"
  return (
    <div className="flex flex-col gap-2">
      <dl className="flex flex-col gap-1 text-sm">
        <div className={row}>
          <dt className="text-muted-foreground">State</dt>
          <dd className="min-w-0 text-right font-medium break-words">{item.state}</dd>
        </div>
        <div className={row}>
          <dt className="text-muted-foreground">Kind</dt>
          <dd className="min-w-0 text-right font-medium break-words">{item.kind ?? "–"}</dd>
        </div>
        <div className={row}>
          <dt>
            <label htmlFor={id} className="text-muted-foreground">
              Impact
            </label>
          </dt>
          <dd className="relative">
            <select
              id={id}
              value={shown === null ? "" : String(shown)}
              disabled={sending !== null}
              onChange={(e) => void setImpact(Number(e.target.value))}
              className="h-8 appearance-none rounded-lg border border-input bg-transparent pr-8 pl-3 text-sm font-medium tabular-nums outline-none transition-colors hover:bg-muted/50 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50 dark:bg-input/30"
            >
              {shown === null && (
                <option value="" disabled>
                  –
                </option>
              )}
              {[1, 2, 3, 4, 5].map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
            <ChevronDownIcon className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          </dd>
        </div>
      </dl>
      {error !== null && <CommandError message={error} />}
    </div>
  )
}

function Moves({
  project,
  item,
  moves,
  onDone,
}: {
  project: string
  item: Item
  moves: { name: string; help: string }[]
  onDone: () => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function move(command: string) {
    setBusy(true)
    setError(null)
    try {
      await send(apiCommand(project, item.number, command), {})
      toast.success(`${command} · ${project}#${item.number}`)
      void onDone()
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {moves.map((c) => (
          <Button key={c.name} type="button" variant="outline" title={c.help} disabled={busy} onClick={() => void move(c.name)}>
            {c.name}
          </Button>
        ))}
      </div>
      {error !== null && <CommandError message={error} />}
    </div>
  )
}
