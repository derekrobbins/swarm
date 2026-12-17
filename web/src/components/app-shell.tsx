"use client"

// The frame around every page: a slim sticky bar with the mark, the project switcher, what
// needs you and the activity feed; the banner while Swarm does not answer; and the toaster.

import Link from "next/link"
import { usePathname } from "next/navigation"
import { useEffect, useSyncExternalStore, type ReactNode } from "react"
import { ActivityFeed } from "@/components/activity-feed"
import { ActivityIcon, ChevronDownIcon, SwarmMark } from "@/components/icons"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Sheet, SheetClose, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet"
import { Toaster } from "@/components/ui/sonner"
import { getHome } from "@/lib/api"
import { itemHref, projectHref } from "@/lib/hrefs"
import { needsYou, shownTitle } from "@/lib/items"
import { LiveProvider, useLive, usePageTitleValue, useView } from "@/lib/live"

/** The layout's frame: the shell and its poll loop on every page but sign-in, which has no
 *  session to poll with (a poll there would only send it back to itself). */
export function Frame({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  if (pathname === "/sign-in" || pathname === "/sign-in/") {
    return (
      <>
        {children}
        <Toaster />
      </>
    )
  }
  return (
    <LiveProvider>
      <AppShell>{children}</AppShell>
    </LiveProvider>
  )
}

export function AppShell({ children }: { children: ReactNode }) {
  const { attention, down } = useLive()
  const title = usePageTitleValue()
  const pathname = usePathname()

  // Again on every route change: a client navigation may set the title from the metadata.
  useEffect(() => {
    document.title = attention > 0 ? `(${attention}) ${title}` : title
  }, [attention, title, pathname])

  return (
    <div className="flex min-h-full flex-1 flex-col">
      <header className="sticky top-0 z-40 border-b bg-background/85 backdrop-blur supports-backdrop-filter:bg-background/70">
        <div className="mx-auto flex h-12 w-full max-w-6xl items-center gap-1 px-3 sm:gap-2 sm:px-6">
          <Link
            href="/"
            className="mr-1 flex items-center gap-2 rounded-md px-1 py-1 text-sm font-semibold tracking-tight outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <SwarmMark className="size-5" />
            <span>Swarm</span>
          </Link>
          <ProjectSwitcher />
          <div className="ml-auto flex items-center gap-1">
            {attention > 0 && <AttentionButton count={attention} />}
            <ActivityButton />
          </div>
        </div>
        {down && (
          <div role="status" className="border-t bg-muted/60">
            <p className="mx-auto flex w-full max-w-6xl items-center gap-2 px-3 py-1.5 text-xs text-muted-foreground sm:px-6">
              <span className="size-1.5 animate-pulse rounded-full bg-muted-foreground" aria-hidden="true" />
              Swarm is not answering; retrying.
            </p>
          </div>
        )}
      </header>
      <div className="flex flex-1 flex-col">{children}</div>
      <Toaster />
    </div>
  )
}

function ProjectSwitcher() {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="text-muted-foreground">
          Projects
          <ChevronDownIcon className="size-3.5" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-56">
        <ProjectList />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Mounted only while the menu is open, so the home view is fetched only then. */
function ProjectList() {
  const { data, error } = useView(getHome)
  if (!data) {
    return <DropdownMenuItem disabled>{error ? error.message : "Loading…"}</DropdownMenuItem>
  }
  return (
    <>
      {data.projects.map((p) => (
        <DropdownMenuItem key={p.project} asChild>
          <Link href={projectHref(p.project)} className="truncate">{p.project}</Link>
        </DropdownMenuItem>
      ))}
      {data.projects.length > 0 && <DropdownMenuSeparator />}
      <DropdownMenuItem asChild>
        <Link href="/" className="text-muted-foreground">All projects</Link>
      </DropdownMenuItem>
    </>
  )
}

function AttentionButton({ count }: { count: number }) {
  const side = useSheetSide()
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button variant="ghost" size="sm" aria-label={needsYou(count)}>
          <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-attention px-1.5 text-xs font-semibold text-attention-foreground tabular-nums">
            {count}
          </span>
          <span className="hidden text-muted-foreground sm:inline">needs you</span>
        </Button>
      </SheetTrigger>
      <SheetContent side={side} className={sheetClass(side)} aria-describedby={undefined}>
        <SheetHeader className="border-b">
          <SheetTitle>{needsYou(count)}</SheetTitle>
        </SheetHeader>
        <NeedsYouList />
      </SheetContent>
    </Sheet>
  )
}

/** Mounted only while the sheet is open, so the home view is fetched only then. */
function NeedsYouList() {
  const { data, error } = useView(getHome)
  if (!data) {
    return <p className="px-4 text-sm text-muted-foreground">{error ? error.message : "Loading…"}</p>
  }
  const items = data.projects.flatMap((p) => p.items.filter((i) => i.attention).map((i) => ({ project: p.project, item: i })))
  if (!items.length) return <p className="px-4 text-sm text-muted-foreground">Nothing needs you.</p>
  return (
    <ul className="min-h-0 flex-1 divide-y overflow-y-auto">
      {items.map(({ project, item }) => (
        <li key={`${project}/${item.number}`}>
          {/* Closes the sheet too: it lives in the layout, so a navigation alone leaves it open. */}
          <SheetClose asChild>
            <Link
              href={itemHref(project, item.number)}
              className="flex flex-col gap-0.5 px-4 py-3 outline-none hover:bg-muted focus-visible:bg-muted"
            >
              <span className="flex items-baseline gap-2 text-sm">
                <span className="text-muted-foreground tabular-nums">#{item.number}</span>
                <span className="truncate font-medium">{shownTitle(item) || item.request}</span>
              </span>
              <span className="truncate text-xs text-muted-foreground">
                {project}
                {item.attention?.text ? ` · ${item.attention.text}` : ""}
              </span>
            </Link>
          </SheetClose>
        </li>
      ))}
    </ul>
  )
}

function ActivityButton() {
  const side = useSheetSide()
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button variant="ghost" size="sm" aria-label="Activity" className="text-muted-foreground">
          <ActivityIcon />
          <span className="hidden sm:inline">Activity</span>
        </Button>
      </SheetTrigger>
      <SheetContent side={side} className={sheetClass(side)} aria-describedby={undefined}>
        <SheetHeader className="border-b">
          <SheetTitle>Activity</SheetTitle>
        </SheetHeader>
        <ActivityFeed />
      </SheetContent>
    </Sheet>
  )
}

function sheetClass(side: "right" | "bottom"): string {
  return side === "bottom" ? "max-h-[80svh] gap-0 rounded-t-xl" : "gap-0 sm:max-w-md"
}

const WIDE = "(min-width: 48rem)"

function subscribe(change: () => void): () => void {
  if (typeof window === "undefined" || !window.matchMedia) return () => {}
  const query = window.matchMedia(WIDE)
  query.addEventListener("change", change)
  return () => query.removeEventListener("change", change)
}

/** Sheets come from the right from `md` up and from the bottom below. */
function useSheetSide(): "right" | "bottom" {
  const wide = useSyncExternalStore(
    subscribe,
    () => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia(WIDE).matches : true),
    () => true,
  )
  return wide ? "right" : "bottom"
}
