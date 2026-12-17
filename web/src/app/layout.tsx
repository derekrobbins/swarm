import type { Metadata, Viewport } from "next"
import { Frame } from "@/components/app-shell"
import "./globals.css"

export const metadata: Metadata = {
  title: "Swarm",
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <Frame>{children}</Frame>
      </body>
    </html>
  )
}
