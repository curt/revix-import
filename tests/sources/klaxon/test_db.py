import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from revix_import.sources.klaxon.db import KlaxonDb
from revix_import.sources.klaxon.models import (
    KlaxonAttachment,
    KlaxonCheckin,
    KlaxonPlace,
    KlaxonPost,
)

URL = os.environ.get("KLAXON_TEST_DB_URL")
SCHEMA_SQL = (Path(__file__).parents[2] / "fixtures" / "klaxon_schema.sql").read_text()
PROFILE = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER_PROFILE = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")

pytestmark = pytest.mark.skipif(URL is None, reason="KLAXON_TEST_DB_URL isn't set")


class Seed:
    """Writes Klaxon rows into the test schema."""

    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self.conn = conn
        self.clock = 0

    def tick(self) -> datetime:
        self.clock += 1
        return datetime(2024, 1, 1, 0, 0, self.clock)

    def insert(self, table: str, **values: Any) -> UUID:
        values.setdefault("id", uuid4())
        now = self.tick()
        values.setdefault("inserted_at", now)
        values.setdefault("updated_at", now)
        columns = ", ".join(values)
        params = ", ".join(f"%({name})s" for name in values)
        self.conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({params})", values)
        id: UUID = values["id"]
        return id

    def visible(self, **values: Any) -> dict[str, Any]:
        defaults = {
            "origin": "local",
            "status": "published",
            "visibility": "public",
            "profile_id": PROFILE,
        }
        return {**defaults, **values}

    def place(self, title: str = "Blue Bird", **values: Any) -> UUID:
        return self.insert(
            "places",
            **self.visible(
                **(
                    {
                        "uri": f"https://klaxon.example/places/{title}",
                        "title": title,
                        "source": "Good coffee",
                        "lat": 39.75,
                        "lon": -104.99,
                        "ele": 1609.0,
                    }
                    | values
                )
            ),
        )

    def media(self, scope: str = "post", mime: str = "image/jpeg", **values: Any) -> UUID:
        return self.insert(
            "media",
            origin="local",
            scope=scope,
            mime_type=mime,
            uri="https://klaxon.example/media/x",
            **values,
        )

    def post(self, **values: Any) -> UUID:
        return self.insert(
            "posts",
            **self.visible(
                **(
                    {
                        "uri": "https://klaxon.example/posts/x",
                        "context_uri": "tag:klaxon.example,2024:x",
                        "title": "A walk",
                        "source": "Long walk",
                        "published_at": datetime(2024, 3, 10, 18, 30, 0, 250_000),
                    }
                    | values
                )
            ),
        )

    def checkin(self, place_id: UUID, **values: Any) -> UUID:
        return self.insert(
            "checkins",
            **self.visible(
                **(
                    {
                        "uri": "https://klaxon.example/places/P/checkins/C",
                        "source": "Espresso",
                        "published_at": datetime(2024, 3, 10, 18, 30),
                        "checked_in_at": datetime(2024, 3, 10, 18, 15),
                        "place_id": place_id,
                    }
                    | values
                )
            ),
        )


@pytest.fixture
def schema() -> Iterator[tuple[str, psycopg.Connection[Any]]]:
    assert URL is not None
    name = f"klaxon_test_{secrets.token_hex(4)}"
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {name}")
        try:
            conn.execute(f"SET search_path TO {name}")
            conn.execute(SCHEMA_SQL)
            yield name, conn
        finally:
            conn.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def seed(schema: tuple[str, psycopg.Connection[Any]]) -> Seed:
    return Seed(schema[1])


@pytest.fixture
def db(schema: tuple[str, psycopg.Connection[Any]]) -> Iterator[KlaxonDb]:
    assert URL is not None
    conninfo = make_conninfo(URL, options=f"-c search_path={schema[0]}")
    with KlaxonDb.connect(conninfo, str(PROFILE)) as db:
        yield db


def test_connects_read_only(db: KlaxonDb) -> None:
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        db.conn.execute("CREATE TABLE written (id int)")


def test_keeps_options_the_connection_string_already_has(
    db: KlaxonDb, schema: tuple[str, psycopg.Connection[Any]]
) -> None:
    assert db.conn.execute("SHOW search_path").fetchone() == {"search_path": schema[0]}


def test_reads_a_place(seed: Seed, db: KlaxonDb) -> None:
    id = seed.place()

    assert db.get_place(id) == KlaxonPlace(
        id=id,
        uri="https://klaxon.example/places/Blue Bird",
        title="Blue Bird",
        source="Good coffee",
        lat=39.75,
        lon=-104.99,
        ele=1609.0,
    )


@pytest.mark.parametrize(
    "hidden",
    [
        {"origin": "remote"},
        {"status": "draft"},
        {"status": "deleted"},
        {"visibility": "unlisted"},
        {"visibility": "private"},
        {"profile_id": OTHER_PROFILE},
    ],
)
def test_only_reads_the_profiles_published_public_local_objects(
    seed: Seed, db: KlaxonDb, hidden: dict[str, Any]
) -> None:
    place = seed.place(**hidden)
    shown_place = seed.place("Shown")
    post = seed.post(**hidden)
    checkin = seed.checkin(shown_place, **hidden)

    assert db.get_place(place) is None
    assert db.get_post(post) is None
    assert db.get_checkin(checkin) is None
    assert db.list_ids("place") == [shown_place]
    assert db.list_ids("post") == []
    assert db.list_ids("checkin") == []


