"""Key approvals: one touch OKs a batch, a backup key works, a change takes the OK away."""

import json
import shutil
import subprocess

import pytest

from c5t.core.run_folder import RunError, RunFolder
from c5t.execution.harness import approval_batch, cli, plan_gate
from c5t.execution.harness.approval_key import (
    ApprovalError,
    SshKeySigner,
    make_key_command,
    register,
)

pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="tool_missing: ssh-keygen")


def _key(folder, name):
    """A software stand-in for a hardware key (the cloud has no device)."""
    path = folder / name
    subprocess.run(
        [
            str(shutil.which("ssh-keygen")),
            "-q",
            "-t",
            "ed25519",
            "-N",
            "",
            "-C",
            name,
            "-f",
            str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture
def keys(tmp_path, monkeypatch):
    path = tmp_path / "approval" / "allowed_signers"
    monkeypatch.setenv("C5T_APPROVAL_KEYS", str(path))
    return path


@pytest.fixture
def primary(tmp_path, keys):
    key = _key(tmp_path, "primary")
    register(key.with_suffix(".pub"), "primary", keys, allow_software=True)
    return key


class Counting(SshKeySigner):
    touches = 0

    def sign(self, data):
        Counting.touches += 1
        return super().sign(data)


def _planned(tmp_path, n):
    runs = []
    for i in range(n):
        run = RunFolder.create(tmp_path / "runs")
        plan_gate.set_plan(run, f"{i}. edit model.py\n")
        runs.append(run)
    return runs


def test_register_takes_only_hardware_keys_and_no_repeats(tmp_path, keys):
    soft = _key(tmp_path, "soft").with_suffix(".pub")
    with pytest.raises(ApprovalError, match="not a hardware security key"):
        register(soft, "primary", keys)
    with pytest.raises(ApprovalError, match="lowercase"):
        register(soft, "Primary Key", keys, allow_software=True)
    register(soft, "primary", keys, allow_software=True)
    with pytest.raises(ApprovalError, match="already registered as 'primary'"):
        register(soft, "backup", keys, allow_software=True)
    other = _key(tmp_path, "other").with_suffix(".pub")
    with pytest.raises(ApprovalError, match="named 'primary'"):
        register(other, "primary", keys, allow_software=True)
    hw = tmp_path / "hw.pub"
    hw.write_text("sk-ssh-ed25519@openssh.com AAAAfake owner\n")
    assert register(hw, "backup", keys).kind == "sk-ssh-ed25519@openssh.com"
    assert "ed25519-sk" in make_key_command()


def test_one_touch_oks_a_whole_batch(tmp_path, keys, primary):
    runs = _planned(tmp_path, 3)
    Counting.touches = 0
    out = approval_batch.approve(runs, "Owner", Counting(primary, keys), keys.parent / "batches")
    assert out["signed_by"] == "primary" and out["plans"] == 3 and Counting.touches == 1
    assert all(plan_gate.check(run, "code") == (True, "") for run in runs)
    record = json.loads((runs[0].path / plan_gate.OK_FILE).read_text("utf-8"))
    assert record["signed_by"] == "primary" and record["batch"] == out["batch"]


def test_any_change_takes_the_ok_away(tmp_path, keys, primary):
    first, second = _planned(tmp_path, 2)
    out = approval_batch.approve(
        [first, second], "Owner", SshKeySigner(primary, keys), tmp_path / "b"
    )
    (first.path / "plan.md").write_text("1. edit model.py\n2. also delete tests\n")
    ok, why = plan_gate.check(first, "code")
    assert not ok and "changed after the OK" in why
    batch = tmp_path / "b" / out["batch"].rsplit("/", 1)[-1]
    batch.write_bytes(batch.read_bytes().replace(b"Owner", b"Agent"))
    ok, why = plan_gate.check(second, "code")
    assert not ok and "batch file changed" in why


def test_an_unregistered_key_does_not_count(tmp_path, keys, primary):
    run = _planned(tmp_path, 1)
    stranger = _key(tmp_path, "stranger")
    with pytest.raises(ApprovalError, match="not from a registered key"):
        approval_batch.approve(run, "Owner", SshKeySigner(stranger, keys), tmp_path / "b")
    assert plan_gate.check(run[0], "code")[0] is False


def test_the_backup_key_works_the_same(tmp_path, keys, primary):
    backup = _key(tmp_path, "backup")
    register(backup.with_suffix(".pub"), "backup", keys, allow_software=True)
    run = _planned(tmp_path, 1)
    out = approval_batch.approve(run, "Owner", SshKeySigner(backup, keys), tmp_path / "b")
    assert out["signed_by"] == "backup" and plan_gate.check(run[0], "code") == (True, "")


def test_a_name_alone_stops_counting_once_a_key_exists(tmp_path, keys):
    run = _planned(tmp_path, 1)[0]
    plan_gate.approve(run, "Owner")
    assert plan_gate.check(run, "code") == (True, "")
    key = _key(tmp_path, "primary")
    register(key.with_suffix(".pub"), "primary", keys, allow_software=True)
    ok, why = plan_gate.check(run, "code")
    assert not ok and "no good key signature" in why
    plan_gate.set_plan(run, "again\n")
    with pytest.raises(RunError, match="plan sign"):
        plan_gate.approve(run, "Owner")
    with pytest.raises(RunError, match="no plans"):
        approval_batch.approve([], "Owner", SshKeySigner(key, keys), tmp_path / "b")
    with pytest.raises(RunError, match="who"):
        approval_batch.approve([run], " ", SshKeySigner(key, keys), tmp_path / "b")


def test_commands(tmp_path, keys, capsys):
    key = _key(tmp_path, "primary")
    assert cli.main(["key", "how", "--method", "fido2"]) == 0
    assert "ed25519-sk" in json.loads(capsys.readouterr().out)["run"]
    assert cli.main(["key", "add", str(key.with_suffix(".pub")), "--name", "primary"]) == 1
    assert "hardware" in capsys.readouterr().out
    register(key.with_suffix(".pub"), "primary", keys, allow_software=True)
    assert cli.main(["key", "list"]) == 0
    assert json.loads(capsys.readouterr().out)["keys"][0]["name"] == "primary"
    runs = _planned(tmp_path, 2)
    argv = ["plan", "sign", *(str(r.path) for r in runs), "--by", "Owner", "--method", "fido2"]
    argv += ["--key", str(key)]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["plans"] == 2
    assert cli.main(argv) == 1
    assert "planned" in capsys.readouterr().out


def test_ssh_keygen_is_taken_from_the_system_folder_not_path(tmp_path, monkeypatch):
    from c5t.execution.harness import approval_key

    fake = tmp_path / "ssh-keygen"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("C5T_SSH_KEYGEN", raising=False)
    assert approval_key._ssh_keygen() != str(fake)
    monkeypatch.setenv("C5T_SSH_KEYGEN", str(tmp_path / "missing"))
    with pytest.raises(ApprovalError, match="not found"):
        approval_key._ssh_keygen()
