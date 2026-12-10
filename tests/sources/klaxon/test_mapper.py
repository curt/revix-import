from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest

from revix_import.core.ids import generate_id
from revix_import.core.items import EntryItem, ImageItem, PlaceItem
from revix_import.core.payloads import CheckinPayload, ImagePayload, PlacePayload, PostPayload
from revix_import.sources.klaxon.mapper import (
    map_checkin,
    map_place,
    map_post,
)
from revix_import.sources.klaxon.models import (
    KlaxonAttachment,
    KlaxonCheckin,
    KlaxonPlace,
    KlaxonPost,
)
from revix_import.sources.klaxon.refs import uuid_to_base58

PLACE_UUID = UUID("11111111-1111-4111-8111-111111111111")
POST_UUID = UUID("22222222-2222-4222-8222-222222222222")
CHECKIN_UUID = UUID("33333333-3333-4333-8333-333333333333")
MEDIA_UUID = UUID("44444444-4444-4444-8444-444444444444")
HEIC_UUID = UUID("55555555-5555-4555-8555-555555555555")
TOKYO_UUID = UUID("66666666-6666-4666-8666-666666666666")

DENVER_PLACE = KlaxonPlace(
    id=PLACE_UUID,
    uri="https://klaxon.example/places/P",
    title="Blue Bird",
    source="Good *coffee*",
    lat=39.75,
    lon=-104.99,
    ele=1609.0,
)
TOKYO_PLACE = KlaxonPlace(
    TOKYO_UUID, "https://klaxon.example/places/T", "Shibuya", None, 35.66, 139.7, None
)

PHOTO = KlaxonAttachment(
    media_id=MEDIA_UUID,
    scope="post",
    mime_type="image/jpeg",
    description="A cup",
    caption="Morning",
)
HEIC = KlaxonAttachment(HEIC_UUID, "post", "image/heic", None, None)

PUBLISHED = datetime(2024, 3, 10, 18, 30, tzinfo=UTC)
CHECKED_IN = datetime(2024, 3, 10, 18, 15, tzinfo=UTC)


def test_place_gets_its_id_from_its_uuid_text() -> None:
    assert map_place(DENVER_PLACE) == PlaceItem(
        id=generate_id("11111111-1111-4111-8111-111111111111"),
        source_uri="https://klaxon.example/places/P",
        payload=PlacePayload(
            name="Blue Bird",
            latitude=39.75,
            longitude=-104.99,
            altitude=1609.0,
            content="Good *coffee*",
        ),
    )


def test_image_comes_from_the_raw_media_file() -> None:
    [image] = map_post(post(attachments=(PHOTO,)), "UTC").images
    b58 = uuid_to_base58(MEDIA_UUID)

    assert image == ImageItem(
        id=generate_id(f"klaxon:image:caption:{MEDIA_UUID}:Morning"),
        key=f"media/post/{b58}/raw.jpg",
        filename=f"{b58}.jpg",
        content_type="image/jpeg",
        alt="A cup",
        caption="Morning",
    )
    assert image.payload(b"\xff\xd8") == ImagePayload(
        b"\xff\xd8", f"{b58}.jpg", "image/jpeg", alt="A cup", caption="Morning"
    )


@pytest.mark.parametrize(
    ("mime", "ext"),
    [("image/jpeg", "jpg"), ("image/png", "png"), ("image/gif", "gif"), ("image/webp", "webp")],
)
def test_each_supported_type_keeps_klaxons_extension(mime: str, ext: str) -> None:
    attachment = KlaxonAttachment(MEDIA_UUID, "checkin", mime, None, None)

    [image] = map_post(post(attachments=(attachment,)), "UTC").images

    assert image.key.endswith(f"/raw.{ext}")
    assert image.key.startswith("media/checkin/")


def test_a_blank_caption_or_description_is_none() -> None:
    attachment = KlaxonAttachment(MEDIA_UUID, "post", "image/png", "  ", "")

    [image] = map_post(post(attachments=(attachment,)), "UTC").images

    assert (image.alt, image.caption) == (None, None)


