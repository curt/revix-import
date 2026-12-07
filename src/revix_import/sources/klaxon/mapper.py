"""Turns Klaxon rows into what the import API takes. Pure: no database or network."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from revix_import.core.ids import generate_id
from revix_import.core.payloads import (
    CheckinPayload,
    EntryPayload,
    ImagePayload,
    PlacePayload,
    PostPayload,
)
from revix_import.core.timezones import zone_for
from revix_import.sources.klaxon.models import (
    KlaxonAttachment,
    KlaxonCheckin,
    KlaxonPlace,
    KlaxonPost,
)
from revix_import.sources.klaxon.refs import uuid_to_base58

# Revix takes these; the extension is the one Klaxon gave the raw file.
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}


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
    omitted_places: tuple[UUID, ...] = ()


def map_place(place: KlaxonPlace) -> PlaceItem:
    return PlaceItem(
        id=generate_id(str(place.id)),
        source_uri=place.uri,
        payload=PlacePayload(place.title, place.lat, place.lon, place.ele, blank(place.source)),
    )


def map_checkin(checkin: KlaxonCheckin, default_tz: str) -> EntryItem:
    place = map_place(checkin.place)
    images, left_out = map_attachments(checkin.attachments)
    zone = zone_for(checkin.place.lat, checkin.place.lon, default_tz)

    return EntryItem(
        kind="checkin",
        id=generate_id(str(checkin.id)),
        source_uri=checkin.uri,
        places=(place,),
        images=images,
        left_out=left_out,
        payload=CheckinPayload(
            content=blank(checkin.source),
            published_at=checkin.published_at,
            published_tz=zone,
            starts_at=checkin.checked_in_at,
            starts_tz=zone,
            place_id=place.id,
            image_ids=tuple(image.id for image in images),
        ),
    )


def map_post(post: KlaxonPost, default_tz: str) -> EntryItem:
    """A post's zone is its first place's, or its inline location's, or the default."""
    places = tuple(map_place(place) for place in post.places) + inline_place(post)
    images, left_out = map_attachments(post.attachments)
    coordinates = [(p.lat, p.lon) for p in post.places] + [(post.lat, post.lon)]
    lat, lon = coordinates[0]

    return EntryItem(
        kind="post",
        omitted_places=post.omitted_places,
        id=generate_id(str(post.id)),
        source_uri=post.uri,
        places=places,
        images=images,
        left_out=left_out,
        payload=PostPayload(
            name=blank(post.title),
            content=blank(post.source),
            published_at=post.published_at,
            published_tz=zone_for(lat, lon, default_tz),
            place_ids=tuple(place.id for place in places),
            image_ids=tuple(image.id for image in images),
        ),
    )


def inline_place(post: KlaxonPost) -> tuple[PlaceItem, ...]:
    """A post's own location, as a place whose id comes from the post's UUID."""
    if post.lat is None or post.lon is None:
        return ()
    name = blank(post.location) or f"{post.lat}, {post.lon}"
    payload = PlacePayload(name, post.lat, post.lon, altitude=post.ele)
    return (PlaceItem(id=generate_id(str(post.id)), source_uri=None, payload=payload),)


def map_attachments(
    attachments: tuple[KlaxonAttachment, ...],
) -> tuple[tuple[ImageItem, ...], tuple[tuple[str, str], ...]]:
    images: list[ImageItem] = []
    left_out: list[tuple[str, str]] = []
    for attachment in attachments:
        b58 = uuid_to_base58(attachment.media_id)
        ext = EXTENSIONS.get(attachment.mime_type)
        if ext is None:
            left_out.append((b58, f"unsupported type {attachment.mime_type}"))
            continue
        images.append(
            ImageItem(
                id=attachment_image_id(attachment.media_id, attachment.caption),
                key=f"media/{attachment.scope}/{b58}/raw.{ext}",
                filename=f"{b58}.{ext}",
                content_type=attachment.mime_type,
                alt=blank(attachment.description),
                caption=blank(attachment.caption),
            )
        )
    return tuple(images), tuple(left_out)


def attachment_image_id(media_id: UUID, caption: str | None) -> str:
    # Revix stores captions on images, so only identical captions can share a row.
    return generate_id(f"klaxon:image:caption:{media_id}:{blank(caption) or ''}")


def blank(text: str | None) -> str | None:
    return text if text and text.strip() else None
