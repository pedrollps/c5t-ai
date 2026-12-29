"""Writes the files the owner puts on the VM: locked-down services, setup script, tunnel key."""

from __future__ import annotations

from pathlib import Path

from c5t.execution.oracle.settings import Service, Settings

LLAMA_TAG = "b13689"  # llama.cpp release built and tested in the cloud on 2026-12-24

UNIT = """[Unit]
Description=c5t llama-server ({name})
After=network-online.target

[Service]
User=c5t-llama
Group=c5t-llama
EnvironmentFile=/etc/c5t-llama/{name}.env
ExecStart=/opt/c5t-llama/bin/llama-server --host 127.0.0.1 --port {port} \\
  --model /opt/c5t-llama/models/{name}.gguf --alias {alias} \\
  --api-key-file /etc/c5t-llama/api-key --ctx-size ${{C5T_CTX}} --threads ${{C5T_THREADS}} \\
  --no-webui --metrics
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
CapabilityBoundingSet=
IPAddressAllow=localhost
IPAddressDeny=any
MemoryMax={memory}

[Install]
WantedBy=multi-user.target
"""

ENV = "C5T_CTX={ctx}\nC5T_THREADS={threads}\n"


def unit(service: Service, memory: str = "12G") -> str:
    return UNIT.format(
        name=service.name, port=service.remote_port, alias=service.alias, memory=memory
    )


def key_line(settings: Settings, public_key: str) -> str:
    """authorized_keys line for the tunnel-only key: no shell, no agent, only these ports."""
    key = public_key.strip()
    if not key.startswith(
        ("ssh-ed25519 ", "sk-ssh-ed25519@openssh.com ", "ecdsa-sha2-", "sk-ecdsa")
    ):
        raise ValueError("not an OpenSSH public key line")
    opens = ",".join(f'permitopen="127.0.0.1:{s.remote_port}"' for s in settings.services)
    return f'restrict,port-forwarding,{opens},command="/usr/sbin/nologin" {key}\n'


def write(settings: Settings, out: Path, ctx: int = 4096, threads: int = 3) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for s in settings.services:
        for name, text in (
            (f"c5t-llama-{s.name}.service", unit(s)),
            (f"{s.name}.env", ENV.format(ctx=ctx, threads=threads)),
        ):
            (out / name).write_text(text, "utf-8", newline="\n")
            written.append(out / name)
    src = Path(__file__).resolve().parent / "vm"
    for name in ("setup-vm.sh", "check-vm.sh"):
        text = (src / name).read_text("utf-8").replace("@LLAMA_TAG@", LLAMA_TAG)
        (out / name).write_text(text, "utf-8", newline="\n")
        written.append(out / name)
    return written
