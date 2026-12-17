"use client"

// A project: its counts, a way to start an item, its items as a tree or a board, and, folded
// away at the bottom, removing it. The name and the view come in the query string.

import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { Suspense, useState } from "react"
import { cn } from "cn"
import { CommandError } from "@/components/command-error"
import { Composer } from "@/components/composer"
import { ChevronRightIcon } from "@/components/icons"
import { NothingHere } from "@/components/nothing-here"
import { ProjectBoard } from "@/components/project-board"
import { ProjectTree } from "@/components/project-tree"
import { RemoveProjectDialog } from "@/components/remove-project-dialog"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { getProject } from "@/lib/api"
import { projectHref } from "@/lib/hrefs"
import { boardColumns, counts } from "@/lib/items"
import { usePageTitle, useView } from "@/lib/live"
import type { ProjectView } from "@/lib/types"

export default function ProjectPage() {
  return (
    // useSearchParams needs a Suspense boundary in a static export.
    <Suspense>
      <FromQuery />
    </Suspense>
  )
}

function FromQuery() {
  const params = useSearchParams()
  const name = params.get("name")
  if (!name) return <NothingHere />
  // Keyed by the name, so another project starts with nothing of this one's.
  return <Project key={name} name={name} board={params.get("view") === "board"} showEmpty={params.get("empty") === "show"} />
}

function Project({ name, board, showEmpty }: { name: string; board: boolean; showEmpty: boolean }) {
  usePageTitle(name)
  const { data, error, reload } = useView(() => getProject(name))
  // Set once this page removed the project: it keeps showing what it had until it is home.
  const [leaving, setLeaving] = useState(false)

  // Also when it goes after the page loaded: the project was removed underneath it.
  if (error?.status === 404 && !leaving) return <NothingHere />
  if (!data) {
    return (
      <main className="mx-auto w-full max-w-6xl px-4 py-10 sm:px-6">
        {error ? <CommandError message={error.message} /> : <p className="text-sm text-muted-foreground">Loading…</p>}
      </main>
    )
  }

  const project = data.project
  const { underWay, resting, finished } = counts(project.items)
  const creates = project.machine.commands.filter((c) => c.effect === "create")
  const emptyCount = board ? boardColumns(project, project.machine, true).filter((c) => !c.items.length).length : 0

  return (
    <main className="mx-auto flex w-full max-w-6xl min-w-0 flex-col gap-8 px-4 py-8 sm:px-6 sm:py-10">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight break-words">{project.project}</h1>
          <p className="text-sm text-muted-foreground tabular-nums">
            {`${underWay} under way · ${resting} resting · ${finished} finished`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {board && (showEmpty || emptyCount > 0) && (
            <Link
              href={projectHref(project.project, "board", !showEmpty)}
              className="order-last rounded-sm text-xs text-muted-foreground underline-offset-4 sm:order-none outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              {showEmpty ? "Hide empty states" : `Show empty states (${emptyCount})`}
            </Link>
          )}
          <ViewSwitch name={project.project} board={board} />
        </div>
      </header>

      {project.error !== null && <Unreadable project={project} />}

      {creates.length > 0 && <Composer project={project.project} commands={creates} onDone={reload} />}

      <div className="min-w-0">
        {board ? <ProjectBoard project={project} showEmpty={showEmpty} /> : <ProjectTree project={project} />}
      </div>

      <Settings project={project} notice={data.removal_notice} deletingNotice={data.removal_notice_deleting} onRemoved={() => setLeaving(true)} />
    </main>
  )
}

function ViewSwitch({ name, board }: { name: string; board: boolean }) {
  const views = [
    { label: "Tree", href: projectHref(name), current: !board },
    { label: "Board", href: projectHref(name, "board"), current: board },
  ]
  return (
    <nav aria-label="View" className="inline-flex rounded-lg bg-muted p-0.5">
      {views.map((v) => (
        <Link
          key={v.label}
          href={v.href}
          aria-current={v.current ? "page" : undefined}
          className={cn(
            "inline-flex h-7 items-center rounded-md px-3 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
            v.current ? "bg-background text-accent shadow-xs" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {v.label}
        </Link>
      ))}
    </nav>
  )
}

function Unreadable({ project }: { project: ProjectView }) {
  return (
    <div role="alert" className="relative flex flex-col gap-2 overflow-hidden rounded-xl border bg-card p-4 pl-5 shadow-xs sm:p-5 sm:pl-6">
      <span aria-hidden="true" className="absolute inset-y-0 left-0 w-0.75 bg-danger" />
      <p className="text-sm font-medium text-danger">cannot be read</p>
      <p className="text-sm text-muted-foreground">Swarm is skipping this project until its configuration can be read.</p>
      <pre className="rounded-lg bg-danger/6 px-3 py-2.5 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words ring-1 ring-danger/15 ring-inset">
        {project.error}
      </pre>
    </div>
  )
}

function Settings({ project, notice, deletingNotice, onRemoved }: {
  project: ProjectView
  notice: string
  deletingNotice: string
  onRemoved: () => void
}) {
  return (
    <Collapsible className="border-t pt-4">
      <CollapsibleTrigger className="group flex items-center gap-1.5 rounded-md py-1 text-sm font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
        <ChevronRightIcon className="size-4 transition-transform group-data-[state=open]:rotate-90" />
        Project settings
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="mt-3 flex flex-col gap-3 rounded-xl border border-danger/25 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="text-sm font-medium">Remove project</p>
            <p className="text-sm text-muted-foreground">Deletes its items and their history from Swarm.</p>
          </div>
          <RemoveProjectDialog
            name={project.project}
            folder={project.folder}
            notice={notice}
            deletingNotice={deletingNotice}
            onRemoved={onRemoved}
          />
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
