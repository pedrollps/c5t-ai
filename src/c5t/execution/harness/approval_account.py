"""Account approvals: your own Windows or Pop account prompt unlocks the signing key, every time.

The fallback where Windows Hello isn't set up, and the method on Pop (the owner, 2026-12-26: "or the
User stuff"). The signing key is an ordinary OpenSSH key kept where only an administrator can
read it: `C:\\ProgramData\\c5t\\approval` (Administrators and SYSTEM only) on Windows,
`/etc/c5t/approval` (root, mode 0600) on Pop. So signing needs the account prompt each time:
Windows' own elevation prompt (UAC) on Windows, polkit's password prompt (pkexec) on Pop. An agent
running as the owner can't read the key or answer either prompt. Checking uses the same OpenSSH
"allowed signers" list as the hardware keys, with this key registered as "account".

Written in the cloud on 2026-12-26: the Pop part was run there with the prompt replaced by a plain
call (tests); the Windows part is untested until it runs on their PC.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .approval_key import NAMESPACE, ApprovalError, SshKeySigner, system_ssh_keygen

TIMEOUT_S = 180


def key_folder() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "c5t" / "approval"  # noqa: SIM112
    return Path("/etc/c5t/approval")


def setup_commands() -> list[str]:
    """What the owner runs once, in an administrator window, to make the account key."""
    folder = key_folder()
    key = folder / "account_key"
    if sys.platform == "win32":
        keygen = system_ssh_keygen()[0]
        return [
            f'New-Item -ItemType Directory -Force "{folder}" | Out-Null',
            f'& "{keygen}" -t ed25519 -N "" -C c5t-account -f "{key}"',
            f'icacls "{folder}" /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" '
            f'"*S-1-5-18:(OI)(CI)F"',
            f'icacls "{key}.pub" /grant "*S-1-5-32-545:R"',
            f'c5t-harness key add "{key}.pub" --name account --account',
        ]
    return [
        f"sudo install -d -m 0755 -o root -g root {folder}",
        f'sudo ssh-keygen -t ed25519 -N "" -C c5t-account -f {key}',
        f"sudo chmod 0600 {key} && sudo chmod 0644 {key}.pub",
        f"c5t-harness key add {key}.pub --name account --account",
    ]


def elevated(argv: list[str]) -> list[str]:
    """argv run behind the account prompt: UAC on Windows, pkexec on Pop.

    C5T_ACCOUNT_RUNNER replaces the prompt with a plain call; only the tests set it."""
    if os.environ.get("C5T_ACCOUNT_RUNNER") == "plain-for-tests":
        return argv
    if sys.platform == "win32":
        root = Path(os.environ.get("SystemRoot", r"C:\Windows"))  # noqa: SIM112
        ps = root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        quoted = ",".join("'" + a.replace("'", "''") + "'" for a in argv[1:])
        command = (
            f"$p = Start-Process -FilePath '{argv[0]}' -ArgumentList {quoted} -Verb RunAs "
            "-Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode"
        )
        return [str(ps), "-NoProfile", "-NonInteractive", "-Command", command]
    return ["/usr/bin/pkexec", *argv]


@dataclass(frozen=True)
class AccountSigner:
    """Signs with the admin-only account key behind the account prompt; checks like a key."""

    keys: Path

    def sign(self, data: Path) -> Path:
        key = key_folder() / "account_key"
        if os.environ.get("C5T_ACCOUNT_KEY"):  # tests and the cloud only
            key = Path(os.environ["C5T_ACCOUNT_KEY"])
        sig = data.with_name(data.name + ".sig")
        sig.unlink(missing_ok=True)
        keygen = os.environ.get("C5T_SSH_KEYGEN") or next(
            (str(p) for p in system_ssh_keygen() if p.is_file()), ""
        )
        if not keygen:
            raise ApprovalError("ssh-keygen not found where Windows or Pop keep it")
        argv = [keygen, "-Y", "sign", "-n", NAMESPACE, "-f", str(key), str(data)]
        done = subprocess.run(  # noqa: S603 - fixed program, no shell
            elevated(argv), capture_output=True, timeout=TIMEOUT_S, check=False
        )
        if done.returncode != 0 or not sig.is_file():
            raise ApprovalError("signing failed (account prompt refused, or no account key yet)")
        return sig

    def verify(self, data: Path, sig: Path) -> str:
        return SshKeySigner(None, self.keys).verify(data, sig)