def checkin(**changes: object) -> KlaxonCheckin:
    base = KlaxonCheckin(
        id=CHECKIN_UUID,
        uri="https://klaxon.example/places/P/checkins/C",
        source="Espresso",
        published_at=PUBLISHED,
        checked_in_at=CHECKED_IN,
        place=DENVER_PLACE,
        attachments=(PHOTO, HEIC),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def post(**changes: object) -> KlaxonPost:
    base = KlaxonPost(
        id=POST_UUID,
        uri="https://klaxon.example/posts/X",
        title="A walk",
        source="Long walk",
        published_at=PUBLISHED,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_checkin_carries_its_place_photos_and_local_zone() -> None:
    item = map_checkin(checkin(), "UTC")

    assert item == EntryItem(
        kind="checkin",
        id=generate_id(str(CHECKIN_UUID)),
        source_uri="https://klaxon.example/places/P/checkins/C",
        places=(map_place(DENVER_PLACE),),
        images=map_post(post(attachments=(PHOTO,)), "UTC").images,
        left_out=((uuid_to_base58(HEIC_UUID), "unsupported type image/heic"),),
        payload=CheckinPayload(
            content="Espresso",
            published_at=PUBLISHED,
            published_tz="America/Denver",
            starts_at=CHECKED_IN,
            starts_tz="America/Denver",
            place_id=generate_id(str(PLACE_UUID)),
            image_ids=(generate_id(f"klaxon:image:caption:{MEDIA_UUID}:Morning"),),
        ),
    )


def test_post_links_its_places_and_takes_the_zone_of_the_first() -> None:
    item = map_post(post(places=(TOKYO_PLACE, DENVER_PLACE)), "America/Chicago")

    assert item.kind == "post"
    assert item.id == generate_id(str(POST_UUID))
    assert item.places == (map_place(TOKYO_PLACE), map_place(DENVER_PLACE))
    assert item.payload == PostPayload(
        name="A walk",
        content="Long walk",
        published_at=PUBLISHED,
        published_tz="Asia/Tokyo",
        place_ids=(generate_id(str(TOKYO_UUID)), generate_id(str(PLACE_UUID))),
        image_ids=(),
    )


def test_post_inline_location_becomes_a_place_of_its_own() -> None:
    item = map_post(post(lat=42.88, lon=-8.54, ele=260.0, location="Santiago"), "UTC")

    inline = PlaceItem(
        id=generate_id(str(POST_UUID)),
        source_uri=None,
        payload=PlacePayload("Santiago", 42.88, -8.54, altitude=260.0),
    )
    assert item.places == (inline,)
    assert item.payload.place_ids == (inline.id,)  # type: ignore[union-attr]
    assert item.payload.published_tz == "Europe/Madrid"


def test_an_unnamed_inline_location_is_named_by_its_coordinates() -> None:
    item = map_post(post(lat=42.88, lon=-8.54, location=" "), "UTC")

    assert item.places[0].payload.name == "42.88, -8.54"


def test_inline_location_comes_after_linked_places() -> None:
    item = map_post(post(places=(TOKYO_PLACE,), lat=42.88, lon=-8.54), "UTC")

    assert [p.payload.name for p in item.places] == ["Shibuya", "42.88, -8.54"]
    assert item.payload.published_tz == "Asia/Tokyo"


@pytest.mark.parametrize(("lat", "lon"), [(42.88, None), (None, -8.54)])
def test_half_a_location_is_no_location(lat: float | None, lon: float | None) -> None:
    item = map_post(post(lat=lat, lon=lon), "America/Chicago")

    assert item.places == ()
    assert item.payload.published_tz == "America/Chicago"


def test_post_without_a_place_uses_the_default_zone_and_keeps_photo_order() -> None:
    second = KlaxonAttachment(HEIC_UUID, "post", "image/png", None, None)

    item = map_post(post(title=None, source=None, attachments=(PHOTO, second)), "America/Chicago")

    assert item.payload == PostPayload(
        name=None,
        content=None,
        published_at=PUBLISHED,
        published_tz="America/Chicago",
        place_ids=(),
        image_ids=(
            generate_id(f"klaxon:image:caption:{MEDIA_UUID}:Morning"),
            generate_id(f"klaxon:image:caption:{HEIC_UUID}:"),
        ),
    )
    assert item.left_out == ()


def test_blank_text_is_sent_as_none() -> None:
    item = map_post(post(title="  ", source=""), "UTC")

    assert (item.payload.name, item.payload.content) == (None, None)  # type: ignore[union-attr]
    assert map_checkin(checkin(source=" "), "UTC").payload.content is None


def test_checkin_falls_back_when_its_place_has_no_zone() -> None:
    nowhere = replace(DENVER_PLACE, lat=91.0)

    payload = map_checkin(checkin(place=nowhere), "America/Chicago").payload

    assert (payload.published_tz, payload.starts_tz) == ("America/Chicago", "America/Chicago")  # type: ignore[union-attr]


def test_post_keeps_its_klaxon_uri() -> None:
    assert map_post(post(), "UTC").source_uri == "https://klaxon.example/posts/X"


def test_keeps_going_past_an_unsupported_photo() -> None:
    item = map_post(post(attachments=(HEIC, PHOTO)), "UTC")

    assert [image.id for image in item.images] == [
        generate_id(f"klaxon:image:caption:{MEDIA_UUID}:Morning")
    ]
    assert item.left_out == ((uuid_to_base58(HEIC_UUID), "unsupported type image/heic"),)
