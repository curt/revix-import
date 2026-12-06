import csv
from pathlib import Path

from revix_import.core.mapping import HEADER, MappingRow, MappingWriter

ROW = MappingRow(
    source="klaxon",
    kind="post",
    source_uri="https://klaxon.example/posts/9tSm",
    revix_id="PoST1111111",
    revix_uri="https://revix.example/posts/PoST1111111",
    revix_url="https://revix.example/posts/PoST1111111/2023/06/30/a-walk",
    status="created",
)


def read(path: Path) -> list[list[str]]:
    with path.open(newline="") as file:
        return list(csv.reader(file))


def test_writes_the_header_once_then_appends(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"

    MappingWriter(path).write(ROW)
    MappingWriter(path).write(
        MappingRow("klaxon", "image", None, "PHoTo111111", None, None, "skipped")
    )

    assert read(path) == [
        list(HEADER),
        ["klaxon", "post", ROW.source_uri, "PoST1111111", ROW.revix_uri, ROW.revix_url, "created"],
        ["klaxon", "image", "", "PHoTo111111", "", "", "skipped"],
    ]


def test_adds_a_header_to_an_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.touch()

    MappingWriter(path).write(ROW)

    assert read(path)[0] == list(HEADER)
    assert len(read(path)) == 2


def test_header_names_each_column() -> None:
    assert HEADER == (
        "source",
        "kind",
        "source_uri",
        "revix_id",
        "revix_uri",
        "revix_url",
        "status",
    )


def test_quotes_values_that_need_it(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"

    MappingWriter(path).write(MappingRow("klaxon", "place", 'a,"b"', "X", None, None, "created"))

    assert read(path)[1][2] == 'a,"b"'


def test_creates_missing_folders(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "today" / "mapping.csv"

    MappingWriter(path).write(ROW)

    assert path.exists()
