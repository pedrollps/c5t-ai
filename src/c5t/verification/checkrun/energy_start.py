"""Build the energy wrapper's BenchModel instance from the runner-owned record."""

import json
import math
import re


def initialized(energy, train, data, dt):
    wrapper = energy["wrapper"]
    if wrapper.count("@BENCH_INSTANCE@") != 1 or re.search(r"\bBenchModel\b", wrapper):
        raise ValueError("use exactly one @BENCH_INSTANCE@ and no other BenchModel instance")
    y0 = float(data["y"][0])
    dy0 = (float(data["y"][1]) - y0) / dt
    if not math.isfinite(y0) or not math.isfinite(dy0):
        raise ValueError("nonfinite energy initialization")
    path = train.with_name(train.stem + "_u.txt")
    file = json.dumps(str(path))
    instance = f"BenchModel bm(final inputFile={file}, final y0={y0!r}, final dy0={dy0!r});"
    return dict(
        energy,
        wrapper=wrapper.replace("@BENCH_INSTANCE@", instance),
        initialization={"input": path.name, "y0": y0, "dy0": dy0},
    )
