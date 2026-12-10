"""What a source's mapper hands the runner: payloads plus what's needed to send them."""

from dataclasses import dataclass
from typing import Literal

from revix_import.core.payloads import EntryPayload, ImagePayload, PlacePayload


@dataclass(frozen=True)
class PlaceItem:
    id: str
    source_uri: str | None
    payload: PlacePayload


@dataclass(frozen=True)
class ImageItem:
    id: str
    key: str
    filename: str
    content_type: str
    alt: str | None
    caption: str | None

    def payload(self, data: bytes) -> ImagePayload:
        return ImagePayload(data, self.filename, self.content_type, self.alt, self.caption)


@dataclass(frozen=True)
class EntryItem:
    kind: Literal["checkin", "post"]
    id: str
    source_uri: str
    places: tuple[PlaceItem, ...]
    images: tuple[ImageItem, ...]
    left_out: tuple[tuple[str, str], ...]
    payload: EntryPayload
    omitted_places: tuple[str, ...] = ()
    # Other parts left out, as (kind, ref, reason): a map track, a shortcode.
    notes: tuple[tuple[str, str, str], ...] = ()
