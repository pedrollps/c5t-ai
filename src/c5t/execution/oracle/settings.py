"""Reads oracle.toml: the VM's SSH alias and each llama-server service, checked before use."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
ENV = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class SettingsError(ValueError):
    """oracle.toml that can't be used as written."""


@dataclass(frozen=True)
class Service:
    name: str
    local_port: int
    remote_port: int
    alias: str
    api_key_env: str


@dataclass(frozen=True)
class Settings:
    host: str
    ssh_port: int
    services: tuple[Service, ...]

    def service(self, name: str) -> Service:
        for s in self.services:
            if s.name == name:
                return s
        raise SettingsError(
            f"no service {name!r}; known: {', '.join(s.name for s in self.services)}"
        )


def _port(value: object, where: str) -> int:
    if not isinstance(value, int) or not 1024 <= value <= 65535:
        raise SettingsError(f"{where} must be a port number from 1024 to 65535")
    return value


def _service(raw: dict) -> Service:
    name, alias, env = (
        str(raw.get("name", "")),
        str(raw.get("alias", "")),
        str(raw.get("api_key_env", "")),
    )
    if not ALIAS.match(name) or not ALIAS.match(alias):
        raise SettingsError(f"service {name!r}: name and alias must be plain names")
    if not ENV.match(env):
        raise SettingsError(f"service {name!r}: api_key_env must be an environment variable NAME")
    return Service(
        name,
        _port(raw.get("local_port"), f"{name}.local_port"),
        _port(raw.get("remote_port"), f"{name}.remote_port"),
        alias,
        env,
    )


def load(path: Path) -> Settings:
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f"can't read {path}: {exc}") from exc
    vm = data.get("vm", {})
    host = str(vm.get("host", ""))
    if not ALIAS.match(host):
        raise SettingsError("vm.host must be an alias from ~/.ssh/config, not a command or option")
    services = tuple(_service(s) for s in data.get("service", []))
    ports = [s.local_port for s in services]
    if (
        not services
        or len(set(ports)) != len(ports)
        or len({s.name for s in services}) != len(services)
    ):
        raise SettingsError("at least one service, with unique names and local ports")
    return Settings(host, _ssh_port(vm.get("ssh_port", 22)), services)


def _ssh_port(port: object) -> int:
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise SettingsError("vm.ssh_port must be a port number")
    return port
