# Installing c5t

This lists everything c5t uses, as a checklist, for both Windows and Pop!_OS. It was
built from `pyproject.toml`, the Rust crates, the programs the code looks for on PATH, and the
PC helper's list (`scripts/pcprep/src/c5t_pcprep/items.toml`). Licences and links are in
[CREDITS.md](CREDITS.md).

How to read it:

- **Need** (in italics): *required* means c5t can't run without it. *pack* means one pack or feature needs it,
  and that check gives INDETERMINATE (tool missing) without it. *optional* means it's an extra or
  only for later.
- **⚠ missing today** means the code uses it, but no install extra or setup step brings it in, so the
  feature quietly falls back or its tests fail.
- Python libraries come in with uv: `uv sync --extra <name>`. Several extras can go in one command.
- Windows runs Linux-only tools in WSL (Ubuntu). On Pop!_OS they run natively.
- Nothing here installs by itself. The PC helper (`scripts/pcprep`) checks what's there and asks
  before each step.

## 1. Base (both systems)

- [ ] **Python 3.12**: runs c5t (3.12, not 3.13, because rtamt breaks on 3.13). *required*.
  - Windows: python.org installer or `winget install Python.Python.3.12`
  - Pop!_OS: `sudo apt install python3.12 python3.12-venv`
- [ ] **uv**: one venv and one lock for c5t. *required*.
  - Windows: `winget install astral-sh.uv`
  - Pop!_OS: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- [ ] **Git (with Git Bash on Windows)**: repo, judge base commits, hook selftest. *required*.
  - Windows: `winget install Git.Git`
  - Pop!_OS: `sudo apt install git`
- [ ] **c5t core**: the core (needs only jsonschema). *required*.
  - Windows and Pop!_OS: `uv sync`
- [ ] **Rust toolchain (rustup, cargo)**: building the screens, hook shim, launcher and readers from source. *optional (prebuilt files are not committed)*.
  - Windows and Pop!_OS: rustup.rs
- [ ] **OpenSSH (ssh-keygen)**: checks approval signatures (account method). *required*.
  - Windows: built into Windows 10/11
  - Pop!_OS: `sudo apt install openssh-client`
- [ ] **OpenSSL**: the approval tests. *required for tests*.
  - Windows: comes with Git for Windows
  - Pop!_OS: `sudo apt install openssl`
- [ ] **WSL 2 with Ubuntu**: Linux-only tools on Windows (SearXNG, Docker, herdr-architect). *pack*.
  - Windows: `wsl --install -d Ubuntu`
  - Pop!_OS: not needed

## 2. Gate and test tools (developer extras)

`uv sync --extra dev --group pc-dev` brings in ruff, lizard, vulture, import-linter, pytest,
pytest-cov, pytest-xdist, pytest-testmon, pyright, complexipy, coverage, diff-cover, pylint,
pre-commit, hypothesis, pip-audit, mutmut (not on Windows), pyyaml, dirty-equals and pymupdf.

- [ ] **dev extra + pc-dev group**: the gate and the suite. *required to build*.
  - Windows and Pop!_OS: `uv sync --extra dev --group pc-dev`
- [ ] **gitleaks**: secret scan in the gate. *required for the gate ⚠ missing today (2 failing tests)*.
  - Windows and Pop!_OS: github.com/gitleaks/gitleaks releases
- [ ] **cargo-deny**: Rust licence check in the gate. *gate (INDETERMINATE without it) ⚠ missing today*.
  - Windows and Pop!_OS: `cargo install cargo-deny`
- [ ] **cargo-machete**: Rust unused-dependency check in the gate. *gate (INDETERMINATE without it) ⚠ missing today*.
  - Windows and Pop!_OS: `cargo install cargo-machete`
- [ ] **Docker Engine**: benchmark grader and the OpenModelica image in `checkrun`. *pack (benchmarks only)*.
  - Windows: inside WSL (docs.docker.com/engine/install/ubuntu)
  - Pop!_OS: docs.docker.com/engine/install/ubuntu

Note: `pymupdf` in the pc-dev group is AGPL-3.0. The plan replaced it with pypdfium2, so check
whether it can be dropped before the repo goes public.

## 3. Harness, workers and approvals (execution machine)

- [ ] **Node.js LTS**: runs Pi, Codex and Copilot CLI. *required for workers*.
  - Windows: `winget install OpenJS.NodeJS.LTS`
  - Pop!_OS: nodejs.org or `sudo apt install nodejs npm`
- [ ] **Pi (pi coding agent)**: main harness and chat. *required*.
  - Windows and Pop!_OS: from github.com/badlogic/pi-mono
- [ ] **pi-model-fallback 0.6.7**: Pi add-on: next model when one fails. *required*.
  - Windows and Pop!_OS: Pi's add-on install
- [ ] **Codex CLI**: coding worker bridge. *pack*.
  - Windows and Pop!_OS: `npm install -g @openai/codex`
- [ ] **Antigravity CLI (agy)**: coding worker bridge; its terms are the user's to accept. *pack*.
  - Windows and Pop!_OS: antigravity.google
