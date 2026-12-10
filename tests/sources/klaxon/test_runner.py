from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from revix_import.core.ids import generate_id
from revix_import.core.items import ImageItem
from revix_import.core.mapping import MappingRow
from revix_import.core.media import MediaError
from revix_import.core.payloads import CheckinPayload, ImagePayload, PlacePayload, PostPayload
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, Conflict, Result
from revix_import.core.runner import Runner, replacement_image_id
from revix_import.sources.klaxon.mapper import attachment_image_id, map_checkin
from revix_import.sources.klaxon.models import (
    KlaxonAttachment,
    KlaxonCheckin,
    KlaxonPlace,
    KlaxonPost,
)
from revix_import.sources.klaxon.refs import uuid_to_base58
from revix_import.sources.klaxon.runner import klaxon_runner

PLACE = KlaxonPlace(
    UUID("11111111-1111-4111-8111-111111111111"),
    "https://klaxon.example/places/P",
    "Blue Bird",
    None,
    39.75,
    -104.99,
    None,
)
OTHER_PLACE = KlaxonPlace(
    UUID("12121212-1212-4121-8121-121212121212"),
    "https://klaxon.example/places/Q",
    "Union Station",
    None,
    39.75,
    -105.0,
    None,
)
PHOTO = KlaxonAttachment(
    UUID("44444444-4444-4444-8444-444444444444"), "checkin", "image/jpeg", "A cup", None
)
HEIC = KlaxonAttachment(
    UUID("55555555-5555-4555-8555-555555555555"), "post", "image/heic", None, None
)
CHECKIN = KlaxonCheckin(
    UUID("33333333-3333-4333-8333-333333333333"),
    "https://klaxon.example/places/P/checkins/C",
    "Espresso",
    datetime(2024, 3, 10, 18, 30, tzinfo=UTC),
    datetime(2024, 3, 10, 18, 15, tzinfo=UTC),
    PLACE,
    (PHOTO,),
)
SECOND_CHECKIN = KlaxonCheckin(
    UUID("34343434-3434-4343-8343-343434343434"),
    "https://klaxon.example/places/P/checkins/D",
    None,
    datetime(2024, 4, 1, tzinfo=UTC),
    datetime(2024, 4, 1, tzinfo=UTC),
    PLACE,
)
POST = KlaxonPost(
    UUID("22222222-2222-4222-8222-222222222222"),
    "https://klaxon.example/posts/X",
    "A walk",
    "Long walk",
    datetime(2023, 7, 1, 2, tzinfo=UTC),
    lat=42.88,
    lon=-8.54,
    location="Santiago",
    places=(OTHER_PLACE,),
    attachments=(HEIC,),
)

PLACE_ID = generate_id(str(PLACE.id))
PHOTO_ID = attachment_image_id(PHOTO.media_id, PHOTO.caption)
CHECKIN_ID = generate_id(str(CHECKIN.id))


class FakeDb:
    def __init__(self, *objects: KlaxonPlace | KlaxonCheckin | KlaxonPost) -> None:
        self.objects = {obj.id: obj for obj in objects}

    def get_place(self, id: UUID) -> KlaxonPlace | None:
        obj = self.objects.get(id)
        return obj if isinstance(obj, KlaxonPlace) else None

    def get_checkin(self, id: UUID) -> KlaxonCheckin | None:
        obj = self.objects.get(id)
        return obj if isinstance(obj, KlaxonCheckin) else None

    def get_post(self, id: UUID) -> KlaxonPost | None:
        obj = self.objects.get(id)
        return obj if isinstance(obj, KlaxonPost) else None

    def list_ids(self, kind: str) -> list[UUID]:
        types = {"place": KlaxonPlace, "checkin": KlaxonCheckin, "post": KlaxonPost}
        return [id for id, obj in self.objects.items() if isinstance(obj, types[kind])]


class FakeMedia:
    def __init__(self, failing: set[str] | None = None) -> None:
        self.failing = failing or set()
        self.fetched: list[str] = []

    def fetch(self, image: ImageItem) -> bytes:
        self.fetched.append(image.key)
        if image.id in self.failing:
            raise MediaError(f"HTTP 403 for {image.key}")
        return b"bytes of " + image.id.encode()


