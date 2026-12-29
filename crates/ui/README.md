# c5t ui in Rust

The c5t screens, written in Rust and opened by Herdr in panes. Tested in the cloud on Linux and
on a Windows cross-build (x86_64-pc-windows-gnu): 44 tests, clippy and rustfmt clean. Inside
Herdr 0.9.5 the layout action opened Anexo A, evidence, ops and decision panes. Prebuilt
binaries are not committed; build with `cargo build --release`. Not checked yet: running on
Windows itself.

## What it is

One program, `c5t-ui`, built with ratatui (MIT) on crossterm (MIT). Herdr opens it in panes.
It reads the receipts, Anexo A and the `--json` output of the c5t commands named in `ui.toml`
(unknown keys refused; `ui.example.toml` lists them all), and never opens SQLite.

| Screen | Key | What it shows |
|---|---|---|
| Anexo A | `a` | one row per claim, coloured result, `!` where annex and receipts disagree; Enter opens the claim's cards |
| Evidence | `e` | one card per receipt; `c` copies the reproduce command (OSC 52, so the terminal or Herdr puts it on the clipboard); inside Herdr, `x` shows the command and a second `x` runs it in a new pane below (split without focus, then `herdr pane run`, in the screen's folder; several commands become one line joined by `&&`; any other key forgets it); Esc goes back |
| Book check | `b` | items to compare; `m` Matches, `n` Does not match (appended to `decisions.jsonl`), `v` opens the side-by-side page in the browser |
| Trace gallery | `g` | pictures, pages and Rerun recordings; Enter opens one in the outside viewer |
| Ops | `o` | open handoffs, brake per intent, dead ends, tokens per agent with a bar chart |
| Decision | `d` | the meeting's question, options with their evidence, who is ready; read only |
| Diff review | `f` | changed files and coloured hunks, author hidden; read only |

`r` reloads, `q` quits, PgUp/PgDn scroll. Command line:
`c5t-ui annex|evidence|book|gallery|ops|decision|diff [--print] [--json]`, `c5t-ui notify`,
`c5t-ui check-config`. `--json` works for annex and ops.

Nothing on these screens can approve: lifting a brake stays `c5t-session reset --by owner`,
deciding stays `c5t-decisions decide`, and the approval key (D3) is still the owner's choice.

## Herdr

`herdr-plugin/herdr-plugin.toml` declares one pane per screen (`bin/c5t-ui <screen>`, Anexo A
as a tab, book check zoomed, the rest as splits) and two actions:

- **c5t: open the c5t layout** (`c5t-ui layout`): Anexo A in a new tab, evidence to its right,
  ops under Anexo A, decision under evidence. Book check, gallery and diff open on demand from
  Herdr's plugin pane list. `c5t-ui layout --dry-run` prints the `herdr plugin pane open`
  commands instead of running them.
- **c5t: announce new FAILs** (`c5t-ui notify`): `herdr notification show` for FAILs not seen before.

`keys.example.toml` binds them to `prefix+c` and `prefix+shift+c` if the owner wants keys.
Inside Herdr, `c5t-ui` finds its settings in `ui.toml` in the plugin's config folder
(`herdr plugin config-dir c5t.ui`) when there is no `--config`, `C5T_UI_CONFIG` or `./ui.toml`.
If a pane can't start (a bad `ui.toml`, say), it shows the error and waits for Enter instead of
vanishing.

Checked against the real Herdr 0.9.5 in the cloud (a throwaway copy with its own home folder,
nothing kept): `herdr plugin link` accepted the manifest, the layout action opened the four
panes, and `herdr pane read` showed Anexo A, ops and decision drawing the fixture's data. Not
checked: Herdr on Windows, and pressing keys inside the panes (the screens' keys are covered by
the headless tests).

## Install and setup scripts (run only after the owner's yes)

Every script only prints what it would do unless given `--yes` / `-Yes`. None needs admin
rights, and none changes Herdr's own config.

| Script | What it does with yes |
|---|---|
| `setup/install-herdr-pop.sh` | downloads Herdr 0.9.5 for Linux, checks sha256 `14d9e8bc...929d`, puts it in `~/.local/bin/herdr` |
| `setup/install-herdr-windows.ps1` | downloads the Herdr 0.9.5 Windows zip, checks sha256 `d2c6c9c9...1cbf`, unpacks it to `%LOCALAPPDATA%\Programs\Herdr\0.9.5`; `-AddToPath` also adds that folder to the user PATH |
| `setup/setup-c5t-plugin-pop.sh` | checks `dist/c5t-ui-linux-x86_64` against `dist/SHA256SUMS`, copies it to `herdr-plugin/bin/c5t-ui`, runs `herdr plugin link`, copies a `ui.toml` into the plugin's config folder |
| `setup/setup-c5t-plugin-windows.ps1` | the same on Windows with `c5t-ui.exe` |

The Herdr checksums come from Herdr's own release manifest (`distribution/latest.json` at commit
fc0f99a); I downloaded both files here and they match. The Pop scripts are tested
(`tests/setup.rs`: dry run, wrong checksum refused, install, plugin link with a fake herdr);
the PowerShell scripts have not been run (no PowerShell in the cloud).

