from datetime import UTC, datetime, timedelta, timezone

import pytest

from revix_import.core.payloads import (
    CheckinPayload,
    ImagePayload,
    PlacePayload,
    PostPayload,
    utc_iso,
)

DENVER = timezone(timedelta(hours=-7))


def test_place_sends_every_field_so_an_overwrite_clears_what_is_gone() -> None:
    place = PlacePayload(name="Blue Bird", latitude=39.75, longitude=-104.99)

    assert place.to_json() == {
        "name": "Blue Bird",
        "latitude": 39.75,
        "longitude": -104.99,
        "altitude": None,
        "content": None,
    }


def test_place_keeps_altitude_and_content() -> None:
    place = PlacePayload("Peak", 40.0, -105.0, altitude=4345.0, content="High *up*")

    assert place.to_json()["altitude"] == 4345.0
    assert place.to_json()["content"] == "High *up*"


def test_times_are_sent_in_utc_with_a_z() -> None:
    assert utc_iso(datetime(2024, 3, 10, 11, 30, 0, 250_000, tzinfo=DENVER)) == (
        "2024-03-10T18:30:00.250000Z"
    )
    assert utc_iso(datetime(2024, 3, 10, 18, 30, tzinfo=UTC)) == "2024-03-10T18:30:00Z"


def test_refuses_a_time_without_a_zone() -> None:
    with pytest.raises(ValueError, match="no time zone"):
        utc_iso(datetime(2024, 3, 10, 18, 30))


def test_checkin_names_its_place_and_photos() -> None:
    checkin = CheckinPayload(
        content="Espresso",
        published_at=datetime(2024, 3, 10, 18, 30, tzinfo=UTC),
        published_tz="America/Denver",
        starts_at=datetime(2024, 3, 10, 18, 15, tzinfo=UTC),
        starts_tz="America/Denver",
        place_id="PLACE111111",
        image_ids=("PHoTo111111", "PHoTo222222"),
    )

    assert checkin.to_json() == {
        "type": "checkin",
        "content": "Espresso",
        "published_at_utc": "2024-03-10T18:30:00Z",
        "published_tz": "America/Denver",
        "starts_at_utc": "2024-03-10T18:15:00Z",
        "starts_tz": "America/Denver",
        "place_id": "PLACE111111",
        "image_ids": ["PHoTo111111", "PHoTo222222"],
    }


def test_post_names_its_places_and_photos() -> None:
    post = PostPayload(
        name=None,
        content="Long walk",
        published_at=datetime(2023, 7, 1, 2, 0, tzinfo=UTC),
        published_tz="America/Los_Angeles",
        place_ids=("PLACE111111",),
    )

    assert post.to_json() == {
        "type": "post",
        "name": None,
        "content": "Long walk",
        "published_at_utc": "2023-07-01T02:00:00Z",
        "published_tz": "America/Los_Angeles",
        "place_ids": ["PLACE111111"],
        "image_ids": [],
    }


def test_image_sends_only_the_text_it_has() -> None:
    image = ImagePayload(data=b"\xff\xd8", filename="a.jpg", content_type="image/jpeg", alt="Cup")

    assert image.form_fields() == {"alt": "Cup"}
    assert image.file() == ("a.jpg", b"\xff\xd8", "image/jpeg")

    full = ImagePayload(b"x", "b.png", "image/png", alt="A", caption="C")
    assert full.form_fields() == {"alt": "A", "caption": "C"}
    assert ImagePayload(b"x", "b.png", "image/png").form_fields() == {}


def test_post_sends_tags_only_when_it_has_a_list() -> None:
    post = PostPayload("A walk", None, datetime(2023, 7, 1, tzinfo=UTC), "UTC")

    assert "tags" not in post.to_json()
    assert PostPayload(
        "A walk", None, datetime(2023, 7, 1, tzinfo=UTC), "UTC", tags=("Hiking", "Desert")
    ).to_json()["tags"] == ["Hiking", "Desert"]
    assert (
        PostPayload("A walk", None, datetime(2023, 7, 1, tzinfo=UTC), "UTC", tags=()).to_json()[
            "tags"
        ]
        == []
    )
