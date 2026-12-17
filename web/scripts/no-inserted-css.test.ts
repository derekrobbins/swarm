import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { dirname, join } from "node:path"
import { describe, expect, it } from "vitest"

const require = createRequire(import.meta.url)
const noInsertedCss: (source: string) => string = require("./no-inserted-css.cjs")
const dist = (file: string) => readFileSync(join(dirname(require.resolve("sonner")), file), "utf8")

describe("noInsertedCss", () => {
  it.each(["index.mjs", "index.js"])("leaves sonner's runtime stylesheet injection in %s doing nothing", (file) => {
    const head = document.head.innerHTML
    const insert = new Function(`${noInsertedCss(dist(file)).match(/function __insertCSS\(code\) \{[^]*?\n\}/)![0]}; return __insertCSS`)()
    insert("[data-sonner-toaster]{}")
    expect(document.head.innerHTML).toBe(head)
  })

  it("refuses a sonner it does not recognise, so an upgrade cannot bring the injection back unseen", () => {
    expect(() => noInsertedCss("export const x = 1")).toThrow(/__insertCSS/)
  })
})
