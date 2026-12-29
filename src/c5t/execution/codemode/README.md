# c5t-codemode

Code Mode (as in Cloudflare's post): a worker writes one small TypeScript function that calls
c5t's tools, instead of calling them one at a time through the model. The loops and the in-between
results stay inside the code; only the final answer goes back to the model.

Built from what exists (the owner's rule): **pctx** (MIT, Rust with a Deno sandbox, Windows and
Linux builds) does the Code Mode part: it reads an MCP server's tools, shows them to the worker
as a typed TypeScript namespace, and runs the worker's code in a fresh V8 sandbox where the only
way out is those tools. This piece is the small part that was missing: an MCP server (official
MCP Python SDK, MIT) that offers c5t's checks as tools.

    worker  --MCP-->  pctx (list_functions, get_function_details, execute_typescript)
                       '-- runs the code in a sandbox; each C5t.xxx() call -->  c5t-codemode-server
                                                                                 '-- runs the c5t command

- `tools.toml` lists the tools: read-only checks and lookups only (control options, eCVT
  checks, project status). Anything that writes code still goes through the plan OK and the
  hook, never through Code Mode.
- Each tool runs its c5t command in the project folder with the arguments as JSON, and returns
  the command's JSON. A crash, a timeout, a missing program or non-JSON output comes back as
  `{"error": ...}`.
- `pctx.example.json` registers the server with pctx; `pctx code-mode start --stdio` then gives
  a worker the three Code Mode tools.

Tried in the cloud with pctx 1.0.0: pctx listed `C5t.controlOptions` and `C5t.ecvtReengage`; a
worker-style script looped over five damping ratios and returned only `[0.7, 0.8]`; `fetch`,
reading `/etc/passwd` and starting a program were all blocked inside the sandbox.

On the PC (the owner's yes): install pctx (npm `@portofcontext/pctx` or its Windows zip) and the MCP
Python SDK in the packs' Python. Then add pctx to each worker's MCP settings and let its
`execute_typescript` call through the c5t hook. 5 tests, one through real pctx (set C5T_PCTX).
