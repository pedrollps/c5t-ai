// Test driver: loads the rendered c5t Pi extension with a fake `pi`, fires one tool_call, prints the result.
import { pathToFileURL } from "node:url";

const [extensionPath, eventJson, cwd] = process.argv.slice(2);
const handlers = {};
const fakePi = { on: (name, fn) => { handlers[name] = fn; } };
const mod = await import(pathToFileURL(extensionPath).href);
mod.default(fakePi);
const ctx = { cwd, model: { id: "copilot/gpt-5.5" }, sessionManager: { getSessionId: () => "s-1" } };
const result = await handlers.tool_call(JSON.parse(eventJson), ctx);
const trust = await handlers.project_trust({ cwd }, ctx);
process.stdout.write(JSON.stringify({ result: result ?? null, trust }) + "\n");
