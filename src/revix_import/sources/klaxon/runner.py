"""Klaxon as a source for the core runner: its rows, mapped, by UUID."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from revix_import.core.items import EntryItem, PlaceItem
from revix_import.core.report import Report
from revix_import.core.runner import Client, Mapping, Media, Runner
from revix_import.sources.klaxon.mapper import map_checkin, map_place, map_post
from revix_import.sources.klaxon.models import KlaxonCheckin, KlaxonPlace, KlaxonPost
from revix_import.sources.klaxon.refs import Kind, uuid_to_base58


class Db(Protocol):
    def get_place(self, id: UUID) -> KlaxonPlace | None: ...
    def get_checkin(self, id: UUID) -> KlaxonCheckin | None: ...
    def get_post(self, id: UUID) -> KlaxonPost | None: ...
    def list_ids(self, kind: Kind) -> list[UUID]: ...


@dataclass(frozen=True)
class KlaxonSource:
    db: Db
    default_tz: str
    name: str = "klaxon"

    def item(self, kind: str, ref: UUID) -> PlaceItem | EntryItem:
        match kind:
            case "place":
                return map_place(found(self.db.get_place(ref)))
            case "checkin":
                return map_checkin(found(self.db.get_checkin(ref)), self.default_tz)
            case _:  # "post"
                return map_post(found(self.db.get_post(ref)), self.default_tz)

    def refs(self, kind: str) -> list[UUID]:
        return self.db.list_ids(kind)  # type: ignore[arg-type]

    def label(self, ref: UUID) -> str:
        return uuid_to_base58(ref)


def klaxon_runner(
    *,
    db: Db,
    media: Media,
    client: Client | None,
    mapping: Mapping,
    report: Report,
    default_tz: str,
    echo: Callable[[str], None],
) -> Runner[UUID]:
    return Runner(
        source=KlaxonSource(db, default_tz),
        media=media,
        client=client,
        mapping=mapping,
        report=report,
        echo=echo,
    )


def found[T](row: T | None) -> T:
    if row is None:
        raise LookupError("not found, or not public")
    return row
