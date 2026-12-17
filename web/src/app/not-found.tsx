import Link from "next/link"

export default function NotFound() {
  return (
    <main className="p-4">
      <p>Nothing is at this address.</p>
      <Link className="text-accent underline" href="/">Home</Link>
    </main>
  )
}
