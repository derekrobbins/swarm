// What a page shows when what it addresses is not there, or is no longer there.

import Link from "next/link"

export function NothingHere() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-24 text-center">
      <p className="text-base font-medium">Nothing is at this address.</p>
      <Link
        href="/"
        className="rounded-sm text-sm text-accent underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        Home
      </Link>
    </main>
  )
}
