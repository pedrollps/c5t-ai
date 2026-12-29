"""field.ccx_dat: the .dat reader's rules, and the Rust reader giving the very same numbers."""

from __future__ import annotations

import random
import shutil
import subprocess
from pathlib import Path

import pytest

from c5t.verification.packs.field import ccx_beam, ccx_dat

TRICKY = [
    b"\n displacements (vx,vy,vz) for set TIP and time  0.1E+01\n\n 7 1.0E-03 2.0E-03 -3.5E-04\r\n",
    b"1 0 0 1\r2\x0b0\x0c0\t2",
    b"x 1 2 3\n1 2 3\n1 2 3 4 5\n-1 0 0 9\n1.0 0 0 9\n",
    b"   12   0   0   4.25E+00   \n\n\n",
    b"3 0 0 inf\n4 0 0 -1.\n5 0 0 .5e1\n",
    b"",
]
BAD = [b"1 0 0 abc\n", b"1 0 0 1_0\n", b"1 0 0 \xff\n"]


def test_python_rules() -> None:
    assert ccx_dat.uz_python(TRICKY[0]) == [-3.5e-4]
    assert ccx_dat.uz_python(TRICKY[1]) == [1.0, 2.0]
    assert ccx_dat.uz_python(TRICKY[2]) == []
    for text in BAD:
        with pytest.raises(ValueError):
            ccx_dat.uz_python(text)


def _fuzz(seed: int, rows: int) -> bytes:
    rng = random.Random(seed)  # noqa: S311 (test data, not secrets)
    parts = [b" ", b"  ", b"\t", b"\x0b", b"\x0c"]
    ends = [b"\n", b"\r\n", b"\r", b"\n\n"]
    out = []
    for i in range(rows):
        kind = rng.random()
        if kind < 0.8:
            cols = [str(i + 1).encode()] + [f"{rng.uniform(-1, 1):.6E}".encode() for _ in range(3)]
        elif kind < 0.9:
            cols = [b"displacements", b"(vx,vy,vz)", b"for", b"set", b"NALL"]
        else:
            # never a node row: the first token is never all digits
            cols = [rng.choice([b"x", b"1.5", b"-2"]) for _ in range(rng.randint(0, 6))]
        out.append(rng.choice(parts).join(cols) + rng.choice(ends))
    return b"".join(out)


@pytest.fixture(scope="module")
def rust():
    pytest.importorskip("c5t_ccx_read")
    from c5t_ccx_read import uz_column

    return uz_column


def _same(rust, path: Path) -> None:
    data = path.read_bytes()
    try:
        want: object = ccx_dat.uz_python(data)
    except ValueError:
        want = ValueError
    try:
        got: object = rust(str(path))
    except ValueError:
        got = ValueError
    assert got == want


def test_rust_matches_python_on_tricky_and_fuzzed_files(rust, tmp_path: Path) -> None:
    cases = [*TRICKY, *BAD, *(_fuzz(seed, 400) for seed in range(30)), _fuzz(99, 200_000)]
    for n, data in enumerate(cases):
        path = tmp_path / f"case{n}.dat"
        path.write_bytes(data)
        _same(rust, path)


@pytest.mark.skipif(shutil.which("ccx") is None, reason="CalculiX (ccx) is not installed")
def test_rust_matches_python_on_real_calculix_files(rust, tmp_path: Path) -> None:
    ccx = str(shutil.which("ccx"))
    beam = {"length": 1.0, "width": 0.05, "height": 0.1, "E": 2.1e11, "nu": 0.3, "load": 1000.0}
    for mesh in [(4, 1, 1), (8, 2, 2), (16, 2, 4)]:
        (tmp_path / "beam.inp").write_text(ccx_beam.deck(beam, mesh), encoding="utf-8")
        subprocess.run([ccx, "-i", "beam"], cwd=tmp_path, capture_output=True, check=True)
        dat = tmp_path / "beam.dat"
        assert ccx_dat.uz_python(dat.read_bytes())
        _same(rust, dat)


def test_the_reader_in_use_is_named(monkeypatch) -> None:
    assert ccx_dat.reader() in {"rust", "python"}
    monkeypatch.setattr(ccx_dat, "_FAST", None)
    path_text = b"1 0 0 2.5\n"
    assert ccx_dat.reader() == "python"
    assert ccx_dat.uz_python(path_text) == [2.5]
