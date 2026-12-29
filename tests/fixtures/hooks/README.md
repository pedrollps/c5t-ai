# Hermes pre_tool_call fixtures

Captured from this machine on 2026-11-29 with a temporary `pre_tool_call` shell hook
(`matcher: write_file`, then `matcher: terminal`) and a headless `hermes -p opencode` run.
The hook wrote the production JSON payload to disk; the hook configuration was removed afterwards.
Session IDs, request IDs and local paths are sanitized to stable placeholders; the JSON shape
and value types are unchanged.

Files:
- `hermes_write_file.json` — `tool_name: write_file`, `tool_input.path`.
- `hermes_terminal.json` — `tool_name: terminal`, `tool_input.command`.

OpenCode plugin payload is NOT captured: the installed `opencode.BAT` is only
`hermes -p opencode`, so there is no real OpenCode TUI process to load
`.opencode/plugins/c5t-intent.js`.

## OpenCode capture (real 1.19.6)

Installed locally under `.../cache/scratch/hermes-h0-capture/opencode-install` because the
`opencode.BAT` on PATH is only `hermes -p opencode`. The real binary must run under a PTY;
headless `opencode run` hangs at `init` before any model/tool call.

Captured with a throwaway project plugin wrapping `tool.execute.before`, using
`opencode/deepseek-v4.1-flash-free` after `providers login --provider opencode`.

Real shape: `input = {tool, sessionID, callID}` and `output = {args: ...}`. There is no
`tool_input`. Real files: `opencode_write.json`, `opencode_read.json`, `opencode_edit.json`,
`opencode_bash.json`. The real OpenCode build exposes `write`, `read`, `edit`, `bash`; it has no
`patch`/`apply_patch` tool. IDs and paths are sanitized; shape preserved.
