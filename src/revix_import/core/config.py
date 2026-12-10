"""Settings from the environment, with a `.env` file filling in what it doesn't set."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values


class ConfigError(Exception):
    """A setting is missing or unusable."""


@dataclass(frozen=True)
class Config:
    """Settings every source shares: where Revix is and how to reach it."""

    revix_base_url: str
    revix_token: str | None
    default_tz: str
    allow_insecure_loopback: bool = False


def load_config(environ: Mapping[str, str]) -> Config:
    base_url = required(environ, ("REVIX_BASE_URL",))["REVIX_BASE_URL"]
    allow_insecure = environ.get("REVIX_ALLOW_INSECURE_LOOPBACK", "").strip().lower() == "true"

    return Config(
        revix_base_url=validate_revix_url(base_url, allow_insecure_loopback=allow_insecure),
        revix_token=environ.get("REVIX_TOKEN", "").strip() or None,
        default_tz=known_zone(environ.get("DEFAULT_TZ", "").strip() or "UTC"),
        allow_insecure_loopback=allow_insecure,
    )


def required(environ: Mapping[str, str], names: tuple[str, ...]) -> dict[str, str]:
    """The named settings, trimmed; fails naming every one that's missing or blank."""
    values = {name: environ.get(name, "").strip() for name in names}
    missing = [name for name in names if not values[name]]
    if missing:
        raise ConfigError(f"missing settings: {', '.join(missing)}")
    return values


def validate_revix_url(url: str, *, allow_insecure_loopback: bool = False) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise ConfigError("REVIX_BASE_URL is not a valid URL") from error

    if (
        not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or port == 0
    ):
        raise ConfigError("REVIX_BASE_URL must have a host and no credentials, query, or fragment")

    if parts.scheme == "https":
        return url.rstrip("/")
    if (
        allow_insecure_loopback
        and parts.scheme == "http"
        and parts.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        return url.rstrip("/")
    raise ConfigError("REVIX_BASE_URL must use HTTPS")


def read_env(
    dotenv: Path = Path(".env"), environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """`environ` (the process environment by default) layered over `dotenv`."""
    from_file = {k: v for k, v in dotenv_values(dotenv).items() if v is not None}
    return {**from_file, **(os.environ if environ is None else environ)}


def from_env(dotenv: Path = Path(".env"), environ: Mapping[str, str] | None = None) -> Config:
    return load_config(read_env(dotenv, environ))


def known_zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ConfigError(f"DEFAULT_TZ is not a known time zone: {name}") from error
    return name
