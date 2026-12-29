"""What a worker sees for one bug: the bench's task text and every project file, tests read-only."""

from __future__ import annotations

from pathlib import Path

from c5t.verification.bugbench.bench import Bench, task_text

SHOWN = ("src/**/*.py", "tests/**/*.py", "pytest.ini")


def project_files(project: Path) -> list[tuple[str, str]]:
    """(relative path, text) of the files a worker may read, in path order."""
    seen: dict[str, str] = {}
    for pattern in SHOWN:
        for path in sorted(project.glob(pattern)):
            rel = path.relative_to(project).as_posix()
            if "__pycache__" not in rel:
                seen[rel] = path.read_text("utf-8")
    return sorted(seen.items())


def build(bench: Bench, bug: str) -> str:
    """The full prompt: task, files, and the one answer format the scorer reads."""
    parts = [task_text(bench, bug), "Project files:"]
    for rel, text in project_files(bench.project):
        parts.append(f"=== {rel} ===\n{text.rstrip()}\n")
    parts.append("Answer with one unified diff in a ```diff block, and nothing else in it.")
    return "\n".join(parts)
