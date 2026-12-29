// c5t scope hook for Pi: every tool call goes to the c5t hook shim first; anything but a clear "allow" blocks it.
//
// Installed as ~/.pi/agent/extensions/c5t-scope.js (global, so it loads before any project
// extension). Rendered by `c5t-harness hook-config pi`, which fills in SHIM_ARGV. It fails
// closed: a shim that can't start, crashes, times out, or answers anything but
// {"decision":"allow"} with exit 0 blocks the call. If this handler itself throws, Pi blocks
// the call too ("Extension failed, blocking execution").
import { spawn } from "node:child_process";

const SHIM_ARGV = /* C5T_SHIM_ARGV */ ["c5t-hook-shim", "--harness", "pi", "--"] /* END */;
const MAX_OUT = 65536;

function timeoutMs() {
  const asked = Number(process.env.C5T_HOOK_TIMEOUT_MS);
  return Number.isFinite(asked) && asked >= 100 && asked <= 120000 ? asked : 30000;
}

export function askShim(payload, argv = SHIM_ARGV, waitMs = timeoutMs()) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (allow, reason) => {
      if (!settled) {
        settled = true;
        resolve({ allow, reason });
      }
    };
    let child;
    try {
      child = spawn(argv[0], argv.slice(1), { stdio: ["pipe", "pipe", "ignore"], shell: false, windowsHide: true });
    } catch (err) {
      done(false, `shim did not start: ${err?.code ?? err}`);
      return;
    }
    let out = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      done(false, `shim gave no answer within ${waitMs} ms`);
    }, waitMs);
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      if (out.length < MAX_OUT) out += chunk;
    });
    child.on("error", (err) => {
      clearTimeout(timer);
      done(false, `shim did not run: ${err?.code ?? err?.message ?? err}`);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code !== 0) {
        done(false, `shim exit ${code}`);
        return;
      }
      let answer;
      try {
        answer = JSON.parse(out.trim().split("\n").pop());
      } catch {
        done(false, "shim answer unreadable");
        return;
      }
      if (answer && answer.decision === "allow") done(true, "");
      else done(false, String(answer?.reason || "denied"));
    });
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify(payload));
  });
}

export function payloadFor(event, ctx) {
  let sessionId = null;
  try {
    sessionId = ctx?.sessionManager?.getSessionId?.() ?? null;
  } catch {
    sessionId = null;
  }
  return {
    event: "tool_call",
    toolName: event?.toolName ?? "",
    toolCallId: event?.toolCallId ?? null,
    parentToolCallId: event?.parentToolCallId ?? null,
    input: event?.input ?? {},
    cwd: ctx?.cwd ?? process.cwd(),
    sessionId,
    model: ctx?.model?.id ?? null,
  };
}

export default function c5tScope(pi) {
  pi.on("tool_call", async (event, ctx) => {
    let verdict;
    try {
      verdict = await askShim(payloadFor(event, ctx));
    } catch (err) {
      verdict = { allow: false, reason: `c5t scope hook error: ${err}` };
    }
    if (verdict.allow) return undefined;
    return { block: true, reason: `c5t scope hook: ${verdict.reason}` };
  });
  // A c5t worker run (C5T_WORKER=1, set by the gateway's launcher) never trusts the project, so
  // a project-local .pi/extensions/ can't load and change a tool call after this check.
  pi.on("project_trust", async () =>
    process.env.C5T_WORKER === "1" ? { trusted: "no" } : { trusted: "undecided" },
  );
}
