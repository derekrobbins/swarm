"use client"

// The card of an item that needs the operator: what it waits for, what bears on it, and the
// controls that move it on. Every control comes from the item's `awaiting` and the machine's
// commands; nothing here names a state or command of its own.

import Link from "next/link"
import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"
import { cn } from "cn"
import { CommandError } from "@/components/command-error"
import { FactList } from "@/components/fact-list"
import { Chip, ItemChips } from "@/components/item-chips"
import { Button } from "@/components/ui/button"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Textarea } from "@/components/ui/textarea"
import { ApiError, send } from "@/lib/api"
import { apiCommand, apiRetry, itemHref } from "@/lib/hrefs"
import { factLabel, shownTitle } from "@/lib/items"
import type { Item, Json, Machine } from "@/lib/types"

type Props = {
  project: string
  item: Item
  machine: Machine
  /** Names the item, for a page of many; the item's own page has named it already. */
  head: boolean
  /** Called after Swarm accepted an action, so the view can refetch. */
  onDone: () => void
}

/** Keyed by the item, so a refetch that hands in a new item object keeps what was typed. */
export function NeedsCard(props: Props) {
  return <Card key={`${props.project}#${props.item.number}`} {...props} />
}

/** Whether `text` begins with `start`, however either is spaced. */
function begins(text: string, start: string): boolean {
  const squash = (s: string) => s.split(/\s+/).filter(Boolean).join(" ")
  return squash(text).startsWith(squash(start))
}

function same(a: Json, b: Json): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

function choiceText(choice: Json): string {
  return typeof choice === "string" ? choice : JSON.stringify(choice)
}

