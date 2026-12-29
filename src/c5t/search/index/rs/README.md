# c5t index word counting (Rust, optional)

The owner asked to settle Rust by measurement ("Yes, measure it", Dec 26). The PC index build spends
most of its time counting words per section; this piece does only that, as a Python extension
(PyO3, abi3 for Python 3.11 and newer). `index/src/c5t.search.index/words.py` uses it when it is
installed and its own Python code otherwise, so nothing breaks without it.
`C5T_INDEX_PURE_PYTHON=1` forces the Python code.

## Same answers

On every word count of a real build (168,158 sections from 41,500 files: Python's own library
and a full virtual environment), the Rust and Python counts give the same lists, 0 differences.
`index/tests/test_words.py` checks both against a word-by-word count on tricky text.

## Measured in the cloud (Linux, 4 cores, Dec 26)

| What | Python | Rust |
|---|---|---|
| word counting only, 168,158 sections, 7 runs | 13.6 s median (13.2 to 16.0) | 4.8 s median (4.4 to 5.3) |
| whole build, 41,500 files, warm cache, 3 runs | 22.7 / 24.9 / 27.2 s | 14.5 / 14.7 / 15.4 s |
| whole build, 41,500 files, cold cache, 3 runs | 31.5 / 33.8 / 35.0 s | 18.8 / 19.0 / 21.0 s |
| whole build, 110,000 files, warm, 2 runs | 53.6 / 47.8 s | 31.7 / 28.5 s |
| whole build, 110,000 files, cold, 2 runs | 85.0 / 69.9 s | 47.5 / 50.6 s |

About 40% off every whole build, growing with the number of files.

## Builds

`dist/` holds the two wheels with `SHA256SUMS`: Linux (manylinux 2.34, so Pop 24.04 and newer)
and Windows (cross-built with MinGW; not yet run on Windows). Install into c5t's own Python only,
with the owner's yes: `pip install dist/<wheel>`. Rebuild: `maturin build --release` (add
`--target x86_64-pc-windows-gnu -i python3.11` for Windows). clippy and rustfmt clean.

Dec 26: moved from PyO3 0.25 to 0.30 because the new license and security check (cargo-deny) found two
known problems in 0.25 (RUSTSEC-2026-0176, RUSTSEC-2026-0177; c5t used neither function). Rebuilt:
still 0 differences on the 168,158 sections, word counting 11.8 s in Python against 3.9 s in Rust.

Dec 26, later: words keep their accented letters (folded: "tensão" is "tensao"), in both Python
and Rust. Before, both cut Portuguese words apart at the first accent. Still 0 differences between
the two on the 168,158 index-build sections, the owner's 446 plan sections and 20,000 fuzzed texts;
word counting 13.9 s in Python against 4.4 s in Rust (plain ASCII text skips the folding).