class FakeClient:
    def __init__(self, errors: dict[str, Exception] | None = None, status: str = "created") -> None:
        self.errors = errors or {}
        self.status = status
        self.calls: list[tuple[str, str, bool]] = []
        self.sent: dict[str, object] = {}

    def respond(self, kind: str, id: str, overwrite: bool, payload: object) -> Result:
        self.calls.append((kind, id, overwrite))
        self.sent[id] = payload
        if id in self.errors:
            raise self.errors[id]
        uri = None if kind == "image" else f"https://revix.test/{kind}/{id}"
        return Result(self.status, id, uri, uri and f"{uri}/slug")  # type: ignore[arg-type]

    def put_place(self, id: str, place: PlacePayload, *, overwrite: bool = False) -> Result:
        return self.respond("place", id, overwrite, place)

    def put_image(self, id: str, image: ImagePayload, *, overwrite: bool = False) -> Result:
        return self.respond("image", id, overwrite, image)

    def put_entry(self, id: str, entry: object, *, overwrite: bool = False) -> Result:
        return self.respond("entry", id, overwrite, entry)


class FakeMapping:
    def __init__(self) -> None:
        self.rows: list[MappingRow] = []

    def write(self, row: MappingRow) -> None:
        self.rows.append(row)


def runner(
    db: FakeDb,
    client: FakeClient | None = None,
    media: FakeMedia | None = None,
    dry_run: bool = False,
) -> tuple[Runner[UUID], FakeClient, FakeMedia, FakeMapping, Report, list[str]]:
    client = client or FakeClient()
    media = media or FakeMedia()
    mapping = FakeMapping()
    report = Report()
    printed: list[str] = []
    run = klaxon_runner(
        db=db,
        media=media,
        client=None if dry_run else client,
        mapping=mapping,
        report=report,
        default_tz="America/Chicago",
        echo=printed.append,
    )
    return run, client, media, mapping, report, printed


def test_imports_a_checkin_place_then_photos_then_the_checkin() -> None:
    run, client, media, mapping, report, _ = runner(FakeDb(CHECKIN))

    assert run.one("checkin", CHECKIN.id, overwrite=False)

    assert client.calls == [
        ("place", PLACE_ID, False),
        ("image", PHOTO_ID, False),
        ("entry", CHECKIN_ID, False),
    ]
    assert media.fetched == [f"media/checkin/{uuid_to_base58(PHOTO.media_id)}/raw.jpg"]
    assert client.sent[PHOTO_ID] == ImagePayload(
        b"bytes of " + PHOTO_ID.encode(),
        f"{uuid_to_base58(PHOTO.media_id)}.jpg",
        "image/jpeg",
        alt="A cup",
    )
    assert report.summary() == "created: 3 (checkin 1, image 1, place 1)"
    assert mapping.rows == [
        MappingRow(
            "klaxon",
            "place",
            PLACE.uri,
            PLACE_ID,
            f"https://revix.test/place/{PLACE_ID}",
            f"https://revix.test/place/{PLACE_ID}/slug",
            "created",
        ),
        MappingRow("klaxon", "image", None, PHOTO_ID, None, None, "created"),
        MappingRow(
            "klaxon",
            "checkin",
            CHECKIN.uri,
            CHECKIN_ID,
            f"https://revix.test/entry/{CHECKIN_ID}",
            f"https://revix.test/entry/{CHECKIN_ID}/slug",
            "created",
        ),
    ]


def test_overwriting_an_entry_links_a_new_photo_version_and_keeps_its_place() -> None:
    run, client, *_ = runner(FakeDb(CHECKIN))

    assert run.one("checkin", CHECKIN.id, overwrite=True)

    [photo] = [id for kind, id, _ in client.calls if kind == "image"]
    item = map_checkin(CHECKIN, "America/Chicago").images[0]
    assert photo == replacement_image_id(
        "klaxon", CHECKIN_ID, item, b"bytes of " + PHOTO_ID.encode()
    )
    assert client.calls == [
        ("place", PLACE_ID, False),
        ("image", photo, False),
        ("entry", CHECKIN_ID, True),
    ]
    payload = client.sent[CHECKIN_ID]
    assert isinstance(payload, CheckinPayload)
    assert payload.image_ids == (photo,)


def test_overwrites_a_place_when_it_is_the_one_chosen() -> None:
    run, client, _, mapping, report, _ = runner(FakeDb(PLACE), FakeClient(status="overwritten"))

    assert run.one("place", PLACE.id, overwrite=True)

    assert client.calls == [("place", PLACE_ID, True)]
    assert mapping.rows[0].status == "overwritten"
    assert report.summary() == "overwritten: 1 (place 1)"


