"use client"

// Removing a project: what it deletes, the name typed out to confirm, and whether its folder
// goes too. A refusal stays in the dialog with what was typed; success goes home.

import { useRouter } from "next/navigation"
import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"
import { CommandError } from "@/components/command-error"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { send } from "@/lib/api"
import { apiRemove } from "@/lib/hrefs"

type Props = {
  name: string
  folder: string
  /** What removing deletes, as Swarm says it (it keeps the folder). */
  notice: string
  /** Called once Swarm removed the project, before going home: the page stops treating its
   *  own absence as not found, so it does not flash that while the navigation lands. */
  onRemoved?: () => void
}

const KEEP = " will keep its folder "
const DELETE = " will delete its folder "

export function RemoveProjectDialog(props: Props) {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button type="button" variant="destructive" className="h-9 px-4">
          Remove project
        </Button>
      </DialogTrigger>
      <DialogContent className="gap-5 p-5 sm:max-w-md">
        {/* Inside the content, which unmounts when closed: each opening starts afresh. */}
        <RemoveForm {...props} />
      </DialogContent>
    </Dialog>
  )
}

function RemoveForm({ name, folder, notice, onRemoved }: Props) {
  const router = useRouter()
  const ids = useId()
  const [confirm, setConfirm] = useState("")
  const [deleteFolder, setDeleteFolder] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function remove(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await send(apiRemove(name), { confirm, delete_folder: deleteFolder })
      onRemoved?.()
      toast.success(`Removed ${name}`)
      router.push("/")
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }

  const said = deleteFolder && notice.includes(KEEP) ? notice.replace(KEEP, DELETE) : notice
  const at = folder ? said.lastIndexOf(folder) : -1

  return (
    <form onSubmit={remove} className="flex flex-col gap-5">
      <DialogHeader>
        <DialogTitle className="break-words">Remove {name}?</DialogTitle>
        <DialogDescription className="leading-relaxed break-words">
          {at < 0 ? (
            said
          ) : (
            <>
              {said.slice(0, at)}
              <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.8rem] text-foreground break-all">{folder}</code>
              {said.slice(at + folder.length)}
            </>
          )}
        </DialogDescription>
      </DialogHeader>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${ids}-confirm`} className="text-sm">
          Type <code className="font-mono font-semibold break-all">{name}</code> to confirm
        </label>
        <Input
          id={`${ids}-confirm`}
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          className="h-9"
        />
      </div>
      <label htmlFor={`${ids}-folder`} className="flex cursor-pointer items-center gap-2.5 text-sm">
        <Checkbox id={`${ids}-folder`} checked={deleteFolder} onCheckedChange={(v) => setDeleteFolder(v === true)} />
        Delete its folder too
      </label>
      {error !== null && <CommandError message={error} />}
      <DialogFooter className="-mx-5 -mb-5 p-4 px-5">
        <DialogClose asChild>
          <Button type="button" variant="outline" className="h-9 px-4">
            Cancel
          </Button>
        </DialogClose>
        <Button
          type="submit"
          disabled={busy || confirm !== name}
          className="h-9 bg-danger px-4 text-danger-foreground hover:bg-danger/90 focus-visible:ring-danger/30"
        >
          Remove {name}
        </Button>
      </DialogFooter>
    </form>
  )
}
