# c5t CalculiX result reader (Rust, optional)

The owner asked for it on Dec 26 ("Build it now"), after the timing in c5t-speed-2026-12-26. It reads
the last number of every node row of a CalculiX .dat file, as a Python extension (PyO3, abi3 for
Python 3.11 and newer). `verification/packs/field/ccx_dat.py` uses it when it is installed and
its own Python reader otherwise, so nothing breaks without it. `C5T_CCX_PURE_PYTHON=1` forces the
Python reader. `field.ccx_beam` reads CalculiX's output through `ccx_dat`.

## Same answers

Both readers follow the same byte rules (lines end at `\n` or `\r`, rows split on ASCII
whitespace, a node number is all ASCII digits, a bad number fails the whole read).
`field/tests/test_ccx_dat.py` checks that they give the same list, or both fail, on tricky files,
30 fuzzed files, a 200,000-row fuzzed file and real CalculiX output for three meshes. On the
138 MB file with 2.6 million rows from the timing study, the two lists are identical.

## Measured in the cloud (Linux, 4 cores, Dec 26)

| 138 MB, 2.6 million rows, 7 runs | median | range |
|---|---|---|
| Python reader (bytes, split per line) | 1.48 s | 1.42 to 1.53 s |
| Rust reader | 0.43 s | 0.42 to 0.44 s |

About 3.4x. The beam check's own files are a few KB, so it gains little today; the reader is there
for packs that read whole fields.

## Builds

`dist/` holds two wheels with `SHA256SUMS`: Linux (manylinux 2.34, Pop 24.04 and newer) and
Windows (cross-built with MinGW; not yet run on Windows). The PC script (step 4) and
`c5t-services.sh python` on Pop install the matching wheel into c5t's own Python only when its
sha256 matches. Rebuild: `maturin build --release` (add `--target x86_64-pc-windows-gnu -i
python3.11` for Windows). The gate runs rustfmt, clippy, cargo-deny and cargo-machete on it, and
the suite runs its Rust tests with coverage.
