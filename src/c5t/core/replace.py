"""Move a finished temp file over its target, retrying while Windows holds the target open."""

from __future__ import annotations

import os
import sys
import time

TRIES = 10
WAIT_S = 0.05


def replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    """os.replace, retried on Windows while another process (OneDrive, antivirus, a reader) has
    the target open; on Linux and Pop it is one plain os.replace."""
    for attempt in range(TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == TRIES - 1:
                raise
            time.sleep(WAIT_S * (attempt + 1))
