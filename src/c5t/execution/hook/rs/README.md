# c5t-hook-shim (Rust)

The per-call hook shim rewritten in Rust (the owner's "Rewrite it", Dec 24). It runs on every tool
call of Codex, Antigravity and Pi, so its start-up time is paid on every call:

| | per call (cloud, same call, stand-in hook) |
|---|---|
| Python shim (`harness/src/c5t.execution.harness/hook_shim.py`) | 78 ms |
| Rust shim | 5 ms |

Same decisions, same answers: `tools/parity.py` runs both shims on 78 calls (every harness,
allowed and denied, config and sign-in folders, instruction files, `.c5t/`, a symlink into
`~/.codex`, `link/..`, non-text and broken input, a missing hook, no hook, the log file, bad
command lines) and compares the exit code, stdout, the last stderr line, the JSON the hook
received, and the log lines. All 78 match (Dec 26: two more, folders named through a variable like $PI_CODING_AGENT_DIR).

    python tools/parity.py --rust path/to/c5t-hook-shim

- `src/calls.rs` turns each tool's call into `c5t.hook.call.v1` (as `hook_calls.py`).
- `src/guard.rs` is the shim's own first check (as `hook_guard.py` and `protected.py`).
- `src/pyjson.rs` writes JSON and text exactly as Python's `json.dumps` and `str()` do, so
  even a reason with accents comes out byte for byte the same.
- `dist/` holds ready-made Linux and Windows builds with SHA256SUMS, so no Rust install on the PC.

Kept on purpose: the Python shim stays until the Rust one gives the same answers on every hook
test on the owner's PC (Windows paths, ProgramData, the real hook). One known difference: the Rust
shim also guards its own program file as found by the system, besides the name it was started
with; that only refuses more. Argument prefixes like `--harn` work only in the Python shim.

Built with `CARGO_TARGET_DIR` outside the shared folder; 4 unit tests, clippy clean.
