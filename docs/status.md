# Status

c5t is a personal project in active development. This page says plainly what works and what
does not yet.

## Written and tested

- The plan stage loop (all ten states), its calls into memory, the three-try brake, and the
  judge with the gate first.
- The four workflows, on practice data.
- The check packs (data, model, field, firmware, optimization, circuit, control, eCVT, sense,
  reason, writing, Lean statements), on practice fixtures. Real tools such as OpenModelica,
  Lean with Mathlib, ngspice and KiCad are needed for the full checks.
- Memory layers, shelves, catalog, spelling repair and the folder index.
- Paging, with stand-in data.
- The gateway, guard preflight, worker bridges and the hook shim, with stand-in workers.
- Windows Hello and account-prompt approvals.
- The Rust screens inside Herdr.
- Lean: seven registered statements proved with Lean 4 and Mathlib through LeanInteract.

## Not done yet

- Models do not yet speak in a meeting on their own; a model's post is typed in by a session.
- Memory is used first only when the stage is opened with a memory config, and search does not
  start by itself when memory has nothing.
- Two judges exist side by side (an older signed one and the newer `c5t-check`); they still need
  to be merged into one.
- Some install extras are missing, so web search and memory clusters fall back silently unless
  their libraries are installed by hand.
- The gateway does not use the pager yet, and three small llama-server clients do the same job.
- A full type check and some complexity limits are still open, and some scientific comparisons
  against archived results still differ.
- Several design records describe earlier choices and need updating.

## About this snapshot

This repository is a cleaned copy made for showing the project. Prebuilt binaries, local
paths, internal notes and decision records written in Portuguese were taken out, and the old
project name was replaced with c5t throughout. Some tests may fail outside the original
machine because of that, or because an optional tool is not installed.
