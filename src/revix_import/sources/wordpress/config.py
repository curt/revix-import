"""The WordPress source's one setting: which export file to read."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from revix_import.core.config import ConfigError


@dataclass(frozen=True)
class WordpressConfig:
    export_file: Path


def load_wordpress_config(environ: Mapping[str, str], file: Path | None) -> WordpressConfig:
    """`file` (from `--file`) wins over `WORDPRESS_EXPORT_FILE`."""
    if file is not None:
        return WordpressConfig(file)
    named = environ.get("WORDPRESS_EXPORT_FILE", "").strip()
    if not named:
        raise ConfigError("missing settings: WORDPRESS_EXPORT_FILE (or pass --file)")
    return WordpressConfig(Path(named))
