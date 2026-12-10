"""Turns a WordPress post into what the import API takes. Pure: no file or network."""

from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from revix_import.core.ids import generate_id
from revix_import.core.items import EntryItem, ImageItem, PlaceItem
from revix_import.core.payloads import PlacePayload, PostPayload
from revix_import.core.timezones import zone_for
from revix_import.sources.wordpress.content import InlineImage, Location, convert
from revix_import.sources.wordpress.wxr import Attachment, Export, WpPost

# Revix takes these, by file extension since WXR doesn't give a type.
TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
}


def post_id(host: str, wp_id: int) -> str:
    return generate_id(f"wordpress:{host}:post:{wp_id}")


def place_id(host: str, wp_id: int) -> str:
    return generate_id(f"wordpress:{host}:place:{wp_id}")


def image_id(host: str, attachment_id: int, caption: str) -> str:
    # Revix stores captions on images, so only identical captions can share a row.
    return generate_id(f"wordpress:{host}:image:{attachment_id}:{caption}")


def map_post(post: WpPost, export: Export, default_tz: str) -> EntryItem:
    host = export.site.host

    def inline_id(image: InlineImage) -> str:
        return image_id(host, image.attachment.post_id, image.caption_text)

    converted = convert(
        post.content,
        export.site,
        export.attachments,
        inline_id,
        refused=lambda attachment: refusal(attachment, host),
    )
    images = [image_item(image, inline_id(image)) for image in converted.images]
    left_out = [(ref, reason) for kind, ref, reason in converted.notes if kind == "image"]

    featured = export.attachments.get(post.thumbnail_id) if post.thumbnail_id else None
    inline_attachments = {image.attachment.post_id for image in converted.images}
    if featured is not None and featured.post_id not in inline_attachments:
        reason = refusal(featured, host)
        if reason is None:
            plain = InlineImage(featured, featured.alt, None, "")
            images.append(image_item(plain, image_id(host, featured.post_id, "")))
        else:
            left_out.append((str(featured.post_id), reason))

    places = place_items(host, post, converted.location)
    lat, lon = (
        (converted.location.lat, converted.location.lon) if converted.location else (None, None)
    )

    return EntryItem(
        kind="post",
        id=post_id(host, post.post_id),
        source_uri=post.link,
        places=places,
        images=tuple(images),
        left_out=tuple(left_out),
        notes=tuple(note for note in converted.notes if note[0] != "image"),
        payload=PostPayload(
            name=post.title.strip() or None,
            content=converted.markdown or None,
            published_at=published_at(post),
            published_tz=zone_for(lat, lon, default_tz),
            place_ids=tuple(place.id for place in places),
            image_ids=tuple(image.id for image in images),
            tags=post.tags,
        ),
    )


def refusal(attachment: Attachment, host: str) -> str | None:
    parts = urlsplit(attachment.url)
    if parts.scheme != "https" or parts.hostname != host:
        return f"not on https://{host}"
    suffix = PurePosixPath(parts.path).suffix.lower()
    if suffix.lstrip(".") not in TYPES:
        return f"unsupported type {suffix or '(none)'}"
    return None


def image_item(image: InlineImage, id: str) -> ImageItem:
    path = PurePosixPath(urlsplit(image.attachment.url).path)
    return ImageItem(
        id=id,
        key=str(path).lstrip("/"),
        filename=path.name,
        content_type=TYPES[path.suffix.lower().lstrip(".")],
        alt=image.alt,
        caption=image.caption,
    )


def place_items(host: str, post: WpPost, location: Location | None) -> tuple[PlaceItem, ...]:
    if location is None:
        return ()
    name = f"{location.lat}, {location.lon}"
    payload = PlacePayload(name, location.lat, location.lon)
    return (PlaceItem(id=place_id(host, post.post_id), source_uri=None, payload=payload),)


def published_at(post: WpPost) -> datetime:
    if post.published_at is None:
        raise LookupError("not published")
    return post.published_at
