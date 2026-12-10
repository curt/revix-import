"""Klaxon's settings: its database and where its photos are."""

from collections.abc import Mapping
from dataclasses import dataclass

from revix_import.core.config import required

NAMES = ("KLAXON_DB_URL", "KLAXON_PROFILE_ID", "KLAXON_MEDIA_BASE_URL")


@dataclass(frozen=True)
class KlaxonConfig:
    db_url: str
    profile_id: str
    media_base_url: str


def load_klaxon_config(environ: Mapping[str, str]) -> KlaxonConfig:
    values = required(environ, NAMES)
    return KlaxonConfig(
        db_url=values["KLAXON_DB_URL"],
        profile_id=values["KLAXON_PROFILE_ID"],
        media_base_url=values["KLAXON_MEDIA_BASE_URL"].rstrip("/"),
    )
