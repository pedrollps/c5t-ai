"""Windows Hello and account approvals: each OK asks again, any registered method is checked."""

import base64
import json
import shutil
import subprocess
import sys

import pytest

from c5t.core.run_folder import RunFolder
from c5t.execution.harness import (
    approval_account,
    approval_batch,
    approval_hello,
    approval_methods,
    cli,
    plan_gate,
)
from c5t.execution.harness.approval_key import ApprovalError, register

SSL = shutil.which("openssl")
KEYGEN = shutil.which("ssh-keygen")


@pytest.fixture
def keys(tmp_path, monkeypatch):
    path = tmp_path / "approval" / "allowed_signers"
    monkeypatch.setenv("C5T_APPROVAL_KEYS", str(path))
    monkeypatch.delenv("C5T_APPROVAL_METHOD", raising=False)
    return path


@pytest.fixture
def rsa(tmp_path):
    """A stand-in for the Hello key: an RSA key made with openssl (Windows makes the real one)."""
    if SSL is None:
        pytest.skip("tool_missing: openssl")
    key = tmp_path / "hello.pem"
    subprocess.run([SSL, "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                    "-out", str(key)], check=True, capture_output=True)  # fmt: skip
    spki = subprocess.run([SSL, "pkey", "-in", str(key), "-pubout", "-outform", "DER"],
                          check=True, capture_output=True).stdout  # fmt: skip
    return key, spki


def _sign(key, data):
    return subprocess.run([SSL, "dgst", "-sha256", "-sign", str(key), str(data)],
                          check=True, capture_output=True).stdout  # fmt: skip


def _planned(tmp_path, n=1):
    runs = []
    for i in range(n):
        run = RunFolder.create(tmp_path / "runs")
        plan_gate.set_plan(run, f"{i}. edit model.py\n")
        runs.append(run)
    return runs


def test_rsa_check_matches_windows_hello_scheme(tmp_path, rsa):
    key, spki = rsa
    data = tmp_path / "batch.json"
    data.write_bytes(b'{"plans": []}\n')
    sig = _sign(key, data)
    assert approval_hello.rsa_verify(spki, data.read_bytes(), sig)
    assert not approval_hello.rsa_verify(spki, data.read_bytes() + b" ", sig)
    assert not approval_hello.rsa_verify(spki, data.read_bytes(), sig[:-1])
    with pytest.raises(ApprovalError, match=r"malformed|cut short"):
        approval_hello.rsa_public_key(spki[:40])
    ed = subprocess.run([SSL, "genpkey", "-algorithm", "ed25519"], capture_output=True).stdout
    edkey = tmp_path / "ed.pem"
    edkey.write_bytes(ed)
    edspki = subprocess.run([SSL, "pkey", "-in", str(edkey), "-pubout", "-outform", "DER"],
                            capture_output=True).stdout  # fmt: skip
    with pytest.raises(ApprovalError, match="not an RSA key"):
        approval_hello.rsa_public_key(edspki)


def test_hello_key_made_then_each_ok_signed(tmp_path, keys, rsa, monkeypatch):
    key, spki = rsa
    prompts = []

    def fake_ps(script, env=None):
        prompts.append(script)
        if "RequestCreateAsync" in script:
            return {"status": "Success", "public_key": base64.b64encode(spki).decode()}
        sig = _sign(key, env["C5T_HELLO_DATA"])
        return {"status": "Success", "signature": base64.b64encode(sig).decode()}

    monkeypatch.setattr(approval_hello, "run_ps", fake_ps)
    hello_keys = approval_hello.keys_path(keys)
    assert approval_hello.create("hello", hello_keys) == "hello"
    with pytest.raises(ApprovalError, match="already registered"):
        approval_hello.create("hello", hello_keys)
    with pytest.raises(ApprovalError, match="lowercase"):
        approval_hello.create("Hello Key", hello_keys)
    runs = _planned(tmp_path, 2)
    signer = approval_methods.signer("windows-hello")
    out = approval_batch.approve(runs, "Owner", signer, keys.parent / "batches")
    assert out["signed_by"] == "hello" and len(prompts) == 2  # one to make, one per batch
    assert [plan_gate.check(run, "code") for run in runs] == [(True, "")] * 2
    (runs[0].path / "plan.md").write_text("1. something else\n")
    assert plan_gate.check(runs[0], "code")[0] is False


def test_hello_refusals(tmp_path, keys, monkeypatch):
    data = tmp_path / "d"
    data.write_text("x")
    for status, words in [("UserCanceled", "cancelled"), ("NotSupported", "not set up"),
                          ("NotFound", "add-hello"), ("Weird", "said Weird")]:  # fmt: skip
        monkeypatch.setattr(approval_hello, "run_ps", lambda s, e=None, st=status: {"status": st})
        with pytest.raises(ApprovalError, match=words):
            approval_hello.HelloSigner("hello", approval_hello.keys_path(keys)).sign(data)
    bad = tmp_path / "d.sig"
    bad.write_text('{"method": "windows-hello", "key": "nobody", "signature": "AAAA"}')
    with pytest.raises(ApprovalError, match="not from a registered Windows Hello key"):
        approval_methods.AnyRegistered(keys).verify(data, bad)
    bad.write_text("{nope")
    assert not approval_hello.is_hello_signature(bad)
    with pytest.raises(ApprovalError, match="unreadable"):
        approval_hello.verify_record(data, bad, approval_hello.keys_path(keys))


def test_powershell_runner(tmp_path, monkeypatch):
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    with pytest.raises(ApprovalError, match="needs Windows"):
        approval_hello.run_ps("x")
    exe = approval_hello.powershell()
    exe.parent.mkdir(parents=True)
    from c5t.core.tests.fixture_tools import python_tool

    python_tool(exe, "import sys; sys.stdin.read(); print(" + repr('{"status":"Success"}') + ")")
    assert approval_hello.run_ps("x") == {"status": "Success"}
    python_tool(exe, "import sys; sys.stdin.read(); sys.exit(3)")
    with pytest.raises(ApprovalError, match="no answer"):
        approval_hello.run_ps("x")


@pytest.mark.skipif(KEYGEN is None, reason="tool_missing: ssh-keygen")
def test_account_key_signs_behind_the_prompt(tmp_path, keys, monkeypatch):
    key = tmp_path / "account_key"
    subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    monkeypatch.setenv("C5T_ACCOUNT_KEY", str(key))
    monkeypatch.setenv("C5T_SSH_KEYGEN", KEYGEN)
    elevated = approval_account.elevated(["ssh-keygen", "-Y"])
    if sys.platform == "win32":
        assert "-Verb RunAs" in elevated[-1]
    else:
        assert elevated[0] == "/usr/bin/pkexec"
    monkeypatch.setenv("C5T_APPROVAL_METHOD", "account")
    monkeypatch.setenv("C5T_ACCOUNT_RUNNER", "plain-for-tests")
    assert cli.main(["key", "add", str(key) + ".pub", "--name", "account", "--account"]) == 0
    runs = _planned(tmp_path)
    assert cli.main(["plan", "sign", str(runs[0].path), "--by", "Owner"]) == 0
    assert plan_gate.check(runs[0], "code") == (True, "")
    monkeypatch.setenv("C5T_ACCOUNT_KEY", str(tmp_path / "missing"))
    with pytest.raises(ApprovalError, match="account prompt refused"):
        approval_account.AccountSigner(keys).sign(runs[0].path / "plan.md")


def test_windows_commands_are_uac_and_admin_only(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("C5T_ACCOUNT_RUNNER", raising=False)
    argv = approval_account.elevated(["C:/ssh-keygen.exe", "-Y", "sign", "it's"])
    assert "-Verb RunAs" in argv[-1] and "'it''s'" in argv[-1]
    setup = " ".join(approval_account.setup_commands())
    assert "S-1-5-32-544" in setup and "--account" in setup
    assert approval_methods.default_method() == "windows-hello"


def test_method_choice_and_fido2_off_by_default(tmp_path, keys, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    assert approval_methods.chosen() == "account"  # Linux / Pop
    assert isinstance(approval_methods.signer(), approval_account.AccountSigner)
    monkeypatch.setenv("C5T_APPROVAL_METHOD", "fido2")
    assert approval_methods.chosen() == "fido2"
    monkeypatch.setenv("C5T_APPROVAL_METHOD", "usb-stick")
    with pytest.raises(ApprovalError, match="unknown approval method"):
        approval_methods.chosen()
    monkeypatch.delenv("C5T_APPROVAL_METHOD")
    with pytest.raises(ApprovalError, match="does not sign"):
        approval_methods.AnyRegistered(keys).sign(tmp_path)
    for method, field in [("windows-hello", "run"), ("account", "run_as_admin")]:
        assert cli.main(["key", "how", "--method", method]) == 0
        assert field in json.loads(capsys.readouterr().out)
    (keys.parent).mkdir(parents=True, exist_ok=True)
    approval_hello.keys_path(keys).write_text("hello QUFB\n")
    assert cli.main(["key", "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["keys"] == [{"name": "hello", "type": "windows-hello"}]
    assert approval_methods.any_registered()
    monkeypatch.setattr(approval_hello, "run_ps", lambda s, e=None: {"status": "NotSupported"})
    assert cli.main(["key", "add-hello", "--name", "laptop"]) == 1
    assert "not set up" in capsys.readouterr().out
    assert register  # the hardware key code stays importable


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows PowerShell 5.1")
def test_windows_hello_preamble_runs_as_one_script():
    # Probe WinRT availability only. Never create a credential or request a signature.
    result = approval_hello.run_ps(approval_hello._PS_HEAD + """'{"status":"Available"}'""")
    assert result["status"] in {"Available", "NotSupported"}


@pytest.mark.parametrize("code", [0, 1])
def test_powershell_failure_cannot_register_a_key(tmp_path, monkeypatch, code):
    path = tmp_path / "hello_keys"
    output = b'{"status":"Success","public_key":"invalid"}' if code else b"{}"
    monkeypatch.setattr(approval_hello, "powershell", lambda: path.parent / "stub.exe")
    (path.parent / "stub.exe").touch()
    monkeypatch.setattr(
        approval_hello,
        "run_tool",
        lambda *a, **kw: subprocess.CompletedProcess([], code, output, b""),
    )
    with pytest.raises(ApprovalError):
        approval_hello.create("primary", path)
    assert not path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows PowerShell 5.1")
def test_windows_hello_buffer_round_trip_without_credentials():
    script = (
        approval_hello._PS_HEAD
        + r"""
$buf = $Bytes::CreateFromByteArray([byte[]](1,2,3))
$sign = [Windows.Security.Credentials.KeyCredential].GetMethod('RequestSignAsync')
if ($null -eq $sign) { throw 'missing signing method' }
@{status='Success'; value=(EncodeBuffer $buf)} | ConvertTo-Json -Compress
"""
    )
    result = approval_hello.run_ps(script)
    if result["status"] == "NotSupported":
        pytest.skip("Windows Hello unavailable")
    assert result == {"status": "Success", "value": "AQID"}
