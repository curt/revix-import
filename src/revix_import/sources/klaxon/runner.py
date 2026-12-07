"""Imports one Klaxon object, or all of a kind: its places, then its photos, then itself."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol
from uuid import UUID

from revix_import.core.mapping import MappingRow
from revix_import.core.payloads import EntryPayload, ImagePayload, PlacePayload, PostPayload
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, Result, RevixError
from revix_import.sources.klaxon.mapper import (
    EntryItem,
    ImageItem,
    PlaceItem,
    map_checkin,
    map_place,
    map_post,
)
from revix_import.sources.klaxon.media import MediaError
from revix_import.sources.klaxon.models import KlaxonCheckin, KlaxonPlace, KlaxonPost
from revix_import.sources.klaxon.refs import Kind, uuid_to_base58

SOURCE = "klaxon"
MAX_REFERENCES = 64


class Source(Protocol):
    def get_place(self, id: UUID) -> KlaxonPlace | None: ...
    def get_checkin(self, id: UUID) -> KlaxonCheckin | None: ...
    def get_post(self, id: UUID) -> KlaxonPost | None: ...
    def list_ids(self, kind: Kind) -> list[UUID]: ...


class Media(Protocol):
    def fetch(self, image: ImageItem) -> bytes: ...


class Client(Protocol):
    def put_place(self, id: str, place: PlacePayload, *, overwrite: bool = False) -> Result: ...
    def put_image(self, id: str, image: ImagePayload, *, overwrite: bool = False) -> Result: ...
    def put_entry(self, id: str, entry: EntryPayload, *, overwrite: bool = False) -> Result: ...


class Mapping(Protocol):
    def write(self, row: MappingRow) -> None: ...


class PartFailed(Exception):
    """One of an object's parts couldn't be sent; the message names the part."""


@dataclass
class Runner:
    """Without a client, it's a dry run: it prints what it would send and sends nothing.

    A place or photo is sent once per run, however many objects share it. Only the
    chosen object is overwritten, along with its photos; never the places it links."""

    db: Source
    media: Media
    client: Client | None
    mapping: Mapping
    report: Report
    default_tz: str
    echo: Callable[[str], None]
    sent: set[tuple[str, str]] = field(default_factory=set)
    previewed: set[tuple[str, str]] = field(default_factory=set)

    def all(self, kind: Kind) -> bool:
        results = [self.one(kind, id, overwrite=False) for id in self.db.list_ids(kind)]
        return all(results)

    def one(self, kind: Kind, id: UUID, *, overwrite: bool) -> bool:
        ref = uuid_to_base58(id)
        try:
            self.send(kind, id, overwrite)
        except AuthError:
            raise
        except (PartFailed, LookupError) as error:
            self.report.failed_on(kind, ref, str(error))
            return False
        return True

    def send(self, kind: Kind, id: UUID, overwrite: bool) -> None:
        match kind:
            case "place":
                self.send_place(map_place(found(self.db.get_place(id))), overwrite)
            case "checkin":
                self.send_entry(
                    map_checkin(found(self.db.get_checkin(id)), self.default_tz), overwrite
                )
            case _:  # "post"
                self.send_entry(map_post(found(self.db.get_post(id)), self.default_tz), overwrite)

    def send_entry(self, item: EntryItem, overwrite: bool) -> None:
        payload = checked_references(item.payload)
        for place_id in item.omitted_places:
            self.report.left_out(
                "place", uuid_to_base58(place_id), "not an importable public place"
            )
        for ref, reason in item.left_out:
            self.report.left_out("image", ref, reason)
        for place in item.places:
            self.send_place(place, overwrite=False)
        for image in item.images:
            self.send_image(image, overwrite)
        self.put(
            item.kind,
            item.id,
            item.source_uri,
            overwrite,
            f"/entries/{item.id}",
            payload.to_json(),
            lambda client: client.put_entry(item.id, payload, overwrite=overwrite),
        )

    def send_place(self, item: PlaceItem, overwrite: bool) -> None:
        self.put(
            "place",
            item.id,
            item.source_uri,
            overwrite,
            f"/places/{item.id}",
            item.payload.to_json(),
            lambda client: client.put_place(item.id, item.payload, overwrite=overwrite),
        )

    def send_image(self, item: ImageItem, overwrite: bool) -> None:
        preview = {"file": item.key, "alt": item.alt, "caption": item.caption}

        def upload(client: Client) -> Result:
            try:
                data = self.media.fetch(item)
            except MediaError as error:
                raise PartFailed(f"image {item.id}: {error}") from error
            return client.put_image(item.id, item.payload(data), overwrite=overwrite)

        self.put("image", item.id, None, overwrite, f"/images/{item.id}", preview, upload)

    def put(
        self,
        kind: str,
        id: str,
        source_uri: str | None,
        overwrite: bool,
        path: str,
        preview: dict[str, Any],
        send: Callable[[Client], Result],
    ) -> None:
        # Ids are unique per table: a post's inline place shares the post's id.
        table = path.split("/")[1]
        key = (table, id)
        if self.client is None:
            if key in self.previewed:
                return
            self.previewed.add(key)
            query = "?overwrite=true" if overwrite else ""
            self.echo(f"PUT {path}{query}\n{json.dumps(preview, ensure_ascii=False)}")
            return
        if key in self.sent:
            return
        try:
            result = send(self.client)
        except AuthError:
            raise
        except RevixError as error:
            raise PartFailed(f"{kind} {id}: {error}") from error
        self.sent.add(key)
        self.mapping.write(
            MappingRow(SOURCE, kind, source_uri, id, result.uri, result.url, result.status)
        )
        self.report.sent(kind, result.status)


def checked_references(payload: EntryPayload) -> EntryPayload:
    image_ids = checked_ids(payload.image_ids, "photos")
    if isinstance(payload, PostPayload):
        return replace(
            payload, image_ids=image_ids, place_ids=checked_ids(payload.place_ids, "places")
        )
    return replace(payload, image_ids=image_ids)


def checked_ids(ids: tuple[str, ...], kind: str) -> tuple[str, ...]:
    unique = tuple(dict.fromkeys(ids))
    if len(unique) > MAX_REFERENCES:
        raise PartFailed(f"Revix accepts at most {MAX_REFERENCES} {kind} per entry")
    return unique


def found[T](row: T | None) -> T:
    if row is None:
        raise LookupError("not found, or not public")
    return row
