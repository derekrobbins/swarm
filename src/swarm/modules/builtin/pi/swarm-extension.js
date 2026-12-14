// Loaded into each Pi worker by Swarm's Pi module.
//
// Registers swarm_report, a reporting tool whose parameters are the worker's result
// schema, so Pi checks the arguments against the schema before the call succeeds; it ends
// the run. Also registers each tool Swarm serves from its own process (web search, module
// tools) as a proxy to Swarm's tool bridge. The worker never holds credentials.
import { readFileSync } from "node:fs";

export default function (pi) {
  const schema = JSON.parse(readFileSync(process.env.SWARM_RESULT_SCHEMA, "utf8"));
  pi.registerTool({
    name: "swarm_report",
    label: "Report",
    description: "Report your final result. Call this exactly once, as your last action, with the result as its arguments.",
    parameters: schema,
    async execute(_toolCallId, params) {
      return { content: [{ type: "text", text: "Reported." }], details: params, terminate: true };
    },
  });

  const toolsFile = process.env.SWARM_TOOLS;
  const tools = toolsFile ? JSON.parse(readFileSync(toolsFile, "utf8")) : [];
  for (const tool of tools) {
    pi.registerTool({
      name: tool.name,
      label: tool.name,
      description: tool.description,
      parameters: tool.parameters,
      async execute(_toolCallId, params, signal) {
        const response = await fetch(process.env.SWARM_TOOL_BRIDGE, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${process.env.SWARM_TOOL_TOKEN}` },
          body: JSON.stringify({ name: tool.name, args: params }),
          signal,
        });
        const body = await response.json();
        if (body.error) throw new Error(body.error);
        return { content: [{ type: "text", text: JSON.stringify(body.result) }], details: {} };
      },
    });
  }
}
