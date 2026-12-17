// A build-time loader for dependencies that add a <style> element to the page at run time,
// which the content security policy refuses (it allows no inline style). It makes each
// injection return at once; the rules it would have added come from a file instead
// (globals.css). It refuses a file without the expected code, so that an upgrade that changes
// how a dependency injects fails the build rather than bringing the violation back.
// tests/test_web_static.py checks the built scripts for the injection as well.
const PATCHES = [
  {
    // Sonner adds its stylesheet at import; globals.css imports sonner/dist/styles.css.
    package: "sonner",
    marker: "function __insertCSS(code) {",
  },
  {
    // react-remove-scroll (Radix's scroll lock for modal sheets, menus and dialogs) adds the
    // rules that stop the page scrolling through react-style-singleton; globals.css has them,
    // keyed on the data-scroll-locked attribute that it still sets on <body>.
    package: "react-style-singleton",
    marker: "add: function (style) {",
  },
]

module.exports = function noInsertedCss(source) {
  const path = this.resourcePath.split("\\").join("/")
  const patch = PATCHES.find((p) => path.includes(`/node_modules/${p.package}/`))
  if (!patch) {
    throw new Error(`no-inserted-css: no patch for ${this.resourcePath}`)
  }
  if (!source.includes(patch.marker)) {
    throw new Error(`no-inserted-css: ${patch.package} no longer has "${patch.marker}"; check how it adds its styles`)
  }
  return source.replace(patch.marker, `${patch.marker}\n  return\n`)
}
