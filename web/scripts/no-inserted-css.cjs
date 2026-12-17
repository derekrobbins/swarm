// A build-time loader for sonner. At import, sonner adds its stylesheet to the page as a
// <style> element, which the content security policy refuses (it allows no inline style).
// The same rules are imported as a file in globals.css, so this makes sonner's own
// injection return at once. It refuses a sonner without the function, so that an upgrade
// that changes how sonner injects fails the build rather than bringing the violation back.
const MARKER = "function __insertCSS(code) {"

module.exports = function noInsertedCss(source) {
  if (!source.includes(MARKER)) {
    throw new Error("no-inserted-css: sonner no longer defines __insertCSS; check how it adds its styles")
  }
  return source.replace(MARKER, `${MARKER}\n  return\n`)
}