def test_a_post_sends_its_places_and_reports_photos_left_out() -> None:
    run, client, _, mapping, report, _ = runner(FakeDb(POST))

    assert run.one("post", POST.id, overwrite=False)

    inline_id = generate_id(str(POST.id))
    assert [call[:2] for call in client.calls] == [
        ("place", generate_id(str(OTHER_PLACE.id))),
        ("place", inline_id),
        ("entry", generate_id(str(POST.id))),
    ]
    assert [row.source_uri for row in mapping.rows] == [OTHER_PLACE.uri, None, POST.uri]
    assert report.summary() == (
        "created: 3 (place 2, post 1)\n"
        "left out:\n"
        f"  image {uuid_to_base58(HEIC.media_id)}: unsupported type image/heic"
    )


def test_reports_an_object_it_cant_find() -> None:
    run, client, _, mapping, report, _ = runner(FakeDb())

    assert not run.one("post", POST.id, overwrite=False)

    assert client.calls == []
    assert mapping.rows == []
    assert report.summary() == (
        f"failed:\n  post {uuid_to_base58(POST.id)}: not found, or not public"
    )


def test_a_failure_stops_the_object_and_names_the_part_that_failed() -> None:
    client = FakeClient(errors={PHOTO_ID: Conflict("conflict", 409)})
    run, client, _, mapping, report, _ = runner(FakeDb(CHECKIN), client)

    assert not run.one("checkin", CHECKIN.id, overwrite=False)

    assert [call[0] for call in client.calls] == ["place", "image"]
    assert [row.kind for row in mapping.rows] == ["place"]
    assert report.summary() == (
        "created: 1 (place 1)\n"
        "failed:\n"
        f"  checkin {uuid_to_base58(CHECKIN.id)}: image {PHOTO_ID}: conflict"
    )


def test_a_photo_it_cant_fetch_fails_the_object() -> None:
    run, client, _, _, report, _ = runner(FakeDb(CHECKIN), media=FakeMedia({PHOTO_ID}))

    assert not run.one("checkin", CHECKIN.id, overwrite=False)

    assert [call[0] for call in client.calls] == ["place"]
    assert f"image {PHOTO_ID}: HTTP 403 for media/checkin/" in report.summary()


def test_a_place_that_fails_stops_the_entry() -> None:
    client = FakeClient(errors={PLACE_ID: Conflict("conflict", 409)})
    run, client, _, _, report, _ = runner(FakeDb(CHECKIN), client)

    assert not run.one("checkin", CHECKIN.id, overwrite=False)

    assert client.calls == [("place", PLACE_ID, False)]
    assert f"checkin {uuid_to_base58(CHECKIN.id)}: place {PLACE_ID}: conflict" in report.summary()


def test_an_auth_error_ends_the_run() -> None:
    client = FakeClient(errors={PLACE_ID: AuthError("expired", 403)})
    run, *_ = runner(FakeDb(CHECKIN), client)

    with pytest.raises(AuthError):
        run.one("checkin", CHECKIN.id, overwrite=False)


def test_all_imports_every_object_and_sends_a_shared_place_once() -> None:
    run, client, _, mapping, report, _ = runner(FakeDb(CHECKIN, SECOND_CHECKIN))

    assert run.all("checkin")

    assert [call[:2] for call in client.calls] == [
        ("place", PLACE_ID),
        ("image", PHOTO_ID),
        ("entry", CHECKIN_ID),
        ("entry", generate_id(str(SECOND_CHECKIN.id))),
    ]
    assert len(mapping.rows) == 4
    assert report.summary() == "created: 4 (checkin 2, image 1, place 1)"


def test_all_keeps_going_after_a_failure_and_says_it_failed() -> None:
    client = FakeClient(errors={CHECKIN_ID: Conflict("conflict", 409)})
    run, client, _, _, report, _ = runner(FakeDb(CHECKIN, SECOND_CHECKIN), client)

    assert not run.all("checkin")

    assert client.calls[-1][1] == generate_id(str(SECOND_CHECKIN.id))
    assert report.failed


