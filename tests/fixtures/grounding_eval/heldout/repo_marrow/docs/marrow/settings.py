"""Settings: built-in defaults, then the TOML file, then the environment.

A later source replaces an earlier one key by key. Environment variables are named after the section and the key,
in capitals, with two underscores between them and the prefix MARROW_ in front. There are deliberately no command line
options for individual settings: what a station runs with should be visible in one of these places.
"""

from __future__ import annotations

import difflib
import logging
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from marrow.errors import ConfigError

log = logging.getLogger("marrow.settings")

DEFAULT_PATH = Path("/etc/marrow/marrow.toml")
ENV_PREFIX = "MARROW_"

# Sent and expected in the X-Marrow-Contract header. The dashboard has its own copy.
HTTP_CONTRACT = 5

# Old spelling -> new spelling. Using an old one logs a warning.
RENAMED = {
    "graft.max_tries": "graft.attempts",
    "strand.fsync_every": "strand.sync_every",
}

# Read by the hub directly from the environment, not part of any section.
FREE_STANDING = {"MARROW_STATIONS", "MARROW_LOG"}


@dataclass
class StrandSettings:
    roll_mib: int = 48
    sync_every: int = 64
    drift_limit_s: int = 20


@dataclass
class CompactionSettings:
    trigger_ratio: float = 0.28
    max_strands: int = 90
    min_age_minutes: int = 35
    codec: str = "zstd"


@dataclass
class GraftSettings:
    interval_minutes: int = 25
    attempts: int = 6
    backoff_base_s: float = 0.8
    backoff_cap_s: float = 40.0
    timeout_s: float = 12.5
    parallel: int = 3


@dataclass
class HttpSettings:
    bind: str = "127.0.0.1:7719"
    page_limit: int = 150


@dataclass
class SplintSettings:
    ttl_s: float = 45.0


@dataclass
class Settings:
    strand: StrandSettings = field(default_factory=StrandSettings)
    compaction: CompactionSettings = field(default_factory=CompactionSettings)
    graft: GraftSettings = field(default_factory=GraftSettings)
    http: HttpSettings = field(default_factory=HttpSettings)
    splint: SplintSettings = field(default_factory=SplintSettings)


def _known_keys() -> list[str]:
    blank = Settings()
    return [f"{s.name}.{f.name}" for s in fields(blank) for f in fields(getattr(blank, s.name))]


def _assign(settings: Settings, dotted: str, raw: Any, source: str) -> None:
    if dotted in RENAMED:
        log.warning("%s: %s is now called %s", source, dotted, RENAMED[dotted])
        dotted = RENAMED[dotted]
    known = _known_keys()
    if dotted not in known:
        close = difflib.get_close_matches(dotted, known, n=1)
        hint = f"; did you mean {close[0]}?" if close else ""
        raise ConfigError(f"{source}: unknown setting {dotted}{hint}")
    section_name, key = dotted.split(".")
    section = getattr(settings, section_name)
    wanted = type(getattr(section, key))
    try:
        value = wanted(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{source}: {dotted} must be {wanted.__name__}, not {raw!r}") from exc
    setattr(section, key, value)


def _from_file(settings: Settings, path: Path) -> None:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    for section, body in data.items():
        if not isinstance(body, dict):
            raise ConfigError(f"{path}: {section} must be a table")
        for key, raw in body.items():
            _assign(settings, f"{section}.{key}", raw, str(path))


def _from_env(settings: Settings, env: Mapping[str, str]) -> None:
    for name in sorted(env):
        if not name.startswith(ENV_PREFIX) or name in FREE_STANDING:
            continue
        dotted = name.removeprefix(ENV_PREFIX).lower().replace("__", ".", 1)
        _assign(settings, dotted, env[name], f"environment variable {name}")


def load(path: Path | None = None, env: Mapping[str, str] | None = None) -> Settings:
    """Build the settings for this process.

    A missing file at the default place is fine. A missing file that was asked for by name is a ConfigError.
    """
    settings = Settings()
    if path is not None and not path.exists():
        raise ConfigError(f"{path} does not exist")
    chosen = path or DEFAULT_PATH
    if chosen.exists():
        _from_file(settings, chosen)
    _from_env(settings, os.environ if env is None else env)
    if settings.compaction.codec not in ("zstd", "none"):
        raise ConfigError(f"compaction.codec must be zstd or none, not {settings.compaction.codec}")
    if settings.graft.attempts < 1:
        raise ConfigError("graft.attempts must be at least 1")
    return settings
