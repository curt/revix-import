"""The mapping file: one CSV row per object sent, from its source URI to its Revix one."""

import csv
from dataclasses import astuple, dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class MappingRow:
    source: str
    kind: str
    source_uri: str | None
    revix_id: str
    revix_uri: str | None
    revix_url: str | None
    status: str


HEADER = tuple(field.name for field in fields(MappingRow))


class MappingWriter:
    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, row: MappingRow) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", newline="") as file:
            writer = csv.writer(file)
            if new:
                writer.writerow(HEADER)
            writer.writerow(astuple(row))  # csv writes None as an empty field
