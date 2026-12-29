"""A pytest plugin that runs tests in a seeded random order, to catch tests that need another first.

Load it with ``-p <this module>`` and set ``C5T_SHUFFLE_SEED``. Like pytest-randomly's default,
it shuffles the order of the test files, then the tests inside each file, so a file's shared
setup still runs once. The same seed gives the same order in every xdist worker, which xdist
needs. Without the seed it changes nothing.
"""

from __future__ import annotations

import os
import random
from itertools import groupby


def pytest_collection_modifyitems(session, config, items) -> None:
    seed = os.environ.get("C5T_SHUFFLE_SEED", "")
    if not seed:
        return
    rng = random.Random(seed)  # noqa: S311 (test order, not security)
    by_file = groupby(items, key=lambda item: item.nodeid.split("::")[0])
    files = [list(group) for _, group in by_file]
    rng.shuffle(files)
    for group in files:
        rng.shuffle(group)
    items[:] = [item for group in files for item in group]
