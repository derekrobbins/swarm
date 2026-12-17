"use client"

// Home: what needs the operator across every project, the projects themselves with their
// counts and a way to start one, and what Swarm has been doing.

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useId, useState, type FormEvent, type ReactNode } from "react"
import { toast } from "sonner"
import { cn } from "cn"
import { ActivityFeed } from "@/components/activity-feed"
import { CommandError } from "@/components/command-error"
import { NeedsCard } from "@/components/needs-card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { getHome, send } from "@/lib/api"
import { projectHref } from "@/lib/hrefs"
import { counts, needsYou } from "@/lib/items"
import { usePageTitle, useView } from "@/lib/live"
import type { ProjectView } from "@/lib/types"

export default function Home() {
  usePageTitle("Swarm")
  const { data, error, reload } = useView(getHome)

  if (!data) {
    return (
      <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6">
        {error ? <CommandError message={error.message} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
      </main>
    )
  }

  const unreadable = data.projects.filter((p) => p.error !== null)
  const needs = data.projects.flatMap((p) => p.items.filter((i) => i.attention).map((i) => ({ p, i })))
  const needCount = unreadable.length + needs.length

  return (
    <main className="mx-auto grid w-full max-w-6xl gap-12 px-4 py-8 sm:px-6 sm:py-10 lg:grid-cols-[minmax(0,1fr)_20rem] lg:gap-10">
      <div className="flex min-w-0 flex-col gap-12">
        <Section title="Needs you" count={needCount}>
          {needCount === 0 ? (
            <Empty>Nothing needs you.</Empty>
          ) : (
            <div className="flex flex-col gap-4">
              {unreadable.map((p) => (
                <Unreadable key={`unreadable:${p.project}`} project={p} />
              ))}
              {needs.map(({ p, i }) => (
                // Keyed by the item, so a refetch that reorders the list keeps what was typed.
                <NeedsCard
                  key={`${p.project}#${i.number}`}
                  project={p.project}
                  item={i}
                  machine={p.machine}
                  head
                  onDone={reload}
                />
              ))}
            </div>
          )}
        </Section>

        <Section title="Projects" count={data.projects.length}>
          {data.projects.length === 0 && (
            <Empty className="mb-4">No projects yet. Name one here, or use: swarm new &lt;name&gt;</Empty>
          )}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {data.projects.map((p) => (
              <ProjectCard key={p.project} project={p} />
            ))}
            <NewProject />
          </div>
        </Section>
      </div>

      <aside aria-labelledby="activity-heading" className="min-w-0">
        <div className="flex flex-col lg:sticky lg:top-20">
          <h2 id="activity-heading" className="mb-3 text-sm font-medium text-muted-foreground">
            Activity
          </h2>
          <div className="flex max-h-[28rem] min-h-0 flex-col overflow-hidden rounded-xl border bg-card pt-4 lg:max-h-[calc(100dvh-8rem)]">
            <ActivityFeed />
          </div>
        </div>
      </aside>
    </main>
  )
}

function Section({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="mb-4 flex items-baseline gap-2 text-sm font-medium text-muted-foreground">
        {title}
        <span className="text-xs tabular-nums text-muted-foreground/70">{count}</span>
      </h2>
      {children}
    </section>
  )
}

function Empty({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("text-sm text-muted-foreground", className)}>{children}</p>
}

/** A project Swarm cannot read: it does nothing there until the configuration is fixed. */
function Unreadable({ project }: { project: ProjectView }) {
  return (
    <article
      aria-label={project.project}
      className="relative flex flex-col gap-3 overflow-hidden rounded-xl border bg-card p-4 pl-5 text-card-foreground shadow-xs sm:p-5 sm:pl-6"
    >
      <span aria-hidden="true" className="absolute inset-y-0 left-0 w-0.75 bg-danger" />
      <header className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <Link
          href={projectHref(project.project)}
          className="rounded-sm text-base font-semibold break-words underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {project.project}
        </Link>
        <span className="text-sm font-medium text-danger">cannot be read</span>
      </header>
      <p className="text-sm text-muted-foreground">Swarm is skipping this project until its configuration can be read.</p>
      <pre className="rounded-lg bg-danger/6 px-3 py-2.5 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words ring-1 ring-danger/15 ring-inset">
        {project.error}
      </pre>
    </article>
  )
}

function ProjectCard({ project }: { project: ProjectView }) {
  const { underWay, resting, finished } = counts(project.items)
  const attention = project.items.filter((i) => i.attention).length
  return (
    <article
      aria-label={project.project}
      className="relative flex flex-col gap-5 rounded-xl border bg-card p-5 text-card-foreground shadow-xs transition-colors has-[a:hover]:border-foreground/20"
    >
      <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <Link
          href={projectHref(project.project)}
          className="min-w-0 rounded-sm text-base font-semibold break-words outline-none after:absolute after:inset-0 after:rounded-xl focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {project.project}
        </Link>
        {attention > 0 && (
          <span className="inline-flex h-5 shrink-0 items-center rounded-full bg-attention px-2 text-xs font-semibold whitespace-nowrap text-attention-foreground tabular-nums">
            {needsYou(attention)}
          </span>
        )}
      </header>
      {project.error !== null ? (
        <p className="text-sm font-medium text-danger">cannot be read</p>
      ) : (
        <div className="grid grid-cols-3 gap-2">
          <Count n={underWay} label="under way" />
          <Count n={resting} label="resting" />
          <Count n={finished} label="finished" />
        </div>
      )}
    </article>
  )
}

function Count({ n, label }: { n: number; label: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className={cn("text-2xl font-semibold tracking-tight tabular-nums", n === 0 && "text-muted-foreground/60")}>{n}</span>
      <span className="text-xs text-muted-foreground">{label}</span>
    </div>
  )
}

function NewProject() {
  const router = useRouter()
  const id = useId()
  const [name, setName] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function create(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const answer = await send("/api/projects", { name })
      const made = typeof answer.name === "string" ? answer.name : name
      toast.success(`Created ${made}`)
      router.push(projectHref(made))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      onSubmit={create}
      className="flex flex-col gap-3 rounded-xl border border-dashed bg-muted/30 p-5"
    >
      <label htmlFor={id} className="text-sm font-medium text-muted-foreground">
        New project
      </label>
      <div className="flex gap-2">
        <Input
          id={id}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="name"
          autoComplete="off"
          spellCheck={false}
          className="h-9 bg-background"
        />
        <Button type="submit" variant="outline" disabled={busy || !name.trim()} className="h-9 px-4">
          Create
        </Button>
      </div>
      {error !== null && <CommandError message={error} />}
    </form>
  )
}
