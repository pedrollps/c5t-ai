"""Names vulture can't see used: dataclass fields read through asdict and JSON."""

mtime_ns  # entry.Entry, read back by lookup.file_state from JSON
note  # entry.Entry, shown in the folder index
unit  # sections.Section, returned by find