- [ ] **GitHub Copilot CLI**: backup harness. *optional*.
  - Windows and Pop!_OS: `npm install -g @github/copilot`
- [ ] **Windows Hello set up**: approvals on Windows (the default). *required on Windows*.
  - Windows: Settings > Accounts > Sign-in options
  - Pop!_OS: not used
- [ ] **polkit (pkexec)**: approvals on Pop (account prompt). *required on Pop*.
  - Windows: not used
  - Pop!_OS: ships with Pop
- [ ] **bubblewrap, systemd user scope**: worker and solver limits on Pop (Windows uses the c5t-cap Job Object). *required on Pop*.
  - Windows: not used
  - Pop!_OS: `sudo apt install bubblewrap`
- [ ] **c5t-cap launcher**: caps solvers and agent code. *required*.
  - Windows and Pop!_OS: `src/c5t/core/rs/dist` (built)
- [ ] **c5t hook shim**: scope hook on every worker tool call. *required*.
  - Windows and Pop!_OS: `src/c5t/execution/hook/rs/dist` (built)
- [ ] **pctx**: Code Mode (workers write JS that calls tools). *pack*.
  - Windows and Pop!_OS: pctx releases
- [ ] **codemode extra (mcp)**: Code Mode server. *pack*.
  - Windows and Pop!_OS: `uv sync --extra codemode`
- [ ] **Kaggle CLI + account token**: offload GPU-heavy jobs. *optional*.
  - Windows and Pop!_OS: `uv pip install kaggle` (no extra yet ⚠)

## 4. Gateway, router and local models

- [ ] **gateway extra (starlette, uvicorn, httpx)**: the gateway between Pi and the models. *required*.
  - Windows and Pop!_OS: `uv sync --extra gateway`
- [ ] **llama.cpp (llama-server, CUDA build)**: runs tev1 and the local models. *required*.
  - Windows: github.com/ggml-org/llama.cpp releases (CUDA)
  - Pop!_OS: build with `-DGGML_CUDA=ON`
- [ ] **tev1 model file (GGUF)**: router and attention model. *required*.
  - Windows and Pop!_OS: in the models folder llama-server points at
- [ ] **NVIDIA driver (nvidia-smi)**: the scheduler reads GPU memory. *required for local models*.
  - Windows: NVIDIA driver
  - Pop!_OS: already there (driver 595)
- [ ] **oracle extra (httpx) + llama.cpp on a remote VM**: a small model running all day on a remote server. *optional*.
  - Windows and Pop!_OS: `uv sync --extra oracle`

## 5. Search machine

- [ ] **search extra (arxiv, habanero, pyalex, semanticscholar, defusedxml)**: papers from arXiv, Crossref, OpenAlex, Semantic Scholar. *pack*.
  - Windows and Pop!_OS: `uv sync --extra search`
- [ ] **trafilatura**: reads web pages for web search. *pack ⚠ missing today (no extra)*.
  - Windows and Pop!_OS: `uv pip install trafilatura`
- [ ] **SearXNG (its own service)**: finds web pages. *pack ⚠ missing today*.
  - Windows: Docker in WSL (docs.searxng.org)
  - Pop!_OS: Docker (docs.searxng.org)
- [ ] **book extra (pypdfium2)**: book and PDF pages. *pack*.
  - Windows and Pop!_OS: `uv sync --extra book`
- [ ] **Zotero**: read-only PDF library. *optional*.
  - Windows: zotero.org
  - Pop!_OS: zotero.org (Flatpak or tarball)

## 6. Memory machine

- [ ] **SQLite with FTS5**: memory store and search. *required*.
  - Windows and Pop!_OS: comes with Python
- [ ] **sqlite-vec**: fuzzy finds in the memory galaxy. *pack ⚠ missing today (falls back to plain search)*.
  - Windows and Pop!_OS: `uv pip install sqlite-vec`
- [ ] **scikit-learn**: galaxy clusters. *pack ⚠ missing today (falls back to its own k-means)*.
  - Windows and Pop!_OS: `uv pip install scikit-learn`
- [ ] **Obsidian**: opens the memory export. *optional*.
  - Windows and Pop!_OS: obsidian.md

## 7. Verification machine: packs

- [ ] **model extras (model, model-units, model-fmu, model-modelica)**: sims in Python and Modelica, FMUs. *pack*.
  - Windows and Pop!_OS: `uv sync --extra model --extra model-units --extra model-fmu --extra model-modelica`
- [ ] **OpenModelica (omc) + Modelica Standard Library**: Modelica sims. *pack*.
  - Windows: openmodelica.org installer
  - Pop!_OS: openmodelica.org apt repository
- [ ] **rtamt in its own Python 3.12 venv (`.tools/rtamt`)**: signal temporal logic checks (model-stl, control.stl). *pack ⚠ missing today (12 failing tests)*.
  - Windows and Pop!_OS: `uv venv -p 3.12 .tools/rtamt` then `uv pip install rtamt`
