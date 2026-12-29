# c5t-offload: GPU-heavy runs on Kaggle

For runs the PC's 8 GB card can't handle. c5t sends a job to Kaggle through Kaggle's own
command (`kaggle`, Apache-2.0), waits, downloads the outputs and checks them before anything
uses them. It never judges results; the packs' checks do that afterwards, on the PC.

    c5t-offload plan job.toml                          # what would be uploaded, with hashes and a plan id
    c5t-offload run job.toml --work runs/x --confirm PLAN_ID
    c5t-offload fetch job.toml --work runs/x           # wait, download, check, write receipt.json
    c5t-offload verify job.toml --work runs/x          # check the downloaded outputs again

**A job** (`job.toml`) names a Python script, its input files, the GPU (T4 by default) and a
time limit. The inputs go up as a private Kaggle dataset; the script runs as a private notebook
with the internet off.

**What keeps it safe.**
- Nothing is uploaded until `run` gets the plan id that `plan` printed, so the exact files and
  hashes were seen first. A changed file gives a new plan id.
- Jobs are always private and offline; a job asking for public or internet is refused.
- Files that look like keys or passwords (`.env`, `*.pem`, `kaggle.json`, `*token*`, ...) are
  never uploaded, and inputs must sit inside the job folder.
- Kaggle's sign-in stays the owner's, in the kaggle command's own settings; c5t never reads it.

**What comes back is checked.** A small wrapper runs on Kaggle around the script and writes
`c5t-manifest.json`: the hash of every input it saw and every output it wrote, the script's
hash, the GPU and the time taken. After download, the receipt says OK only if every output
matches the manifest, the inputs match the plan, the script is the same and Kaggle reports the
run complete; otherwise ERROR with the reasons.

**Tested in the cloud** with a stand-in for the kaggle command that keeps datasets and runs the
script locally the way Kaggle would; the job settings file uses only keys the real kaggle
command (2.2.6) reads. 14 tests, on an invented practice job. Not tested: a real Kaggle run,
which needs the owner's account. Installing the kaggle command and signing in are their, on the PC.
