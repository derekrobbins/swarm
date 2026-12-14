// Loads swarm-extension.js the way Pi does, with a stand-in for Pi's extension interface,
// and executes one of the tools it registers. The stand-in Pi runs this when a recorded
// stream says a tool was called, so the extension's own code is what reaches the tool bridge.
//
//   node run_extension.mjs <extension file> <tool name> <arguments as JSON>
import { readFileSync } from "node:fs";

const [extension, name, args] = process.argv.slice(2);
const tools = new Map();
// Imported from its text, so it loads as a module whatever the file's extension implies.
const source = readFileSync(extension, "utf8");
const { default: activate } = await import("data:text/javascript," + encodeURIComponent(source));
activate({ registerTool: (tool) => tools.set(tool.name, tool) });
if (!tools.has(name)) {
  console.error(`the extension registered no tool named ${name}; it registered ${[...tools.keys()].join(", ")}`);
  process.exit(2);
}
const result = await tools.get(name).execute("call-1", JSON.parse(args), undefined);
console.log(JSON.stringify(result));