- [ ] **field-fem extra (scikit-fem, numpy, scipy)**: FEM checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra field-fem`
- [ ] **CalculiX (ccx)**: FEA solver for the field pack. *pack*.
  - Windows: calculix.de Windows build (ccx_2.21)
  - Pop!_OS: `sudo apt install calculix-ccx`
- [ ] **control extra (python-control, cvxpy, z3, filterpy, pint, scipy)**: control checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra control`
- [ ] **data extra (pandas, pandera, python-can, cantools, canopen, pint)**: data checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra data`
- [ ] **optimization extra (cma, SALib, scipy)**: optimization checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra optimization`
- [ ] **phys, common and paper extras (sympy, latex2sympy2, pint, matplotlib, pillow)**: physics and paper checks (paper in its own venv: latex2sympy2 clashes with model-stl). *pack ⚠ paper tests fail to load in the main venv*.
  - Windows and Pop!_OS: `uv sync --extra phys --extra common`; paper in a second venv
- [ ] **ecvt-units extra (Pint)**: eCVT equations. *pack*.
  - Windows and Pop!_OS: `uv sync --extra ecvt-units`
- [ ] **reason-reason extra (clipspy, z3-solver)**: rules and requirement checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra reason-reason`
- [ ] **sense-sense extra (pint)**: units, balance and limit sanity checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra sense-sense`
- [ ] **Lean 4 via elan, Mathlib, Lake**: formal proofs. *pack*.
  - Windows and Pop!_OS: `elan` installer from github.com/leanprover/elan
- [ ] **lean-leaninteract extra (lean-interact)**: Python link to Lean. *pack*.
  - Windows and Pop!_OS: `uv sync --extra lean-leaninteract`
- [ ] **C compiler (gcc or clang, with ld.lld)**: firmware checks. *pack*.
  - Windows: WinLibs/MSYS2 gcc or LLVM
  - Pop!_OS: already there (`build-essential`)
- [ ] **cppcheck (MISRA addon)**: firmware style checks. *pack*.
  - Windows: cppcheck.sourceforge.io
  - Pop!_OS: `sudo apt install cppcheck`
- [ ] **Arm GNU Toolchain (arm-none-eabi-gcc)**: firmware on the STM32 target. *pack*.
  - Windows: developer.arm.com
  - Pop!_OS: `sudo apt install gcc-arm-none-eabi`
- [ ] **Renode**: firmware runs without the board (UART, timers, GPIO only). *optional*.
  - Windows: renode.io
  - Pop!_OS: renode.io (.deb)
- [ ] **ngspice**: circuit checks. *pack*.
  - Windows: ngspice.sourceforge.io
  - Pop!_OS: `sudo apt install ngspice`
- [ ] **KiCad (kicad-cli)**: design-rule checks. *pack*.
  - Windows: kicad.org
  - Pop!_OS: `sudo apt install kicad`
- [ ] **writing-human extra (dslop, textstat)**: human-writing checks. *pack*.
  - Windows and Pop!_OS: `uv sync --extra writing-human`
- [ ] **Vale**: prose style checks. *pack*.
  - Windows: vale.sh
  - Pop!_OS: vale.sh (release binary)
- [ ] **LaTeX (pdflatex, or Tectonic)**: builds reports and Anexo A. *pack*.
  - Windows: MiKTeX or TeX Live; or Tectonic
  - Pop!_OS: `sudo apt install texlive-latex-extra`; or Tectonic
- [ ] **workerbench extra (inspect-ai)**: worker comparison bench. *optional ⚠ 6 failing tests without it*.
  - Windows and Pop!_OS: `uv sync --extra workerbench`

## 8. Visuals and screens

- [ ] **Herdr**: panes for the c5t screens (Windows build is a beta). *required for screens*.
  - Windows: `crates/ui/setup/install-herdr-windows.ps1`
  - Pop!_OS: `crates/ui/setup/install-herdr-pop.sh`
- [ ] **c5t-ui**: the screens (Anexo A, evidence, ops, decision). *required for screens*.
  - Windows and Pop!_OS: `crates/ui/dist` (built)
- [ ] **herdr-architect + D2**: plan diagrams before the plan OK. *pack (Pop only; not supported on Windows)*.
  - Windows: not supported
  - Pop!_OS: github.com/jordyvanvorselen/herdr-architect, d2lang.com
- [ ] **core-rerun extra (rerun-sdk)**: trace recordings. *pack*.
  - Windows and Pop!_OS: `uv sync --extra core-rerun`
- [ ] **notebooks extra (marimo, matplotlib)**: notebooks and pages. *pack*.
  - Windows and Pop!_OS: `uv sync --extra notebooks`

## Missing today, in one place

These are used by the code but nothing installs them, so the feature falls back or its tests fail:
gitleaks, cargo-deny, cargo-machete, trafilatura, SearXNG, sqlite-vec, scikit-learn, rtamt (its own
venv), inspect-ai, the paper extra (needs its own venv), and Kaggle (no extra). Adding the missing extras is
planned.
