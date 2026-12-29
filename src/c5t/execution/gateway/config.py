"""Gateway config: one TOML file, read once at start.

Keys never appear here, only the NAME of the environment variable that holds them. The code
names no vendor: every worker adapter and helper is a command template in this file.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .budget import BudgetConfig
from .rotation import RotationConfig

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD")
OUTPUTS = ("text", "pi-json")
# Flags that switch off a worker's scope hook or sandbox: Pi's extensions (the c5t scope
# extension is one), Codex's sandbox and approvals. A template with one is refused.
HOOK_OFF_FLAGS = frozenset(
    {"--no-extensions", "-ne", "--dangerously-bypass-approvals-and-sandbox", "--yolo"}
)
HELPER_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
PROMPT = "{prompt}"


class ConfigError(ValueError):
    """The config file is missing a field or breaks a rule."""


@dataclass(frozen=True)
class ModelEntry:
    name: str
    context: int
    about: str = ""
    review: bool = False


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    model: str


@dataclass(frozen=True)
class CommandEntry:
    """A worker adapter or a helper: a command template run without a shell."""

    name: str
    command: tuple[str, ...]
    kind: str = "cli"
    label: str = ""
    model: str = ""
    output: str = "text"  # "text" (stdout is the answer) or "pi-json" (pi --mode json events)


@dataclass(frozen=True)
class RouterConfig:
    base_url: str
    model: str
    api_key_env: str = ""
    timeout_s: float = 20.0
    max_input_chars: int = 6000
    min_confidence: float = 0.6
    status_command: tuple[str, ...] = ()
    systemone: bool = False


@dataclass(frozen=True)
class SchedulerConfig:
    """Optional: where local worker turns run (c5t-sched). Empty sched means no scheduler."""

    sched: Path | None = None
    cpu_model: str = ""  # a [[models]] name: the worker model's CPU copy, '' = none


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    alias: str
    receipts: Path
    workdir: Path
    max_prompt_chars: int
    router: RouterConfig
    adapter: CommandEntry
    worker_timeout_s: float
    default_model: str
    models: tuple[ModelEntry, ...]
    rules: tuple[Rule, ...] = ()
    helpers: dict[str, CommandEntry] = field(default_factory=dict)
    worker_env: dict[str, str] = field(default_factory=dict)
    worker_preflight: tuple[str, ...] = ()
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    rotation: RotationConfig = field(default_factory=RotationConfig)
    status_line: bool = False
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)

    def model_names(self) -> tuple[str, ...]:
        return tuple(m.name for m in self.models)

    def min_context(self) -> int:
        """Smallest window among the models: the harness's maxPromptTokens."""
        return min(m.context for m in self.models)


def load(path: str | Path) -> Config:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    return parse(data, base=path.parent)


def parse(data: dict[str, Any], base: Path) -> Config:
    gw = _table(data, "gateway")
    worker = _table(data, "worker")
    models = tuple(_model(m) for m in _list(data, "models"))
    if not models:
        raise ConfigError("[[models]] needs at least one entry")
    config = Config(
        host=_loopback_host(str(gw.get("host", "127.0.0.1")), "gateway.host"),
        port=int(gw.get("port", 8765)),
        alias=str(gw.get("alias", "c5t/auto")),
        receipts=base / str(gw.get("receipts", "receipts/gateway-calls.jsonl")),
        workdir=base / str(gw.get("workdir", ".")),
        max_prompt_chars=int(gw.get("max_prompt_chars", 24000)),
        router=_router(_table(data, "router")),
        adapter=_adapter(worker),
        worker_timeout_s=float(worker.get("timeout_s", 1800)),
        default_model=str(worker.get("default_model", "")),
        models=models,
        rules=tuple(_rule(r) for r in _list(data, "rules")),
        helpers=_helpers(data.get("helpers", {})),
        worker_env=_worker_env(worker.get("env", {})),
        worker_preflight=tuple(str(a) for a in worker.get("preflight", [])),
        budget=_budget(data.get("budget", {}), base),
        rotation=_rotation(data.get("rotation", {})),
        status_line=bool(gw.get("status_line", False)),
        scheduler=_scheduler(data.get("scheduler", {}), base),
    )
    _check_models(config)
    return config


def _table(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"missing table [{name}]")
    return value


