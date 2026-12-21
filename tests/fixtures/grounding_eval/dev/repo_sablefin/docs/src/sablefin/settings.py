"""Settings: defaults, TOML file, environment, command line (later sources win)."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .errors import SettingsError

ENV_PREFIX = "SBLF_"
SEARCH_PATHS = ("/etc/sablefin/sablefin.toml", "~/.config/sablefin.toml")

# Old name -> new name. Using an old name is an error that names the replacement.
RENAMED = {"relay.drain_interval": "relay.flush_interval_s", "spool.queue_dir": "spool.directory"}

ON_FULL_CHOICES = ("drop_oldest", "reject")


@dataclass(frozen=True)
class SpoolSettings:
    directory: str = "/var/lib/sablefin/spool"
    segment_max_bytes: int = 6 * 1024 * 1024
    max_segments: int = 48  # sealed segments plus the open one
    on_full: str = "drop_oldest"
    fsync_every: int = 25  # records

    def check(self) -> None:
        if self.on_full not in ON_FULL_CHOICES:
            raise SettingsError(f"spool.on_full must be one of {ON_FULL_CHOICES}, not {self.on_full!r}")
        if self.max_segments < 2:
            raise SettingsError("spool.max_segments must be at least 2")


@dataclass(frozen=True)
class RelaySettings:
    profile: str = "gullwing"
    batch_size: int = 240  # readings
    flush_interval_s: float = 17.0
    connect_timeout_s: float = 6.5
    ack_timeout_s: float = 43.0
    compress_over_bytes: int = 2048
    mirror_url: str = ""

    def check(self) -> None:
        if not 1 <= self.batch_size <= 900:
            raise SettingsError("relay.batch_size must be between 1 and 900")
        if self.flush_interval_s < 2:
            raise SettingsError("relay.flush_interval_s below 2 seconds would keep the radio on")


@dataclass(frozen=True)
class Settings:
    spool: SpoolSettings = field(default_factory=SpoolSettings)
    relay: RelaySettings = field(default_factory=RelaySettings)


SECTIONS: dict[str, type] = {"spool": SpoolSettings, "relay": RelaySettings}
# "health" is read by sablefin.health, which has its own defaults.
FOREIGN_SECTIONS = {"health", "logging"}


def _from_file() -> dict[str, Any]:
    for candidate in SEARCH_PATHS:
        path = Path(candidate).expanduser()
        if path.is_file():
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            return {f"{sec}.{key}": v for sec, body in data.items() if sec not in FOREIGN_SECTIONS
                    for key, v in body.items()}
    return {}


def _from_env(env: Mapping[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, value in env.items():
        if name.startswith(ENV_PREFIX) and "__" in name:
            section, key = name[len(ENV_PREFIX):].lower().split("__", 1)
            if section not in FOREIGN_SECTIONS:
                out[f"{section}.{key}"] = value
    return out


def _convert(cls: type, key: str, value: Any) -> Any:
    kinds = {f.name: type(f.default) for f in fields(cls)}
    if key not in kinds:
        raise SettingsError(f"unknown key {key!r}")
    try:
        return kinds[key](value)
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{key}: cannot use {value!r}") from exc


def load(overrides: Iterable[str] = (), env: Mapping[str, str] | None = None) -> Settings:
    """Build the settings. ``overrides`` are the ``section.key=value`` strings of ``--set``."""
    merged: dict[str, Any] = {}
    merged.update(_from_file())
    merged.update(_from_env(os.environ if env is None else env))
    merged.update(dict(item.split("=", 1) for item in overrides))

    values: dict[str, dict[str, Any]] = {name: {} for name in SECTIONS}
    for dotted, raw in merged.items():
        if dotted in RENAMED:
            raise SettingsError(f"{dotted} was renamed, use {RENAMED[dotted]}")
        section, _, key = dotted.partition(".")
        if section not in SECTIONS:
            raise SettingsError(f"unknown section {section!r}")
        values[section][key] = _convert(SECTIONS[section], key, raw)

    settings = Settings(**{name: cls(**values[name]) for name, cls in SECTIONS.items()})
    settings.spool.check()
    settings.relay.check()
    return settings
