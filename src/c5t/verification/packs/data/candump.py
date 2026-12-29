"""Use a strict candump subset only for the timestamp, identifier and payload readers."""

from collections import namedtuple
from struct import Struct

try:
    from c5t.core import native_io
except ImportError:  # Independently installed packs can have an older c5t-core.
    native_io = None


_FRAME = Struct("<dHB8s")
Frame = namedtuple("Frame", "timestamp arbitration_id data")


def frames(path):
    if path.suffix != ".log" or native_io is None or not native_io.enabled():
        return None
    try:
        if not 65536 <= path.stat().st_size <= 128 * 1024**2 or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = native_io.transform("can1", stream=stream)
    except OSError:
        return None
    if not raw or len(raw) % _FRAME.size:
        return None
    return (Frame(t, ident, data[:size]) for t, ident, size, data in _FRAME.iter_unpack(raw))
