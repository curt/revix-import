from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from revix_import.core.ids import generate_id
from revix_import.core.items import ImageItem, PlaceItem
from revix_import.core.payloads import PlacePayload, PostPayload
from revix_import.sources.wordpress.mapper import image_id, map_post, place_id, post_id
from revix_import.sources.wordpress.wxr import Export, PostRef, read_export

FIXTURE = Path(__file__).parents[2] / "fixtures" / "wordpress_export.xml"


@pytest.fixture(scope="module")
def export() -> Export:
    return read_export(FIXTURE)


def post(export: Export, id: int) -> object:
    found = export.find(PostRef("id", str(id)))
    assert found is not None
    return found


def test_ids_are_pinned() -> None:
    # Ids are a contract: changing these makes re-runs create duplicates.
    assert post_id("blog.example", 28) == generate_id("wordpress:blog.example:post:28")
    assert place_id("blog.example", 28) == generate_id("wordpress:blog.example:place:28")
    assert image_id("blog.example", 76, "Skull Mesa") == generate_id(
        "wordpress:blog.example:image:76:Skull Mesa"
    )
    assert generate_id("wordpress:blog.example:post:28") == "MbhYeSCUAFo"


def test_maps_a_post_with_inline_photos_a_featured_photo_tags_and_a_place(
    export: Export,
) -> None:
    found = export.find(PostRef("id", "28"))
    assert found is not None

    item = map_post(found, export, "America/Chicago")

    mesa = image_id("blog.example", 76, "Skull Mesa, far away.")
    creek = image_id("blog.example", 77, "")
    trailhead = image_id("blog.example", 80, "")
    place = place_id("blog.example", 28)
    assert item.kind == "post"
    assert item.id == post_id("blog.example", 28)
    assert item.source_uri == "https://blog.example/2021/02/07/skull-mesa-again/"
    assert item.places == (
        PlaceItem(
            place,
            None,
            PlacePayload("33.9146844928, -111.9169994655", 33.9146844928, -111.9169994655),
        ),
    )
    assert item.images == (
        ImageItem(
            mesa,
            "wp-content/uploads/2021/09/mesa.jpg",
            "mesa.jpg",
            "image/jpeg",
            None,
            "Skull Mesa, far away.",
        ),
        ImageItem(
            creek,
            "wp-content/uploads/2021/09/creek-scaled.png",
            "creek-scaled.png",
            "image/png",
            "A trickle of water",
            None,
        ),
        ImageItem(
            trailhead,
            "wp-content/uploads/2021/09/trailhead.jpeg",
            "trailhead.jpeg",
            "image/jpeg",
            "The trailhead sign",
            None,
        ),
    )
    assert item.left_out == ()
    assert item.notes == ()
    assert item.payload == PostPayload(
        name="Third time\u2019s not the charm",
        content=(
            "Third time\u2019s not always the charm.\n\n"
            f"![](attachment:{mesa})\n\n"
            "We walked [again](https://blog.example/2021/01/30/defeat/).\n\n"
            f"![A trickle of water](attachment:{creek})"
        ),
        published_at=datetime(2021, 2, 7, 23, 4, tzinfo=UTC),
        published_tz="America/Phoenix",
        place_ids=(place,),
        image_ids=(mesa, creek, trailhead),
        tags=("Cave Creek", "Hiking & walking"),
    )


def test_without_a_place_uses_the_default_zone_and_reports_what_it_left_out(
    export: Export,
) -> None:
    found = export.find(PostRef("id", "40"))
    assert found is not None

    item = map_post(found, export, "America/Chicago")

    assert item.places == ()
    assert item.images == ()
    assert item.notes == (
        ("gpx", "https://blog.example/wp-content/uploads/2021/03/bear.gpx", "GPX track"),
        ("block", "72", "reusable block"),
    )
    assert isinstance(item.payload, PostPayload)
    assert item.payload.published_tz == "America/Chicago"
    assert item.payload.content == "Up and down."
    assert item.payload.name == "Bear Mountain"
    assert item.payload.tags == ()


def test_a_featured_photo_already_inline_isnt_added_twice(export: Export) -> None:
    found = export.find(PostRef("id", "28"))
    assert found is not None

    item = map_post(replace(found, thumbnail_id=77), export, "UTC")

    assert [image.key.rsplit("/", 1)[1] for image in item.images] == [
        "mesa.jpg",
        "creek-scaled.png",
    ]


def test_leaves_out_photos_it_cant_send(export: Export) -> None:
    found = export.find(PostRef("id", "28"))
    assert found is not None
    attachments = {
        **export.attachments,
        76: replace(export.attachments[76], url="https://blog.example/uploads/mesa.heic"),
        80: replace(export.attachments[80], url="https://cdn.example/trailhead.jpg"),
    }
    gpx = replace(found, thumbnail_id=90)

    item = map_post(gpx, replace(export, attachments=attachments), "UTC")

    assert [image.filename for image in item.images] == ["creek-scaled.png"]
    assert item.left_out == (
        ("76", "unsupported type .heic"),
        ("90", "unsupported type .gpx"),
    )
    assert item.notes == ()
    assert isinstance(item.payload, PostPayload)
    assert item.payload.image_ids == (item.images[0].id,)
    # The photo left out keeps its alt text in place of the photo.
    assert "attachment:" + image_id("blog.example", 76, "Skull Mesa, far away.") not in (
        item.payload.content or ""
    )

    cdn = map_post(replace(found, thumbnail_id=80), replace(export, attachments=attachments), "UTC")
    assert ("80", "not on https://blog.example") in cdn.left_out


def test_an_empty_post_has_no_content(export: Export) -> None:
    found = export.find(PostRef("id", "40"))
    assert found is not None

    item = map_post(
        replace(found, content="<!-- wp:paragraph --><p> </p><!-- /wp:paragraph -->"), export, "UTC"
    )

    assert isinstance(item.payload, PostPayload)
    assert item.payload.content is None


def test_refuses_a_post_with_no_publication_date(export: Export) -> None:
    found = export.find(PostRef("id", "40"))
    assert found is not None

    with pytest.raises(LookupError, match=r"^not published$"):
        map_post(replace(found, published_at=None), export, "UTC")


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("https://blog.example/uploads/2021.09/photo", "unsupported type (none)"),
        ("https://blog.example/uploads/photo.tar.gz", "unsupported type .gz"),
        ("http://blog.example/uploads/photo.jpg", "not on https://blog.example"),
    ],
)
def test_names_why_a_featured_photo_was_left_out(export: Export, url: str, reason: str) -> None:
    found = export.find(PostRef("id", "40"))
    assert found is not None
    attachments = {80: replace(export.attachments[80], url=url)}

    item = map_post(
        replace(found, thumbnail_id=80), replace(export, attachments=attachments), "UTC"
    )

    assert item.left_out == (("80", reason),)


def test_reads_type_and_name_from_the_last_part_of_the_path(export: Export) -> None:
    found = export.find(PostRef("id", "40"))
    assert found is not None
    url = "https://blog.example/uploads/v1.2/Photo.Final.JPG"
    attachments = {80: replace(export.attachments[80], url=url)}

    item = map_post(
        replace(found, thumbnail_id=80), replace(export, attachments=attachments), "UTC"
    )

    [image] = item.images
    assert (image.key, image.filename, image.content_type) == (
        "uploads/v1.2/Photo.Final.JPG",
        "Photo.Final.JPG",
        "image/jpeg",
    )
