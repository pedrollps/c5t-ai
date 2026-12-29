"""Create executable Python fixture tools for tests on Windows and POSIX."""

import os
import sys
from pathlib import Path


def python_tool(path: Path, body: str) -> Path:
    if os.name == "nt":
        from distlib.scripts import ScriptMaker

        source = path.parent / "fixture-source"
        source.mkdir(exist_ok=True)
        script = source / path.stem
        script.write_text("#!python\n" + body, encoding="utf-8", newline="\n")
        maker = ScriptMaker(str(source), str(path.parent))
        maker.force = True
        maker.make(script.name)
        return path.with_suffix(".exe")
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return path