def test_a_failed_shared_dependency_is_retried_for_the_next_entry() -> None:
    class FlakyMedia(FakeMedia):
        def fetch(self, image: ImageItem) -> bytes:
            if not self.fetched:
                self.fetched.append(image.key)
                raise MediaError("temporary failure")
            return super().fetch(image)

    second = replace(SECOND_CHECKIN, attachments=(PHOTO,))
    run, client, media, _, report, _ = runner(FakeDb(CHECKIN, second), media=FlakyMedia())

    assert not run.all("checkin")
    assert len(media.fetched) == 2
    assert [kind for kind, _, _ in client.calls] == ["place", "image", "entry"]
    assert "temporary failure" in report.summary()


def test_all_never_overwrites() -> None:
    run, client, *_ = runner(FakeDb(CHECKIN))

    run.all("checkin")

    assert all(overwrite is False for _, _, overwrite in client.calls)


def test_a_dry_run_prints_what_it_would_send_and_sends_nothing() -> None:
    run, client, media, mapping, report, printed = runner(FakeDb(CHECKIN), dry_run=True)

    assert run.one("checkin", CHECKIN.id, overwrite=True)

    assert client.calls == []
    assert len(media.fetched) == 1
    assert mapping.rows == []
    assert report.summary() == "Nothing imported."
    text = "\n".join(printed)
    assert f"PUT /places/{PLACE_ID}\n" in text
    assert '"name": "Blue Bird"' in text
    key = f"media/checkin/{uuid_to_base58(PHOTO.media_id)}/raw.jpg"
    image_line = f'{{"file": "{key}", "alt": "A cup", "caption": null}}'
    image_request = next(line for line in printed if line.startswith("PUT /images/"))
    image_path, body = image_request.split("\n", 1)
    photo = image_path.rsplit("/", 1)[1]
    assert photo != PHOTO_ID
    assert "?" not in photo
    assert body == image_line
    assert f'"image_ids": ["{photo}"]' in text
    assert f"PUT /entries/{CHECKIN_ID}?overwrite=true\n" in text
    assert '"place_id": "' + PLACE_ID + '"' in text
    assert f"PUT /places/{PLACE_ID}?overwrite" not in text


def test_writes_mapping_rows_to_a_real_file(tmp_path: Path) -> None:
    from revix_import.core.mapping import MappingWriter

    path = tmp_path / "mapping.csv"
    run = klaxon_runner(
        db=FakeDb(PLACE),
        media=FakeMedia(),
        client=FakeClient(),
        mapping=MappingWriter(path),
        report=Report(),
        default_tz="UTC",
        echo=lambda _: None,
    )

    run.one("place", PLACE.id, overwrite=False)

    assert PLACE_ID in path.read_text()


def test_sends_each_payload_as_mapped() -> None:
    from revix_import.sources.klaxon.mapper import map_checkin

    run, client, *_ = runner(FakeDb(CHECKIN))

    run.one("checkin", CHECKIN.id, overwrite=False)

    item = map_checkin(CHECKIN, "America/Chicago")
    assert client.sent[PLACE_ID] == item.places[0].payload
    assert client.sent[CHECKIN_ID] == item.payload


def test_overwriting_a_post_overwrites_the_post() -> None:
    run, client, *_ = runner(FakeDb(POST))

    run.one("post", POST.id, overwrite=True)

    assert client.calls[-1] == ("entry", generate_id(str(POST.id)), True)


def test_the_default_zone_reaches_both_kinds_of_entry() -> None:
    nowhere = replace(PLACE, lat=91.0)
    unplaced = replace(POST, lat=None, lon=None, places=())
    run, client, *_ = runner(FakeDb(replace(CHECKIN, place=nowhere), unplaced))

    run.one("checkin", CHECKIN.id, overwrite=False)
    run.one("post", POST.id, overwrite=False)

    assert client.sent[CHECKIN_ID].published_tz == "America/Chicago"  # type: ignore[attr-defined]
    assert client.sent[generate_id(str(POST.id))].published_tz == "America/Chicago"  # type: ignore[attr-defined]


def test_a_dry_run_of_a_chosen_place_shows_the_overwrite_and_keeps_accents() -> None:
    run, *_, printed = runner(FakeDb(replace(PLACE, title="Café")), dry_run=True)

    run.one("place", PLACE.id, overwrite=True)

    assert printed[0].startswith(f"PUT /places/{PLACE_ID}?overwrite=true\n")
    assert '"name": "Café"' in printed[0]


