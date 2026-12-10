"""What the import API accepts, built by a source's mapper and sent by `RevixClient`."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

type Json = dict[str, Any]


def utc_iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError(f"time has no time zone: {moment.isoformat()}")
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class PlacePayload:
    name: str
    latitude: float
    longitude: float
    altitude: float | None = None
    content: str | None = None

    def to_json(self) -> Json:
        return {
            "name": self.name,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "altitude": self.altitude,
            "content": self.content,
        }


@dataclass(frozen=True)
class ImagePayload:
    data: bytes
    filename: str
    content_type: str
    alt: str | None = None
    caption: str | None = None

    def form_fields(self) -> dict[str, str]:
        """The text fields; a missing one is left out, which the API takes as empty."""
        fields = {"alt": self.alt, "caption": self.caption}
        return {name: value for name, value in fields.items() if value is not None}

    def file(self) -> tuple[str, bytes, str]:
        return (self.filename, self.data, self.content_type)


@dataclass(frozen=True)
class CheckinPayload:
    content: str | None
    published_at: datetime
    published_tz: str
    starts_at: datetime
    starts_tz: str
    place_id: str
    image_ids: tuple[str, ...] = ()

    def to_json(self) -> Json:
        return {
            "type": "checkin",
            "content": self.content,
            "published_at_utc": utc_iso(self.published_at),
            "published_tz": self.published_tz,
            "starts_at_utc": utc_iso(self.starts_at),
            "starts_tz": self.starts_tz,
            "place_id": self.place_id,
            "image_ids": list(self.image_ids),
        }


@dataclass(frozen=True)
class PostPayload:
    name: str | None
    content: str | None
    published_at: datetime
    published_tz: str
    place_ids: tuple[str, ...] = ()
    image_ids: tuple[str, ...] = ()
    # None leaves the entry's tags alone; a tuple sets them exactly.
    tags: tuple[str, ...] | None = None

    def to_json(self) -> Json:
        json: Json = {
            "type": "post",
            "name": self.name,
            "content": self.content,
            "published_at_utc": utc_iso(self.published_at),
            "published_tz": self.published_tz,
            "place_ids": list(self.place_ids),
            "image_ids": list(self.image_ids),
        }
        if self.tags is not None:
            json["tags"] = list(self.tags)
        return json


type EntryPayload = CheckinPayload | PostPayload
