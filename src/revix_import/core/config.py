"""Settings from the environment, with a `.env` file filling in what it doesn't set."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

REQUIRED = ("REVIX_BASE_URL", "KLAXON_DB_URL", "KLAXON_PROFILE_ID", "KLAXON_MEDIA_BASE_URL")


class ConfigError(Exception):
    """A setting is missing or unusable."""


@dataclass(frozen=True)
class Config:
    revix_base_url: str
    revix_token: str | None
    klaxon_db_url: str
    klaxon_profile_id: str
    klaxon_media_base_url: str
    default_tz: str


def load_config(environ: Mapping[str, str]) -> Config:
    values = {
        name: environ.get(name, "").strip() for name in (*REQUIRED, "REVIX_TOKEN", "DEFAULT_TZ")
    }

    missing = [name for name in REQUIRED if not values[name]]
    if missing:
        raise ConfigError(f"missing settings: {', '.join(missing)}")

    return Config(
        revix_base_url=values["REVIX_BASE_URL"].rstrip("/"),
        revix_token=values["REVIX_TOKEN"] or None,
        klaxon_db_url=values["KLAXON_DB_URL"],
        klaxon_profile_id=values["KLAXON_PROFILE_ID"],
        klaxon_media_base_url=values["KLAXON_MEDIA_BASE_URL"].rstrip("/"),
        default_tz=known_zone(values["DEFAULT_TZ"] or "UTC"),
    )


def from_env(dotenv: Path = Path(".env"), environ: Mapping[str, str] | None = None) -> Config:
    """Loads settings from `environ` (the process environment by default) over `dotenv`."""
    from_file = {k: v for k, v in dotenv_values(dotenv).items() if v is not None}
    return load_config({**from_file, **(os.environ if environ is None else environ)})


def known_zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ConfigError(f"DEFAULT_TZ is not a known time zone: {name}") from error
    return name
