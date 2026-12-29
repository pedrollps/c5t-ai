"""Hardware-key approvals: register keys, sign with a touch, check signatures (OpenSSH ssh-keygen).

Switched off by default since 2026-12-26 (owner: "Disable the hardware key for now"): Windows Hello
or the account prompt sign instead (approval_methods.py). The code stays, used only when chosen.

The owner's approval key is a FIDO2 security key (any brand that does FIDO2). OpenSSH already speaks
FIDO2 on Windows 10/11 and on Pop, so nothing new is installed: ssh-keygen makes an
`ed25519-sk` key whose secret never leaves the device, signs with a touch, and checks
signatures against a list of allowed keys (OpenSSH's "allowed signers" file).

- The allowed list is `~/.c5t/approval/allowed_signers` unless C5T_APPROVAL_KEYS names
  another file. It holds one line per key, named "primary" or "backup" (or another plain
  name), so a lost key is replaced by the backup without anything else changing.
- Only hardware key types are accepted. `allow_software=True` exists for tests and the
  cloud, where there is no device.
- The signing method sits behind `Signer`, so another method can replace this one later
  without touching the plan-OK step.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

NAMESPACE = "c5t-approval"
HARDWARE_TYPES = ("sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com")
SOFTWARE_TYPES = ("ssh-ed25519",)
NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
TIMEOUT_S = 120  # long enough to find the key and touch it


class ApprovalError(ValueError):
    """A key or signature can't be used; the message says why in plain words."""


def keys_file() -> Path:
    """Where the allowed keys live."""
    env = os.environ.get("C5T_APPROVAL_KEYS")
    return Path(env) if env else Path.home() / ".c5t" / "approval" / "allowed_signers"


def make_key_command(name: str = "primary") -> list[str]:
    """The command the owner runs once per key (asks for a touch; no PIN needed)."""
    out = keys_file().parent / name
    return ["ssh-keygen", "-t", "ed25519-sk", "-O", "application=ssh:c5t", "-f", str(out)]


def system_ssh_keygen() -> list[Path]:
    """Where Windows and Pop keep OpenSSH's ssh-keygen. PATH is not searched: a program
    earlier on PATH could pretend to check signatures."""
    root = Path(os.environ.get("SystemRoot", r"C:\Windows"))  # noqa: SIM112 (Windows spells it so)
    return [root / "System32" / "OpenSSH" / "ssh-keygen.exe", Path("/usr/bin/ssh-keygen")]


def _ssh_keygen() -> str:
    env = os.environ.get("C5T_SSH_KEYGEN")
    for candidate in [Path(env)] if env else system_ssh_keygen():
        if candidate.is_file():
            return str(candidate)
    raise ApprovalError("ssh-keygen not found where Windows or Pop keep it (or C5T_SSH_KEYGEN)")


def _run(args: list[str], stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 - fixed program, no shell
        [_ssh_keygen(), *args], input=stdin, capture_output=True, timeout=TIMEOUT_S, check=False
    )


@dataclass(frozen=True)
class Key:
    name: str
    kind: str
    blob: str


def read_keys(path: Path) -> list[Key]:
    """The allowed keys, in file order. A missing file means no key is registered."""
    if not path.is_file():
        return []
    keys = []
    for line in path.read_text("utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 4 and not line.startswith("#"):
            keys.append(Key(parts[0], parts[2], parts[3]))
    return keys


def register(pub: Path, name: str, path: Path, allow_software: bool = False) -> Key:
    """Add one public key under a name. Refuses repeats and non-hardware keys."""
    if not NAME.match(name):
        raise ApprovalError("key name must be short lowercase letters, digits or '-'")
    fields = pub.read_text("utf-8").split()
    if len(fields) < 2:
        raise ApprovalError(f"{pub} is not an OpenSSH public key")
    kind, blob = fields[0], fields[1]
    allowed = HARDWARE_TYPES + (SOFTWARE_TYPES if allow_software else ())
    if kind not in allowed:
        raise ApprovalError(f"{kind} is not a hardware security key")
    for key in read_keys(path):
        if key.name == name:
            raise ApprovalError(f"a key named {name!r} is already registered")
        if key.blob == blob:
            raise ApprovalError(f"this key is already registered as {key.name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as out:
        out.write(f'{name} namespaces="{NAMESPACE}" {kind} {blob}\n')
    return Key(name, kind, blob)


class Signer(Protocol):
    """Any approval method: sign a file, and say which registered key signed it."""

    def sign(self, data: Path) -> Path: ...

    def verify(self, data: Path, sig: Path) -> str: ...


@dataclass(frozen=True)
class SshKeySigner:
    """Signs with the key handle at `key` (touch on the device); checks against `keys`."""

    key: Path | None
    keys: Path

    def sign(self, data: Path) -> Path:
        if self.key is None:
            raise ApprovalError("give the key file to sign with")
        sig = data.with_name(data.name + ".sig")
        sig.unlink(missing_ok=True)
        done = _run(["-Y", "sign", "-n", NAMESPACE, "-f", str(self.key), str(data)])
        if done.returncode != 0 or not sig.is_file():
            raise ApprovalError("signing failed (key missing, not touched, or wrong file)")
        return sig

    def verify(self, data: Path, sig: Path) -> str:
        if not read_keys(self.keys):
            raise ApprovalError("no approval key is registered")
        found = _run(["-Y", "find-principals", "-f", str(self.keys), "-s", str(sig)])
        names = found.stdout.decode("utf-8", "replace").split()
        if found.returncode != 0 or not names:
            raise ApprovalError("signature is not from a registered key")
        name = names[0]
        args = ["-Y", "verify", "-f", str(self.keys), "-I", name, "-n", NAMESPACE, "-s", str(sig)]
        if _run(args, stdin=data.read_bytes()).returncode != 0:
            raise ApprovalError("signature does not match the file")
        return name
