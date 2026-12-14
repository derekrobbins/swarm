// Loaded into each Pi worker by Swarm's Pi module.
//
// Registers swarm_report, a reporting tool whose parameters are the worker's result
// schema, so Pi checks the arguments against the schema before the call succeeds; it ends
// the run. Also registers each tool Swarm serves from its own process (web search, module
// tools) as a proxy to Swarm's tool bridge. The worker never holds credentials.
//
// When the worker's agent lists subagents, registers dispatch_agent, which runs a subagent
// as a child Pi process on the worker's model and returns its final answer. Pi has no
// subagents of its own. Calls wait for one another, so one subagent runs at a time, within
// the worker's model-server slot. A child is not detached: it stays in the worker's process
// group, so it ends with the worker at its time limit.
import { spawn } from "node:child_process";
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

  const subagentsFile = process.env.SWARM_SUBAGENTS;
  if (subagentsFile) {
    // {name: {description, prompt, tools}}: each subagent's persona and the Pi tools it keeps,
    // already narrowed to the worker's own native tools.
    const subagents = JSON.parse(readFileSync(subagentsFile, "utf8"));
    const command = JSON.parse(process.env.SWARM_PI_COMMAND);
    const names = Object.keys(subagents);
    let queue = Promise.resolve();
    pi.registerTool({
      name: "dispatch_agent",
      label: "Dispatch agent",
      description:
        "Hand a task to a subagent and get back its final answer. A subagent starts with none of your " +
        "context, so put everything it needs in the task. Subagents run one at a time. You may dispatch:\n" +
        names.map((name) => `- ${name}: ${subagents[name].description}`).join("\n"),
      parameters: {
        type: "object",
        properties: {
          agent: { type: "string", enum: names, description: "The subagent to hand the task to." },
          task: { type: "string", description: "The task, with everything the subagent needs to do it." },
        },
        required: ["agent", "task"],
        additionalProperties: false,
      },
      async execute(_toolCallId, params, signal) {
        const run = queue.then(() => runSubagent(command, subagents, params, signal));
        queue = run.catch(() => {});
        const text = await run;
        return { content: [{ type: "text", text }], details: { agent: params.agent } };
      },
    });
  }
}

function runSubagent(command, subagents, { agent, task }, signal) {
  const subagent = subagents[agent];
  if (!subagent) {
    return Promise.reject(new Error(`no subagent named ${agent}; you may dispatch ${Object.keys(subagents).join(", ")}`));
  }
  if (signal?.aborted) return Promise.reject(new Error("cancelled"));
  const tools = subagent.tools.length ? ["--tools", subagent.tools.join(",")] : ["--no-tools"];
  // Pi reads a message starting with @ as a file to include, even after --, so the task is
  // headed: it never starts with @.
  const args = [...command.slice(1), ...tools, "--system-prompt", subagent.prompt, "--", "Task:\n\n" + task];
  return new Promise((resolve, reject) => {
    const child = spawn(command[0], args, { stdio: ["ignore", "pipe", "pipe"] });
    const answer = { text: null, error: null };
    let pending = "";
    let stderr = "";
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      const lines = (pending + chunk).split("\n");
      pending = lines.pop();
      for (const line of lines) readEvent(line, answer);
    });
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk) => { stderr = (stderr + chunk).slice(-2000); });
    const abort = () => child.kill("SIGKILL");
    signal?.addEventListener("abort", abort, { once: true });
    child.on("error", (e) => {
      signal?.removeEventListener("abort", abort);
      reject(new Error(`could not start subagent ${agent}: ${e.message}`));
    });
    child.on("close", (code) => {
      signal?.removeEventListener("abort", abort);
      readEvent(pending, answer);
      if (signal?.aborted) reject(new Error("cancelled"));
      else if (answer.error) reject(new Error(`subagent ${agent} failed: ${answer.error}`));
      else if (code) reject(new Error(`subagent ${agent} exited with code ${code}: ${stderr.trim()}`));
      else if (answer.text === null) reject(new Error(`subagent ${agent} gave no answer`));
      else resolve(answer.text);
    });
  });
}

// Keeps the text of the subagent's last answer from Pi's JSON event stream, and whether its
// last response failed.
function readEvent(line, answer) {
  let event;
  try {
    event = JSON.parse(line);
  } catch {
    return;
  }
  const message = event?.type === "message_end" ? event.message : null;
  if (event?.type === "auto_retry_end" && event.success === false) {
    answer.error = event.finalError || answer.error || "the model server failed the response";
  }
  if (!message || message.role !== "assistant") return;
  if (message.stopReason === "error") {
    answer.error = message.errorMessage || "the model server failed the response";
    return;
  }
  answer.error = null;
  const text = (message.content || []).filter((c) => c.type === "text").map((c) => c.text).join("");
  if (text.trim()) answer.text = text;
}
