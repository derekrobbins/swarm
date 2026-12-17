// Replaces the Swarm server's static root with a copy of the export, so that it serves
// exactly this build and nothing a previous build left behind.
import { cpSync, existsSync, rmSync } from "node:fs"
import { dirname, resolve } from "node:path"
import { fileURLToPath } from "node:url"

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..")
const out = resolve(web, "out")
const target = resolve(web, "../src/swarm/web/static")

if (!existsSync(resolve(out, "index.html"))) {
  console.error(`No export at ${out}; run next build first.`)
  process.exit(1)
}
rmSync(target, { recursive: true, force: true })
cpSync(out, target, { recursive: true })
console.log(`Published ${out} to ${target}`)
