"""Windows Hello approvals: a Hello-protected key signs each OK, with a Hello prompt every time.

The owner's pick (2026-12-26, "we will use the Windows Hello one, or the User stuff"). Windows keeps
an RSA key for c5t behind Windows Hello (KeyCredentialManager, name "c5t-approval"): it is made
once, its secret part never leaves Windows (the TPM where there is one), and every signature asks
for their face, fingerprint or PIN again. Nothing is cached and nothing is installed: the calls go
through Windows PowerShell 5.1 (System32, not PATH) and Windows' own WinRT API.

- The public key is kept in `hello_keys` next to the other allowed keys, one line per name.
- A signature file is a small JSON record (method, key name, base64 signature); checking it needs
  no Windows at all: RSA PKCS#1 v1.5 with SHA-256, done here in plain Python.
- Written in the cloud on 2026-12-26 and not run on Windows yet: the PowerShell part is untested.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from c5t.core.process import run_tool

from .approval_key import NAME, ApprovalError

TIMEOUT_S = 180  # long enough to look at the camera or type the PIN
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")  # DigestInfo, SHA-256
RSA_OID = bytes.fromhex("2a864886f70d010101")

_PS_HEAD = (
    r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    [void]$task.Wait(-1)
    $task.Result
}
$null = [Windows.Security.Credentials.KeyCredentialManager,"""
    r"""Windows.Security.Credentials,ContentType=WindowsRuntime]
$KCM = [Windows.Security.Credentials.KeyCredentialManager]
$RR = [Windows.Security.Credentials.KeyCredentialRetrievalResult]
$OR = [Windows.Security.Credentials.KeyCredentialOperationResult]
$Bytes = [Windows.Security.Cryptography.CryptographicBuffer,Windows.Security.Cryptography,"""
    r"""ContentType=WindowsRuntime]
# Invoke the typed WinRT method directly for PowerShell 5.1 COM buffer wrappers.
function EncodeBuffer($buf) {
    $Bytes.GetMethod('EncodeToBase64String').Invoke($null, @($buf))
}
if (-not (Await ($KCM::IsSupportedAsync()) ([bool]))) { '{"status":"NotSupported"}'; exit 0 }
"""
)

PS_CREATE = (
    _PS_HEAD
    + r"""
$opt = [Windows.Security.Credentials.KeyCredentialCreationOption]::FailIfExists
$r = Await ($KCM::RequestCreateAsync('c5t-approval', $opt)) $RR
if ("$($r.Status)" -ne 'Success') { "{`"status`":`"$($r.Status)`"}"; exit 0 }
$pub = EncodeBuffer ($r.Credential.RetrievePublicKey())
"{`"status`":`"Success`",`"public_key`":`"$pub`"}"
"""
)

PS_SIGN = (
    _PS_HEAD
    + r"""
$data = [IO.File]::ReadAllBytes($env:C5T_HELLO_DATA)
$o = Await ($KCM::OpenAsync('c5t-approval')) $RR
if ("$($o.Status)" -ne 'Success') { "{`"status`":`"$($o.Status)`"}"; exit 0 }
$buf = $Bytes::CreateFromByteArray($data)
$sign = [Windows.Security.Credentials.KeyCredential].GetMethod('RequestSignAsync')
$s = Await ($sign.Invoke($o.Credential, @($buf))) $OR
if ("$($s.Status)" -ne 'Success') { "{`"status`":`"$($s.Status)`"}"; exit 0 }
"{`"status`":`"Success`",`"signature`":`"$(EncodeBuffer $s.Result)`"}"
"""
)

STATUS_WORDS = {
    "NotSupported": "Windows Hello is not set up here (Settings > Accounts > Sign-in options)",
    "UserCanceled": "the Windows Hello prompt was cancelled",
    "NotFound": "no c5t key in Windows Hello yet (c5t-harness key add-hello)",
    "CredentialAlreadyExists": "a c5t key is already in Windows Hello",
}