def _list(data: dict[str, Any], name: str) -> list[dict[str, Any]]:
    value = data.get(name, [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ConfigError(f"[[{name}]] must be an array of tables")
    return value


def _loopback_host(host: str, where: str) -> str:
    if host not in LOOPBACK:
        raise ConfigError(f"{where} must be a loopback address, got {host!r}")
    return host


def _env_name(value: Any, where: str) -> str:
    name = str(value or "")
    if name and not ENV_NAME.match(name):
        raise ConfigError(f"{where} must be an environment variable NAME, not a value")
    return name


def _router(table: dict[str, Any]) -> RouterConfig:
    base_url = str(table.get("base_url", "http://127.0.0.1:8080/v1")).rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https"):
        raise ConfigError("router.base_url must be http or https")
    _loopback_host(parts.hostname or "", "router.base_url host")
    return RouterConfig(
        base_url=base_url,
        model=str(table.get("model", "")) or _missing("router.model"),
        api_key_env=_env_name(table.get("api_key_env"), "router.api_key_env"),
        timeout_s=float(table.get("timeout_s", 20)),
        max_input_chars=int(table.get("max_input_chars", 6000)),
        min_confidence=float(table.get("min_confidence", 0.6)),
        status_command=tuple(str(a) for a in table.get("status_command", [])),
        systemone=table.get("systemone") is True,
    )


def _missing(where: str) -> str:
    raise ConfigError(f"{where} is required")


def _command(name: str, table: dict[str, Any], where: str) -> CommandEntry:
    command = tuple(str(a) for a in table.get("command", []))
    if PROMPT not in command:
        raise ConfigError(f"{where}.command needs an element that is exactly {PROMPT!r}")
    off = sorted(HOOK_OFF_FLAGS.intersection(command))
    if off:
        raise ConfigError(f"{where}.command switches off the scope hook or sandbox: {off}")
    kind = str(table.get("kind", "cli"))
    if kind != "cli":
        raise ConfigError(f"{where}.kind {kind!r} is not known (only 'cli')")
    label = str(table.get("label", name))
    output = str(table.get("output", "text"))
    if output not in OUTPUTS:
        raise ConfigError(f"{where}.output {output!r} is not known ({', '.join(OUTPUTS)})")
    return CommandEntry(name, command, kind, label, str(table.get("model", "")), output)


def _adapter(worker: dict[str, Any]) -> CommandEntry:
    name = str(worker.get("adapter", ""))
    adapters = worker.get("adapters", {})
    if name not in adapters:
        raise ConfigError(f"worker.adapter {name!r} has no [worker.adapters.{name}] table")
    return _command(name, adapters[name], f"worker.adapters.{name}")


def _helpers(table: Any) -> dict[str, CommandEntry]:
    if not isinstance(table, dict):
        raise ConfigError("[helpers] must be a table")
    helpers = {}
    for name, entry in table.items():
        if not HELPER_NAME.match(name):
            raise ConfigError(f"helper name {name!r} must be lowercase letters, digits, -")
        helpers[name] = _command(name, entry, f"helpers.{name}")
    return helpers


def _worker_env(table: Any) -> dict[str, str]:
    if not isinstance(table, dict):
        raise ConfigError("[worker.env] must be a table")
    env = {}
    for name, value in table.items():
        _env_name(name, "worker.env key")
        if any(word in name for word in SECRET_WORDS):
            raise ConfigError(f"worker.env.{name} looks like a secret; keep it in the real env")
        env[name] = str(value)
    return env


def _budget(table: Any, base: Path) -> BudgetConfig:
    if not isinstance(table, dict):
        raise ConfigError("[budget] must be a table")
    workers = {str(k): int(v) for k, v in dict(table.get("worker_tokens", {})).items()}
    numbers = [int(table.get(k, 0)) for k in ("task_tokens", "reserve_tokens")]
    if any(n < 0 for n in [*numbers, *workers.values()]):
        raise ConfigError("[budget] token counts must be >= 0")
    ledger = table.get("ledger")
    return BudgetConfig(
        task_tokens=numbers[0],
        worker_tokens=workers,
        reserve_tokens=numbers[1],
        expected_output=int(table.get("expected_output", 1000)),
        chars_per_token=max(1, int(table.get("chars_per_token", 4))),
        ledger=base / str(ledger) if ledger else None,
    )


def _rotation(table: Any) -> RotationConfig:
    if not isinstance(table, dict):
        raise ConfigError("[rotation] must be a table")
    return RotationConfig(
        enabled=bool(table.get("enabled", False)),
        cooldown_s=float(table.get("cooldown_s", 600)),
        order=tuple(str(m) for m in table.get("order", [])),
    )


def _scheduler(table: Any, base: Path) -> SchedulerConfig:
    if not isinstance(table, dict):
        raise ConfigError("[scheduler] must be a table")
    sched = str(table.get("config", ""))
    return SchedulerConfig(base / sched if sched else None, str(table.get("cpu_model", "")))


def _model(table: dict[str, Any]) -> ModelEntry:
    name = str(table.get("name", "")) or _missing("models.name")
    context = int(table.get("context", 0))
    if context <= 0:
        raise ConfigError(f"models.{name}.context must be a positive token count")
    return ModelEntry(name, context, str(table.get("about", "")), bool(table.get("review")))


def _rule(table: dict[str, Any]) -> Rule:
    try:
        pattern = re.compile(str(table.get("pattern", "")))
    except re.error as exc:
        raise ConfigError(f"rules.pattern does not compile: {exc}") from exc
    return Rule(pattern, str(table.get("model", "")))


def _check_models(config: Config) -> None:
    names = config.model_names()
    if len(set(names)) != len(names):
        raise ConfigError("model names must be unique")
    if config.default_model not in names:
        raise ConfigError("worker.default_model must be one of [[models]]")
    for rule in config.rules:
        if rule.model not in names:
            raise ConfigError(f"rule model {rule.model!r} is not in [[models]]")
    cpu = [config.scheduler.cpu_model] if config.scheduler.cpu_model else []
    for model in (*config.rotation.order, *config.budget.worker_tokens, *cpu):
        if model not in names:
            raise ConfigError(f"rotation, budget or CPU model {model!r} is not in [[models]]")
    if config.alias in names or config.alias == config.router.model:
        raise ConfigError("gateway.alias must differ from every model name")
