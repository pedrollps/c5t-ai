"""Which approval method signs a plan OK, and one checker that accepts any registered method.

The owner (2026-12-26): "Disable the hardware key for now, we will use the Windows Hello one, or the
User stuff." So:

- `windows-hello`: the default on Windows (approval_hello.py).
- `account`: the account prompt (UAC on Windows, pkexec on Pop); the default on Pop and the
  Windows fallback where Hello isn't set up (approval_account.py).
- `fido2`: the hardware key (approval_key.py). Kept, but off: it is used only when
  C5T_APPROVAL_METHOD says fido2.

Every method asks them again for each OK; none caches an approval. The checker works on any
system: Hello signatures are checked in plain Python, the others with OpenSSH.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .approval_account import AccountSigner
from .approval_hello import HelloSigner, is_hello_signature, keys_path, read_hello_keys
from .approval_hello import verify_record as hello_verify
from .approval_key import ApprovalError, Signer, SshKeySigner, keys_file, read_keys

METHODS = ("windows-hello", "account", "fido2")


def default_method() -> str:
    return "windows-hello" if sys.platform == "win32" else "account"


def chosen(method: str = "") -> str:
    name = method or os.environ.get("C5T_APPROVAL_METHOD", "") or default_method()
    if name not in METHODS:
        raise ApprovalError(f"unknown approval method {name!r} (known: {', '.join(METHODS)})")
    return name


def signer(method: str = "", key: Path | None = None, hello_name: str = "hello") -> Signer:
    """The signer for `method`; fido2 needs the key handle file in `key`."""
    name = chosen(method)
    allowed = keys_file()
    if name == "windows-hello":
        return HelloSigner(hello_name, keys_path(allowed))
    if name == "account":
        return AccountSigner(allowed)
    return SshKeySigner(key, allowed)  # fido2: only when chosen by name (--method or env)


@dataclass(frozen=True)
class AnyRegistered:
    """Checks a signature from whichever method made it, against that method's own list."""

    keys: Path

    def sign(self, data: Path) -> Path:
        raise ApprovalError("the checker does not sign")

    def verify(self, data: Path, sig: Path) -> str:
        if is_hello_signature(sig):
            return hello_verify(data, sig, keys_path(self.keys))
        return SshKeySigner(None, self.keys).verify(data, sig)


def any_registered(keys: Path | None = None) -> bool:
    path = keys or keys_file()
    return bool(read_keys(path) or read_hello_keys(keys_path(path)))
