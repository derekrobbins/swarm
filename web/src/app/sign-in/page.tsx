"use client"

// The sign-in page: one token field. A wrong token is said here; a right one goes back to the
// page that sent the operator here, if that was a page of this site, else home.

import { Suspense, useState, type FormEvent } from "react"
import { useSearchParams } from "next/navigation"
import { CommandError } from "@/components/command-error"
import { SwarmMark } from "@/components/icons"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ApiError, send } from "@/lib/api"
import { localPath } from "@/lib/hrefs"
import { usePageTitle } from "@/lib/live"

const WRONG_TOKEN = "That is not the token."

export default function SignIn() {
  usePageTitle("Sign in")
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-16">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-3 text-center">
          <SwarmMark className="size-9" />
          <h1 className="text-xl font-semibold tracking-tight">Sign in to Swarm</h1>
        </div>
        {/* useSearchParams needs a Suspense boundary in a static export. */}
        <Suspense>
          <SignInForm />
        </Suspense>
      </div>
    </main>
  )
}

function SignInForm() {
  const back = useSearchParams().get("back")
  const [token, setToken] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await send("/api/sign-in", { token })
      // A full load, so every page starts afresh with the new session.
      location.assign(localPath(back))
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? WRONG_TOKEN : e instanceof Error ? e.message : String(e))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4 rounded-xl border bg-card p-5 text-card-foreground shadow-xs sm:p-6">
      <div className="flex flex-col gap-1.5">
        <label htmlFor="token" className="text-sm font-medium">
          Token
        </label>
        <Input
          id="token"
          type="password"
          autoComplete="current-password"
          autoFocus
          required
          value={token}
          onChange={(e) => setToken(e.target.value)}
          aria-invalid={error !== null || undefined}
          className="h-10"
        />
      </div>
      {error !== null && <CommandError message={error} />}
      <Button type="submit" disabled={busy || !token} className="h-10 w-full">
        Sign in
      </Button>
    </form>
  )
}
