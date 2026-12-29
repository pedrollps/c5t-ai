"""Bridges that hand a task to an outside coding agent CLI and read back what it did.

Each bridge (codex/, agy/) drives the vendor's own CLI on the user's own sign-in, read-only
by default, and returns a RunResult plus a receipt for the judge. Shared parts: contract,
process, snapshot, protected, receipt, runner, hook_shim.
"""

__version__ = "0.1.0a1"