def powershell() -> Path:
    """Windows PowerShell 5.1 where Windows keeps it (PATH is not searched)."""
    root = Path(os.environ.get("SystemRoot", r"C:\Windows"))  # noqa: SIM112 (Windows spells it so)
    return root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def run_ps(script: str, env: dict[str, str] | None = None) -> dict[str, str]:
    exe = powershell()
    if not exe.is_file():
        raise ApprovalError("Windows Hello needs Windows (Windows PowerShell was not found)")
    done = run_tool(
        [str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_S, check=False,
        env={**os.environ, **(env or {})},
    )  # fmt: skip
    if done.returncode:
        raise ApprovalError(f"Windows Hello gave no answer (exit {done.returncode})")
    lines = done.stdout.decode("utf-8", "replace").strip().splitlines()
    try:
        answer = json.loads(lines[-1])
    except (IndexError, ValueError) as exc:
        raise ApprovalError(f"Windows Hello gave no answer (exit {done.returncode})") from exc

    if not isinstance(answer, dict) or not answer.get("status"):
        raise ApprovalError("Windows Hello returned an invalid status")
    return answer


def _status(answer: dict[str, str]) -> None:
    status = answer.get("status", "")
    if status != "Success":
        raise ApprovalError(STATUS_WORDS.get(status, f"Windows Hello said {status or 'nothing'}"))


def keys_path(allowed_signers: Path) -> Path:
    return allowed_signers.with_name("hello_keys")


def read_hello_keys(path: Path) -> dict[str, bytes]:
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text("utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2 and not line.startswith("#"):
            out[parts[0]] = base64.b64decode(parts[1])
    return out


def create(name: str, path: Path) -> str:
    """Make the Hello key (one Hello prompt) and register its public half under `name`."""
    if not NAME.match(name):
        raise ApprovalError("key name must be short lowercase letters, digits or '-'")
    if name in read_hello_keys(path):
        raise ApprovalError(f"a Windows Hello key named {name!r} is already registered")
    answer = run_ps(PS_CREATE)
    _status(answer)
    spki = base64.b64decode(answer["public_key"], validate=True)
    rsa_public_key(spki)  # refuse anything that isn't an RSA key before saving it
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as out:
        out.write(f"{name} {answer['public_key']}\n")
    return name


# ---------------------------------------------------------------- checking, no Windows needed
def _der(buf: bytes, at: int) -> tuple[int, int, int]:
    """(tag, start of contents, end of contents) of the DER item at `at`."""
    tag, size = buf[at], buf[at + 1]
    at += 2
    if size & 0x80:
        count = size & 0x7F
        size = int.from_bytes(buf[at : at + count], "big")
        at += count
    if at + size > len(buf):
        raise ApprovalError("the Windows Hello public key is cut short")
    return tag, at, at + size


def rsa_public_key(spki: bytes) -> tuple[int, int]:
    """(n, e) from an X.509 SubjectPublicKeyInfo holding an RSA key."""
    try:
        _, body, _ = _der(spki, 0)
        _, alg, alg_end = _der(spki, body)
        _, oid, oid_end = _der(spki, alg)
        if spki[oid:oid_end] != RSA_OID:
            raise ApprovalError("the Windows Hello key is not an RSA key")
        tag, bits, _ = _der(spki, alg_end)
        if tag != 0x03:
            raise ApprovalError("the Windows Hello public key is malformed")
        _, seq, _ = _der(spki, bits + 1)
        _, n0, n1 = _der(spki, seq)
        _, e0, e1 = _der(spki, n1)
    except IndexError as exc:
        raise ApprovalError("the Windows Hello public key is malformed") from exc
    return int.from_bytes(spki[n0:n1], "big"), int.from_bytes(spki[e0:e1], "big")


def rsa_verify(spki: bytes, data: bytes, signature: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256, the scheme Windows Hello keys sign with."""
    n, e = rsa_public_key(spki)
    size = (n.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    digest = SHA256_PREFIX + hashlib.sha256(data).digest()
    want = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return pow(int.from_bytes(signature, "big"), e, n).to_bytes(size, "big") == want


@dataclass(frozen=True)
class HelloSigner:
    """Signs with the Hello key (a Hello prompt each time); checks against `hello_keys`."""

    name: str
    keys: Path

    def sign(self, data: Path) -> Path:
        answer = run_ps(PS_SIGN, {"C5T_HELLO_DATA": str(data)})
        _status(answer)
        sig = data.with_name(data.name + ".sig")
        record = {"method": "windows-hello", "key": self.name, "signature": answer["signature"]}
        sig.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
        return sig

    def verify(self, data: Path, sig: Path) -> str:
        return verify_record(data, sig, self.keys)


def is_hello_signature(sig: Path) -> bool:
    try:
        return json.loads(sig.read_text("utf-8")).get("method") == "windows-hello"
    except (OSError, ValueError, AttributeError):
        return False


def verify_record(data: Path, sig: Path, keys: Path) -> str:
    try:
        record = json.loads(sig.read_text("utf-8"))
        name, signature = record["key"], base64.b64decode(record["signature"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ApprovalError("the Windows Hello signature file is unreadable") from exc
    spki = read_hello_keys(keys).get(name)
    if spki is None:
        raise ApprovalError("signature is not from a registered Windows Hello key")
    if not rsa_verify(spki, data.read_bytes(), signature):
        raise ApprovalError("signature does not match the file")
    return str(name)
