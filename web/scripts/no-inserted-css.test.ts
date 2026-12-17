import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { dirname, join } from "node:path"
import { describe, expect, it } from "vitest"

const require = createRequire(import.meta.url)
const loader: (this: { resourcePath: string }, source: string) => string = require("./no-inserted-css.cjs")
const noInsertedCss = (resourcePath: string, source: string) => loader.call({ resourcePath }, source)

const sonnerDir = dirname(require.resolve("sonner"))
const sonner = (file: string) => join(sonnerDir, file)
const singletonDir = join(dirname(require.resolve("react-style-singleton/package.json")), "dist")
const singleton = (variant: string) => join(singletonDir, variant, "singleton.js")
const read = (path: string) => readFileSync(path, "utf8")

describe("noInsertedCss", () => {
  it.each(["index.mjs", "index.js"])("leaves sonner's runtime stylesheet injection in %s doing nothing", (file) => {
    const head = document.head.innerHTML
    const patched = noInsertedCss(sonner(file), read(sonner(file)))
    const insert = new Function(`${patched.match(/function __insertCSS\(code\) \{[^]*?\n\}/)![0]}; return __insertCSS`)()
    insert("[data-sonner-toaster]{}")
    expect(document.head.innerHTML).toBe(head)
  })

  it.each(["es2015", "es5"])("leaves react-style-singleton's <style> element in %s never added", (variant) => {
    const head = document.head.innerHTML
    const patched = noInsertedCss(singleton(variant), read(singleton(variant)))
    // Run the module body as a function: imports become a stub of get-nonce, exports locals.
    const body = patched
      .replace(/^import .*$/gm, "")
      .replace(/^.*require\(.*$/gm, "")
      .replace(/^(export )?(?:exports\.stylesheetSingleton = )?/gm, "")
      .replace(/^Object\.defineProperty\(exports.*$/gm, "")
    const make = new Function("getNonce", "get_nonce_1", `${body}; return stylesheetSingleton`)(
      () => undefined,
      { getNonce: () => undefined },
    )
    const sheet = make()
    sheet.add("body[data-scroll-locked]{overflow:hidden}")
    expect(document.head.innerHTML).toBe(head)
    sheet.remove()
  })

  it.each([
    ["sonner", "/x/node_modules/sonner/dist/index.mjs", /__insertCSS/],
    ["react-style-singleton", "/x/node_modules/react-style-singleton/dist/es2019/singleton.js", /add: function/],
  ])("refuses a %s it does not recognise, so an upgrade cannot bring the injection back unseen", (_, path, said) => {
    expect(() => noInsertedCss(path, "export const x = 1")).toThrow(said)
  })

  it("refuses a file it has no patch for", () => {
    expect(() => noInsertedCss("/x/node_modules/other/index.js", "")).toThrow(/no patch/)
  })
})
