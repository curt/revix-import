from dataclasses import replace
from datetime import UTC, datetime

from revix_import.core.items import EntryItem, ImageItem, PlaceItem
from revix_import.core.mapping import MappingRow
from revix_import.core.payloads import EntryPayload, ImagePayload, PlacePayload, PostPayload
from revix_import.core.report import Report
from revix_import.core.revix_client import Result
from revix_import.core.runner import Runner

POST = EntryItem(
    kind="post",
    id="PoST1111111",
    source_uri="https://blog.example/2021/02/07/a-walk/",
    places=(),
    images=(),
    left_out=(),
    payload=PostPayload("A walk", "Text", datetime(2021, 2, 7, tzinfo=UTC), "UTC"),
    notes=(("gpx", "https://blog.example/track.gpx", "GPX track"),),
)


class OneItemSource:
    name = "test"

    def item(self, kind: str, ref: int) -> PlaceItem | EntryItem:
        if ref != 1:
            raise LookupError("not found")
        return POST

    def refs(self, kind: str) -> list[int]:
        return [1]

    def label(self, ref: int) -> str:
        return f"#{ref}"


class Client:
    def put_place(self, id: str, place: PlacePayload, *, overwrite: bool = False) -> Result:
        raise AssertionError("no places")

    def put_image(self, id: str, image: ImagePayload, *, overwrite: bool = False) -> Result:
        raise AssertionError("no images")

    def put_entry(self, id: str, entry: EntryPayload, *, overwrite: bool = False) -> Result:
        return Result("created", id, f"https://revix.test/posts/{id}", None)


class Rows:
    def __init__(self) -> None:
        self.rows: list[MappingRow] = []

    def write(self, row: MappingRow) -> None:
        self.rows.append(row)


class NoMedia:
    def fetch(self, image: object) -> bytes:
        raise AssertionError("no media")


def runner(report: Report, rows: Rows) -> Runner[int]:
    return Runner(OneItemSource(), NoMedia(), Client(), rows, report, lambda _: None)


def test_reports_an_entrys_notes_and_names_the_source_in_the_mapping() -> None:
    report, rows = Report(), Rows()

    assert runner(report, rows).all("post")

    assert report.summary() == (
        "created: 1 (post 1)\nleft out:\n  gpx https://blog.example/track.gpx: GPX track"
    )
    assert [(row.source, row.source_uri) for row in rows.rows] == [
        ("test", "https://blog.example/2021/02/07/a-walk/")
    ]


def test_labels_a_missing_object_by_the_sources_label() -> None:
    report = Report()

    assert not runner(report, Rows()).one("post", 2, overwrite=False)

    assert report.summary() == "failed:\n  post #2: not found"


class Recorder(Client):
    def __init__(self) -> None:
        self.entries: list[EntryPayload] = []
        self.images: list[str] = []

    def put_image(self, id: str, image: ImagePayload, *, overwrite: bool = False) -> Result:
        self.images.append(id)
        return Result("created", id, None, None)

    def put_entry(self, id: str, entry: EntryPayload, *, overwrite: bool = False) -> Result:
        self.entries.append(entry)
        return Result("overwritten", id, f"https://revix.test/posts/{id}", None)


class Bytes:
    def fetch(self, image: ImageItem) -> bytes:
        return image.id.encode()


def test_an_overwrite_points_inline_photos_at_their_new_versions() -> None:
    photo = ImageItem("PHoTo111111", "a.jpg", "a.jpg", "image/jpeg", None, None)
    other = ImageItem("PHoTo222222", "b.jpg", "b.jpg", "image/jpeg", None, None)
    content = (
        "Intro\n\n![x](attachment:PHoTo111111)\n\n"
        "![](attachment:PHoTo222222)\n\nattachment:PHoTo111111 in prose\n\n"
        "![](attachment:NoTSeNT1111)"
    )
    post = replace(
        POST,
        images=(photo, other),
        payload=replace(POST.payload, content=content, image_ids=(photo.id, other.id)),
    )

    class Source(OneItemSource):
        def item(self, kind: str, ref: int) -> PlaceItem | EntryItem:
            return post

    client = Recorder()
    run = Runner(Source(), Bytes(), client, Rows(), Report(), lambda _: None)

    assert run.one("post", 1, overwrite=True)

    new_photo, new_other = client.images
    assert {new_photo, new_other}.isdisjoint({photo.id, other.id})
    [sent] = client.entries
    assert isinstance(sent, PostPayload)
    assert sent.image_ids == (new_photo, new_other)
    assert sent.content == (
        f"Intro\n\n![x](attachment:{new_photo})\n\n"
        f"![](attachment:{new_other})\n\nattachment:PHoTo111111 in prose\n\n"
        "![](attachment:NoTSeNT1111)"
    )
