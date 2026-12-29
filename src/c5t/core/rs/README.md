# c5t-cap: caps for solvers and agent code

One small Rust program, for Windows and Pop, that runs one command under a memory cap, a CPU-time
cap and a wall-time cap, and writes why it ended. c5t's Python side (`c5t.core.caps`) calls it
for OpenModelica checks, CalculiX, Lean, code-mode tools (agent code) and the plan stage's checks;
llama-server gets a memory cap only.

    c5t-cap --memory 4294967296 --cpu-s 600 --wall-s 900 --status st.json -- omc model.mos

The status file gets one JSON line: `{"end": "exit" | "crash" | "time" | "cpu" | "memory", "exit":
code, "cpu_s": ..., "peak_bytes": ..., "why": ...}`. Exit code: the command's own, or 210 (wall
time), 211 (CPU time), 212 (memory), 213 (the launcher itself failed). A cap stop is reported as
INDETERMINATE with its reason, never PASS or FAIL.

- **Windows:** a Job Object with kill on job close and no breakaway. The command starts suspended,
  joins the job, then resumes, so no child starts outside it. Job memory and job CPU (user) time
  limits; a completion port says which one ended the run. Struct sizes are checked at compile time
  against the x64 headers (144, 48, 16 bytes). **Not yet run on Windows: untested until the owner's PC.**
- **Pop / Linux:** its own process group, PR_SET_PDEATHSIG (the command dies with the launcher),
  RLIMIT_CPU, memory through a systemd user scope (MemoryMax, no swap) when there is one, else
  RLIMIT_DATA; the whole group is killed on the wall cap and at the end.

Caps per kind and the `C5T_CAPS` file that changes them: `core/src/c5t.core/caps.py`.

Checked in the cloud (Linux): a normal run passes through; a sleep with a child is stopped at the
wall cap and the child is gone; a busy loop is stopped at the CPU cap; a big allocation is stopped
at the memory cap; a segfault is a crash, not a cap.

Crates: serde_json, libc (Linux), windows-sys (Windows, Microsoft's official bindings), all MIT or
Apache-2.0. Build: `cargo build --release` and `cargo build --release --target
x86_64-pc-windows-gnu`; the two binaries and their SHA256SUMS are in `dist/`.
