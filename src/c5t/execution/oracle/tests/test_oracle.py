"""Settings refuse unsafe values; tunnel stays on loopback; VM files lock down; probe reads."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from c5t.execution.oracle import cli, probe, tunnel, vmfiles
from c5t.execution.oracle.settings import SettingsError, load

HERE = Path(__file__).resolve().parents[1]
EXAMPLE = HERE / "oracle.example.toml"


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "o.toml"
    p.write_text(text)
    return p


GOOD = (
    '[vm]\nhost = "vm1"\n[[service]]\nname = "r"\nlocal_port = 8080\nremote_port = 8080\n'
    'alias = "m"\napi_key_env = "K"\n'
)


def test_example_loads() -> None:
    s = load(EXAMPLE)
    assert [x.name for x in s.services] == ["router", "helper"] and s.service(
        "router"
    ).alias == "tev1-4b"
    with pytest.raises(SettingsError):
        s.service("nope")


@pytest.mark.parametrize(
    "bad",
    [
        GOOD.replace('"vm1"', '"-oProxyCommand=x"'),
        GOOD.replace('"vm1"', '"a b"'),
        GOOD.replace("local_port = 8080", "local_port = 80"),
        GOOD.replace('"K"', '"secret-value"'),
        GOOD.replace('alias = "m"', 'alias = "m;rm"'),
        '[vm]\nhost = "vm1"\n',
        GOOD + GOOD.split("\n", 2)[2],
        GOOD.replace("[vm]", "[vm]\nssh_port = 0"),
        "not toml [[[",
    ],
)
def test_bad_settings(tmp_path: Path, bad: str) -> None:
    with pytest.raises(SettingsError):
        load(_write(tmp_path, bad))


def test_tunnel_argv_is_loopback_only() -> None:
    cmd = tunnel.argv(load(EXAMPLE), "/usr/bin/ssh")
    forwards = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-L"]
    assert forwards == ["127.0.0.1:8080:127.0.0.1:8080", "127.0.0.1:8082:127.0.0.1:8082"]
    assert (
        cmd[-2:] == ["--", "oracle-c5t"]
        and "BatchMode=yes" in cmd
        and "StrictHostKeyChecking=yes" in cmd
    )


def test_system_ssh(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("C5T_SSH", "/x/ssh")
    assert tunnel.system_ssh() == "/x/ssh"
    monkeypatch.delenv("C5T_SSH")
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    monkeypatch.setattr(
        tunnel, "Path", lambda p: tmp_path / "none" if str(p) == "/usr/bin/ssh" else Path(p)
    )
    with pytest.raises(FileNotFoundError):
        tunnel.system_ssh()


def test_keep_up_retries_with_growing_waits() -> None:
    waits: list[float] = []
    codes = iter([255, 255, 255, 0])

    class Done:
        def __init__(self) -> None:
            self.returncode = next(codes)

    assert tunnel.keep_up(["ssh"], tries=4, sleep=waits.append, run=lambda *_a, **_k: Done()) == 0
    assert waits == [5.0, 10.0, 20.0]


def test_vm_files(tmp_path: Path) -> None:
    files = vmfiles.write(load(EXAMPLE), tmp_path)
    names = sorted(f.name for f in files)
    assert names == [
        "c5t-llama-helper.service",
        "c5t-llama-router.service",
        "check-vm.sh",
        "helper.env",
        "router.env",
        "setup-vm.sh",
    ]
    unit = (tmp_path / "c5t-llama-router.service").read_text("utf-8")
    for must in (
        "--host 127.0.0.1",
        "--port 8080",
        "--alias tev1-4b",
        "--api-key-file",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "IPAddressDeny=any",
        "User=c5t-llama",
    ):
        assert must in unit
    assert "@LLAMA_TAG@" not in (tmp_path / "setup-vm.sh").read_text("utf-8")
    assert vmfiles.LLAMA_TAG in (tmp_path / "setup-vm.sh").read_text("utf-8")


def test_key_line() -> None:
    line = vmfiles.key_line(load(EXAMPLE), "ssh-ed25519 AAAAC3Nz tunnel@pc\n")
    assert line.startswith("restrict,port-forwarding,")
    assert 'permitopen="127.0.0.1:8080",permitopen="127.0.0.1:8082"' in line
    assert 'command="/usr/sbin/nologin" ssh-ed25519 AAAAC3Nz tunnel@pc' in line
    with pytest.raises(ValueError):
        vmfiles.key_line(load(EXAMPLE), "-----BEGIN OPENSSH PRIVATE KEY-----")


def _server(
    *, key: str = "k", alias: str = "tev1-4b", shape: str = '{"ok": true}', open_: bool = False
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.headers.get("Authorization") != f"Bearer {key}" and not open_:
            return httpx.Response(401, json={"error": "no key"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": alias}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": shape}}]})

    return httpx.MockTransport(handler)


def test_probe(monkeypatch) -> None:
    service = load(EXAMPLE).service("router")
    monkeypatch.setenv("C5T_ORACLE_KEY", "k")
    assert probe.probe(service, _server())["status"] == "PASS"
    bad = probe.probe(service, _server(alias="other", shape='{"ok": 1, "x": 2}', open_=True))
    assert bad["status"] == "FAIL"
    for words in ("not served", "without its key", "shape"):
        assert words in bad["reason"]
    monkeypatch.setenv("C5T_ORACLE_KEY", "")
    assert "is empty" in probe.probe(service, _server(key=""))["reason"]
    monkeypatch.setenv("C5T_ORACLE_KEY", "k")
    assert "shape" in probe.probe(service, _server(shape='{"ok": tr'))["reason"]

    def down(_request):
        raise httpx.ConnectError("refused")

    assert "no answer" in probe.probe(service, httpx.MockTransport(down))["reason"]


def test_command_line(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("C5T_SSH", "/usr/bin/ssh")
    assert cli.main(["--config", str(EXAMPLE), "tunnel", "--print"]) == 0
    assert "127.0.0.1:8080:127.0.0.1:8080" in capsys.readouterr().out
    assert cli.main(["--config", str(EXAMPLE), "vm-files", "--out", str(tmp_path / "vm")]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 6
    pub = tmp_path / "k.pub"
    pub.write_text("ssh-ed25519 AAAA x\n")
    assert cli.main(["--config", str(EXAMPLE), "key-line", str(pub)]) == 0
    assert "restrict" in capsys.readouterr().out
    monkeypatch.setattr(probe, "probe", lambda s: {"status": "PASS", "service": s.name})
    assert cli.main(["--config", str(EXAMPLE), "check", "--service", "helper"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"status": "PASS", "service": "helper"}]
    monkeypatch.setattr(tunnel, "keep_up", lambda cmd: 7)
    assert cli.main(["--config", str(EXAMPLE), "tunnel"]) == 7
    assert cli.main(["--config", str(tmp_path / "none.toml"), "check"]) == 2