def test_returns_none_for_an_unknown_id(db: KlaxonDb) -> None:
    assert db.get_place(uuid4()) is None
    assert db.get_post(uuid4()) is None
    assert db.get_checkin(uuid4()) is None


def test_reads_a_checkin_with_its_place_and_photos_in_order(seed: Seed, db: KlaxonDb) -> None:
    place = seed.place(visibility="private")
    checkin = seed.checkin(place)
    first = seed.media("checkin", description="A cup")
    second = seed.media("checkin", mime="image/png")
    seed.insert("checkin_attachments", checkin_id=checkin, media_id=first, caption="Morning")
    seed.insert("checkin_attachments", checkin_id=checkin, media_id=second, caption=None)

    assert db.get_checkin(checkin) == KlaxonCheckin(
        id=checkin,
        uri="https://klaxon.example/places/P/checkins/C",
        source="Espresso",
        published_at=datetime(2024, 3, 10, 18, 30, tzinfo=UTC),
        checked_in_at=datetime(2024, 3, 10, 18, 15, tzinfo=UTC),
        place=db.get_place_any(place),
        attachments=(
            KlaxonAttachment(first, "checkin", "image/jpeg", "A cup", "Morning"),
            KlaxonAttachment(second, "checkin", "image/png", None, None),
        ),
    )


def test_reads_a_post_with_its_location_places_and_photos(seed: Seed, db: KlaxonDb) -> None:
    second_place = seed.place("Second")
    first_place = seed.place("First")
    post = seed.post(lat=42.88, lon=-8.54, ele=260.0, location="Santiago")
    seed.insert("post_places", post_id=post, place_id=first_place)
    seed.insert("post_places", post_id=post, place_id=second_place)
    photo = seed.media()
    seed.insert("post_attachments", post_id=post, media_id=photo, caption="")

    result = db.get_post(post)

    assert result == KlaxonPost(
        id=post,
        uri="https://klaxon.example/posts/x",
        title="A walk",
        source="Long walk",
        published_at=datetime(2024, 3, 10, 18, 30, 0, 250_000, tzinfo=UTC),
        lat=42.88,
        lon=-8.54,
        ele=260.0,
        location="Santiago",
        places=(db.get_place_any(first_place), db.get_place_any(second_place)),
        attachments=(KlaxonAttachment(photo, "post", "image/jpeg", None, ""),),
    )
    assert [p.title for p in result.places] == ["First", "Second"]


def test_leaves_out_replies_and_undated_posts(seed: Seed, db: KlaxonDb) -> None:
    reply = seed.post(in_reply_to_uri="https://klaxon.example/posts/y")
    undated = seed.post(published_at=None)
    place = seed.place()
    undated_checkin = seed.checkin(place, published_at=None)

    assert db.get_post(reply) is None
    assert db.get_post(undated) is None
    assert db.get_checkin(undated_checkin) is None
    assert db.list_ids("post") == []
    assert db.list_ids("checkin") == []


def test_lists_ids_newest_first(seed: Seed, db: KlaxonDb) -> None:
    older = seed.post(published_at=datetime(2023, 1, 1))
    newer = seed.post(published_at=datetime(2024, 1, 1))
    place_a = seed.place("A", published_at=datetime(2023, 1, 1))
    place_b = seed.place("B", published_at=datetime(2024, 1, 1))
    early = seed.checkin(place_a, published_at=datetime(2023, 6, 1))
    late = seed.checkin(place_a, published_at=datetime(2024, 6, 1))

    assert db.list_ids("post") == [newer, older]
    assert db.list_ids("place") == [place_b, place_a]
    assert db.list_ids("checkin") == [late, early]


def test_closes_its_connection(schema: tuple[str, psycopg.Connection[Any]]) -> None:
    assert URL is not None
    with KlaxonDb.connect(URL, str(PROFILE)) as db:
        pass

    assert db.conn.closed


def test_leaves_no_transaction_open_between_reads(seed: Seed, db: KlaxonDb) -> None:
    db.get_place(seed.place())

    assert db.conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_limits_private_place_data_to_fields_visible_on_the_checkin(
    seed: Seed, db: KlaxonDb
) -> None:
    private_place = seed.place(visibility="private", source="Private notes", ele=123.0)
    checkin = db.get_checkin(seed.checkin(private_place))

    assert checkin is not None
    assert checkin.place.title == "Blue Bird"
    assert (checkin.place.lat, checkin.place.lon) == (39.75, -104.99)
    assert checkin.place.source is None
    assert checkin.place.ele is None


def test_omits_nonpublic_links_from_a_public_post(seed: Seed, db: KlaxonDb) -> None:
    post = seed.post()
    private_place = seed.place(visibility="private", source="Private notes", ele=123.0)
    public_place = seed.place("Park")
    seed.insert("post_places", post_id=post, place_id=private_place)
    seed.insert("post_places", post_id=post, place_id=public_place)

    loaded = db.get_post(post)
    assert loaded is not None
    assert tuple(place.id for place in loaded.places) == (public_place,)
    assert loaded.omitted_places == (private_place,)
