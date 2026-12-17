"use client"

// Where the operator starts an item: one text, and a button for each of the project's
// `create` commands, the first one primary.

import { useId, useState, type KeyboardEvent } from "react"
import { toast } from "sonner"
import { CommandError } from "@/components/command-error"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { send } from "@/lib/api"
import { apiCreate } from "@/lib/hrefs"
import type { MachineCommand } from "@/lib/types"

type Props = {
  project: string
  /** The machine's `create` commands, in its order. */
  commands: MachineCommand[]
  /** Called after Swarm created an item, so the view can refetch. */
  onDone: () => void
}

export function Composer({ project, commands, onDone }: Props) {
  const id = useId()
  const [text, setText] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function create(command: string) {
    const sent = text
    setBusy(true)
    setError(null)
    try {
      const answer = await send(apiCreate(project, command), { text: sent })
      // Clear only what was sent: anything typed while the send was out stays.
      setText((now) => (now === sent ? "" : now))
      toast.success(typeof answer.created === "number" ? `Created ${project}#${answer.created}` : `${command} · ${project}`)
      onDone()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  function onKeyDown(e: KeyboardEvent) {
    // ⌘/Ctrl+Enter sends with the first command, as its button is the primary one.
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim() && !busy) {
      e.preventDefault()
      void create(commands[0].name)
    }
  }

  return (
    <form onSubmit={(e) => e.preventDefault()} className="flex flex-col gap-3 rounded-xl border bg-card p-4 shadow-xs sm:p-5">
      <label htmlFor={id} className="text-sm font-medium">
        New item
      </label>
      <Textarea
        id={id}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        rows={3}
        className="min-h-20 resize-y bg-background"
      />
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <ul className="flex min-w-0 flex-col gap-1 text-xs text-muted-foreground">
          {commands.map((c) => (
            <li key={c.name} className="break-words">
              <span className="font-medium text-foreground/80">{c.name}</span> · <span>{c.help}</span>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2 sm:shrink-0 sm:justify-end">
          {commands.map((c, n) => (
            <Button
              key={c.name}
              type="button"
              variant={n === 0 ? "default" : "outline"}
              title={c.help}
              disabled={busy || !text.trim()}
              className="h-9 flex-1 px-4 sm:flex-none"
              onClick={() => create(c.name)}
            >
              {c.name}
            </Button>
          ))}
        </div>
      </div>
      {error !== null && <CommandError message={error} />}
    </form>
  )
}
