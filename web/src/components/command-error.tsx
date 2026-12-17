// A refusal shown inline, beside the control that sent it.

import { cn } from "cn"
import { OctagonXIcon } from "@/components/icons"

export function CommandError({ message, className }: { message: string; className?: string }) {
  return (
    <p
      role="alert"
      className={cn(
        "flex items-start gap-2 rounded-lg bg-danger/8 px-3 py-2 text-sm text-danger whitespace-pre-wrap break-words",
        className,
      )}
    >
      <OctagonXIcon className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0">{message}</span>
    </p>
  )
}