@pytest.mark.parametrize("kind", ["places", "photos"])
@pytest.mark.parametrize("dry_run", [True, False])
def test_refuses_oversized_entries_before_processing_dependencies(kind: str, dry_run: bool) -> None:
    places = tuple(replace(PLACE, id=UUID(int=i)) for i in range(1, 66))
    photos = tuple(replace(PHOTO, media_id=UUID(int=i)) for i in range(1, 66))
    post = replace(
        POST,
        lat=None,
        lon=None,
        places=places if kind == "places" else (),
        attachments=photos if kind == "photos" else (),
    )
    run, client, media, _, report, printed = runner(FakeDb(post), dry_run=dry_run)

    assert not run.one("post", post.id, overwrite=False)
    assert f"at most 64 {kind}" in report.summary()
    assert client.calls == []
    assert media.fetched == []
    assert printed == []


def test_deduplicates_references_in_order_before_applying_the_limit() -> None:
    post = replace(
        POST, lat=None, lon=None, places=(PLACE, OTHER_PLACE) * 33, attachments=(PHOTO,) * 65
    )
    run, client, *_ = runner(FakeDb(post))

    assert run.one("post", post.id, overwrite=False)
    payload = client.sent[generate_id(str(post.id))]
    assert isinstance(payload, PostPayload)
    assert payload.place_ids == (PLACE_ID, generate_id(str(OTHER_PLACE.id)))
    assert payload.image_ids == (PHOTO_ID,)


def test_reports_places_omitted_from_a_public_post() -> None:
    post = replace(POST, omitted_places=(PLACE.id,))
    run, client, _, _, report, _ = runner(FakeDb(post))

    assert run.one("post", post.id, overwrite=False)
    assert ("place", PLACE_ID, False) not in client.calls
    assert f"place {uuid_to_base58(PLACE.id)}: not an importable public place" in report.summary()


def test_shared_media_keeps_different_attachment_captions() -> None:
    first = replace(CHECKIN, attachments=(replace(PHOTO, caption="Morning"),))
    second = replace(SECOND_CHECKIN, attachments=(replace(PHOTO, caption="Evening"),))
    run, client, *_ = runner(FakeDb(first, second))

    assert run.all("checkin")
    uploaded = [client.sent[id] for kind, id, _ in client.calls if kind == "image"]
    assert [image.caption for image in uploaded if isinstance(image, ImagePayload)] == [
        "Morning",
        "Evening",
    ]


def test_rejected_entry_overwrite_leaves_its_existing_shared_image_untouched() -> None:
    client = FakeClient(errors={CHECKIN_ID: Conflict("tombstoned", 409)})
    previous = ImagePayload(b"existing photo", "old.jpg", "image/jpeg")
    client.sent[PHOTO_ID] = previous
    run, client, _, _, report, _ = runner(FakeDb(CHECKIN), client)

    assert not run.one("checkin", CHECKIN.id, overwrite=True)
    assert client.sent[PHOTO_ID] == previous
    [replacement] = [call for call in client.calls if call[0] == "image"]
    assert replacement[1] != PHOTO_ID
    assert replacement[2] is False
    assert "tombstoned" in report.summary()


def test_replacement_ids_are_stable_for_retries_and_change_with_the_photo_bytes() -> None:
    class SourcePhoto(FakeMedia):
        def __init__(self, content: bytes) -> None:
            super().__init__()
            self.content = content

        def fetch(self, image: ImageItem) -> bytes:
            self.fetched.append(image.key)
            return self.content

    def import_photo(content: bytes) -> str:
        run, client, *_ = runner(FakeDb(CHECKIN), media=SourcePhoto(content))
        assert run.one("checkin", CHECKIN.id, overwrite=True)
        [photo] = [id for kind, id, _ in client.calls if kind == "image"]
        return photo

    first = import_photo(b"first")
    assert import_photo(b"first") == first
    assert import_photo(b"changed") != first


def test_replacement_photo_ids_are_pinned() -> None:
    # Ids are a contract: changing these breaks re-runs of earlier overwrites.
    photo = ImageItem(
        "PHoTo111111", "media/checkin/K/raw.jpg", "K.jpg", "image/jpeg", "A cup", "Café"
    )
    bare = ImageItem("PHoTo111111", "k", "K.png", "image/png", None, None)

    assert replacement_image_id("klaxon", "CHECK111111", photo, b"bytes") == "8y3ynrcfuP6"
    assert replacement_image_id("klaxon", "CHECK111111", bare, b"") == "KLVBxKJwnXT"