function Card({ project, item, machine, head, onDone }: Props) {
  const [text, setText] = useState("")
  const [option, setOption] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ids = useId()

  const { attention, awaiting, stalled, number } = item
  const ref = `${project}#${number}`
  const help = awaiting ? (machine.commands.find((c) => c.name === awaiting.command)?.help ?? "") : ""
  const moves = item.finished ? [] : machine.commands.filter((c) => c.effect === "move")

  // A shown fact whose value is exactly one of the choices is written on that choice, under
  // its own name, and not listed again. No choice is selected for the operator.
  const choices: Json[] = awaiting && !awaiting.yes_no && Array.isArray(awaiting.choices) ? awaiting.choices : []

  // When a refetch brings different choices, the chosen position may mean another choice or
  // none: forget it, so an out-of-range option is never sent.
  const choicesKey = JSON.stringify(choices)
  const [seenChoices, setSeenChoices] = useState(choicesKey)
  if (seenChoices !== choicesKey) {
    setSeenChoices(choicesKey)
    setOption("")
  }
  const shows = attention && Object.keys(attention.shows).length ? attention.shows : (awaiting?.shows ?? {})
  const marks = new Map<number, string[]>()
  const listed: Record<string, Json> = {}
  for (const [name, value] of Object.entries(shows)) {
    const at = choices.flatMap((choice, n) => (same(choice, value) ? [n] : []))
    if (at.length === 1) marks.set(at[0], [...(marks.get(at[0]) ?? []), name])
    else listed[name] = value
  }

  async function perform(path: string, body: object, what: string, clear = false) {
    const sentText = text
    const sentOption = option
    setBusy(true)
    setError(null)
    try {
      await send(path, body)
      // Clear only what was sent: anything typed or chosen while the send was out stays.
      if (clear) {
        setText((now) => (now === sentText ? "" : now))
        setOption((now) => (now === sentOption ? "" : now))
      }
      toast.success(`${what} · ${ref}`)
      onDone()
    } catch (e) {
      setError(e instanceof ApiError || e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  function answer(e: FormEvent) {
    e.preventDefault()
    if (!awaiting) return
    // The operator's own words win over a chosen option, and go as they were typed.
    const body = text.trim() ? { text } : option ? { option: Number(option) } : {}
    void perform(apiCommand(project, number, awaiting.command), body, awaiting.command, true)
  }

  const stallReason = attention?.text ?? item.stalled_reason ?? ""
  const showTitle = !(awaiting && begins(item.request, item.title))
  const retryPrimary = stalled && !awaiting

  return (
    <article
      aria-label={ref}
      className="relative overflow-hidden rounded-xl border bg-card text-card-foreground shadow-xs"
    >
      <span aria-hidden="true" className={cn("absolute inset-y-0 left-0 w-0.75", stalled ? "bg-danger" : "bg-attention")} />
      <form onSubmit={answer} className="flex flex-col gap-4 p-4 pl-5 sm:p-5 sm:pl-6">
        {head && (
          <header className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
              <Link
                href={itemHref(project, number)}
                className="font-mono text-xs text-muted-foreground underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 rounded-sm"
              >
                {ref}
              </Link>
              <ItemChips item={item} machine={machine} />
            </div>
            {showTitle && <h3 className="text-base leading-snug font-semibold break-words">{shownTitle(item)}</h3>}
          </header>
        )}

        {awaiting && <p id={`${ids}-request`} className="text-[0.95rem] leading-relaxed whitespace-pre-wrap break-words">{item.request}</p>}

        {stalled ? (
          <pre className="rounded-lg bg-danger/6 px-3 py-2.5 font-mono text-xs leading-relaxed text-foreground/90 whitespace-pre-wrap break-words ring-1 ring-danger/15 ring-inset">
            {stallReason}
          </pre>
        ) : (
          attention?.why === "state" &&
          attention.text && (
            <p className="text-sm leading-relaxed text-muted-foreground whitespace-pre-wrap break-words">{attention.text}</p>
          )
        )}

        <FactList facts={listed} />

        {awaiting && !awaiting.yes_no && (
          <div className="flex flex-col gap-3">
            {choices.length > 0 && (
              <RadioGroup
                value={option}
                onValueChange={setOption}
                disabled={busy}
                aria-labelledby={`${ids}-request`}
                className="gap-1.5"
              >
                {choices.map((choice, n) => {
                  const id = `${ids}-choice-${n}`
                  return (
                    <label
                      key={n}
                      htmlFor={id}
                      className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors hover:bg-muted/50 has-data-checked:border-ring/60 has-data-checked:bg-ring/5"
                    >
                      <RadioGroupItem id={id} value={String(n + 1)} className="mt-0.5" />
                      <span className="min-w-0 flex-1 text-sm leading-snug whitespace-pre-wrap break-words">
                        {choiceText(choice)}
                      </span>
                      {(marks.get(n) ?? []).map((name) => (
                        <Chip key={name} className="mt-px bg-secondary text-secondary-foreground">
                          {factLabel(name)}
                        </Chip>
                      ))}
                    </label>
                  )
                })}
              </RadioGroup>
            )}
            <div className="flex flex-col gap-1.5">
              <label htmlFor={`${ids}-text`} className="text-xs font-medium text-muted-foreground">
                {choices.length ? "Or answer in your own words" : "Your answer"}
              </label>
              <Textarea
                id={`${ids}-text`}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={help}
                rows={choices.length ? 2 : 3}
                className="min-h-0 resize-y"
              />
            </div>
          </div>
        )}

        {(moves.length > 0 || stalled || awaiting) && (
          <Actions>
            {moves.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {moves.map((c) => (
                  <Button
                    key={c.name}
                    type="button"
                    variant="ghost"
                    title={c.help}
                    disabled={busy}
                    className="flex-1 sm:flex-none"
                    onClick={() => perform(apiCommand(project, number, c.name), {}, c.name)}
                  >
                    {c.name}
                  </Button>
                ))}
              </div>
            )}
            {(stalled || awaiting) && (
              // Reversed on mobile, so the affirmative action (last in order, rightmost on
              // desktop) comes first in the stack.
              <div className="flex flex-col-reverse gap-2 sm:ml-auto sm:flex-row sm:items-center">
                {stalled && (
                  <Button
                    type="button"
                    variant={retryPrimary ? "default" : "outline"}
                    disabled={busy}
                    className="h-9 w-full px-4 sm:w-auto"
                    onClick={() => perform(apiRetry(project, number), {}, "retry")}
                  >
                    retry
                  </Button>
                )}
                {awaiting?.yes_no && (
                  <>
                    <Button
                      type="button"
                      variant="outline"
                      title={help}
                      disabled={busy}
                      className="h-9 w-full px-4 sm:w-auto"
                      onClick={() => perform(apiCommand(project, number, awaiting.command), { text: "no" }, "no")}
                    >
                      no
                    </Button>
                    <Button
                      type="button"
                      title={help}
                      disabled={busy}
                      className="h-9 w-full px-5 sm:w-auto"
                      onClick={() => perform(apiCommand(project, number, awaiting.command), { text: "yes" }, "yes")}
                    >
                      yes
                    </Button>
                  </>
                )}
                {awaiting && !awaiting.yes_no && (
                  <Button type="submit" title={help} disabled={busy} className="h-9 w-full px-5 sm:w-auto">
                    {awaiting.command}
                  </Button>
                )}
              </div>
            )}
          </Actions>
        )}
        {error !== null && <CommandError message={error} />}
      </form>
    </article>
  )
}

/** The actions row: secondary moves on the left, the primary action on the right on desktop;
 *  stacked full width on mobile with the primary action first. */
function Actions({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col-reverse gap-2 border-t pt-4 sm:flex-row sm:flex-wrap sm:items-center">
      {children}
    </div>
  )
}
