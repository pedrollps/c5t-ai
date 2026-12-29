"""Call the bundled Linux I/O filter with no shell or Python extension dependencies."""

import os
import platform
import subprocess
import sys
from pathlib import Path

HELPER = Path(__file__).resolve().parent / "native" / "c5t-io-linux-x86_64"


def enabled():
    return (
        os.environ.get("C5T_NATIVE_IO", "1") == "1"
        and sys.platform == "linux"
        and platform.machine() == "x86_64"
        and HELPER.is_file()
        and os.access(HELPER, os.X_OK)
        and not HELPER.is_symlink()
    )


def transform(mode, *, payload=None, stream=None):
    """Discard partial output on unsupported data, timeout or a missing executable."""
    try:
        proc = subprocess.run(  # noqa: S603 (fixed private helper)
            [str(HELPER), mode],
            input=payload,
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None
