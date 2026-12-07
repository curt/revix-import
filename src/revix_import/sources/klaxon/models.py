"""Klaxon rows as `db` reads them and `mapper` takes them. Times are in UTC."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class KlaxonPlace:
    id: UUID
    uri: str
    title: str
    source: str | None
    lat: float
    lon: float
    ele: float | None


@dataclass(frozen=True)
class KlaxonAttachment:
    """A photo on a post or checkin: the media row plus the attachment's caption."""

    media_id: UUID
    scope: str
    mime_type: str
    description: str | None
    caption: str | None


@dataclass(frozen=True)
class KlaxonCheckin:
    id: UUID
    uri: str
    source: str | None
    published_at: datetime
    checked_in_at: datetime
    place: KlaxonPlace
    attachments: tuple[KlaxonAttachment, ...] = ()


@dataclass(frozen=True)
class KlaxonPost:
    id: UUID
    uri: str
    title: str | None
    source: str | None
    published_at: datetime
    lat: float | None = None
    lon: float | None = None
    ele: float | None = None
    location: str | None = None
    places: tuple[KlaxonPlace, ...] = ()
    attachments: tuple[KlaxonAttachment, ...] = ()
    omitted_places: tuple[UUID, ...] = ()