## Does the PC need Rust?

No. `dist/` has prebuilt binaries, so the PC needs no Rust toolchain:

| File | For | sha256 |
|---|---|---|
| `dist/c5t-ui-windows-x86_64.exe` | Windows 11 | see `dist/SHA256SUMS` |
| `dist/c5t-ui-linux-x86_64` | Pop!_OS | see `dist/SHA256SUMS` |

Built here with rustc 1.97.0 (stable), the Windows one with the MinGW-w64 13.2 linker
(`x86_64-pc-windows-gnu`), release profile (stripped, LTO). The Linux binary ran all tests here;
the Windows binary has never been run (no Windows in the cloud). Rebuilding on the PC instead
would mean installing rustup, which needs the owner's yes.

## Checked in the cloud on 2026-12-23 (before the Python screens were dropped)

- `cargo test`: 44 tests pass (19 unit; on the fixture 7 data and 10 screens drawn headless with
  ratatui's TestBackend and driven by keys; 6 Herdr manifest, layout, new-pane run and agents; 2 setup scripts).
- Inside Herdr the ops screen starts with an Agents section: each pane's agent state from
  `herdr pane list` (working green, waiting on a person amber, error red). Outside Herdr the
  section is left out. Tried on real Herdr 0.9.5.
- The new-pane run was also tried on real Herdr 0.9.5 in the cloud: two `x` presses opened a pane
  under the evidence screen, in the same folder, and typed the reproduce line there.
- The ops screen has a narrow form below 100 columns (lead cell in 5 columns, rows cut with `…`
  instead of wrapping, shorter bars), so it fits a side pane.
- `cargo clippy --all-targets`: clean, with the packs' limits (`clippy.toml`: 50 lines per
  function, complexity 10). `cargo fmt`: applied.
- The `--print` text of all seven screens and the `--json` of annex and ops matched the old
  Python ui's on the same fixture (that parity script went with the Python ui).
- Every `.rs` starts with a `//!` line saying its job; `c5t-map` now reads those too.

## Known differences from the old Python ui (for reading old outputs)

- A receipt field that is an object shows as compact JSON (`{"n":1}`, Python shows `{"n": 1}`),
  and a true/false value shows as `true` (Python: `True`).
- When a receipt has no `receipt_sha256`, both hash the receipt's JSON; floats can be written
  differently by the two languages, so that fallback hash can differ. Real receipts carry
  their own hash.
- No inline pictures: pictures always open in the outside viewer, which the owner picked.

## Files

| File | Job |
|---|---|
| `src/config.rs` | reads ui.toml |
| `src/source.rs` | runs a `--json` command (argv, no shell, 60 s limit) or reads a file |
| `src/verdict.rs`, `src/receipts.rs`, `src/annex.rs`, `src/evidence.rs` | receipts, Anexo A rows, cards |
| `src/book.rs`, `src/gallery.rs`, `src/viewer.rs` | book check, traces, outside viewer |
| `src/ops.rs`, `src/meeting.rs`, `src/diffview.rs` | ops, decision and diff data |
| `src/notify.rs` | announces new FAILs through `herdr notification show` |
| `src/data.rs`, `src/app.rs`, `src/screens/*.rs`, `src/theme.rs`, `src/tui.rs` | loading, state, drawing, the run loop |
| `src/herdr.rs` | the layout action: opens the panes through `herdr plugin pane open` |
| `src/print.rs`, `src/main.rs`, `src/clock.rs`, `src/hashing.rs` | text and JSON output, command line, helpers |

## For the PC session

1. With the owner's yes, run the setup scripts (Herdr, then the plugin), then
   `herdr plugin action invoke c5t.ui.layout`, and look at each pane on Windows and on Pop.
2. Check that Herdr on Windows starts `bin/c5t-ui` as `bin\c5t-ui.exe` (Windows adds `.exe`
   to a name without one; if it doesn't, change the manifest commands to `bin/c5t-ui.exe` for
   Windows).
3. Run `cargo test` once (with the owner's yes for the Rust toolchain if it isn't there), or at
   least the prebuilt binaries on the fixture: the test paths moved on 2026-12-25 and have not
   been compiled since.
4. Match `[fields]` to the real receipt v2.

## Windows scripts tested in the cloud (2026-12-24)

`sh tools/test-windows-scripts.sh PWSH HERDR` runs both Windows setup scripts with PowerShell
7.5 on Linux: syntax check, the PowerShell script linter (PSScriptAnalyzer, no findings),
print-only runs, then real runs on a copy with a throwaway home: the Herdr zip downloads,
matches its sha256 and unpacks; the c5t-ui.exe copy matches dist/SHA256SUMS and `herdr plugin
link` registers the plugin. Still Windows-only on the PC: the user PATH change (-AddToPath)
and running herdr.exe itself.
