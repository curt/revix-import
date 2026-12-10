"""Imports one object of a source, or all of a kind: its places, then its photos, then itself."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import Any, Protocol

from revix_import.core.ids import generate_id
from revix_import.core.items import EntryItem, ImageItem, PlaceItem
from revix_import.core.mapping import MappingRow
from revix_import.core.media import MediaError
from revix_import.core.payloads import EntryPayload, ImagePayload, PlacePayload, PostPayload
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, Result, RevixError

MAX_REFERENCES = 64
INLINE_PHOTO = re.compile(r"\]\(attachment:([1-9A-HJ-NP-Za-km-z]{11})\)")


class Source[Ref](Protocol):
    """Where objects come from. `name` goes in the mapping file and into derived ids."""

    @property
    def name(self) -> str: ...

    def item(self, kind: str, ref: Ref) -> PlaceItem | EntryItem:
        """The mapped object; raises `LookupError` if it isn't there or can't be imported."""
        ...

    def refs(self, kind: str) -> list[Ref]: ...

    def label(self, ref: Ref) -> str:
        """How the report names `ref`."""
        ...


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
class Runner[Ref]:
    """Without a client, it's a dry run: it prints what it would send and sends nothing.

    A place or photo is sent once per run, however many objects share it.
    Entry overwrites stage new photo versions before switching their links."""

    source: Source[Ref]
    media: Media
    client: Client | None
    mapping: Mapping
    report: Report
    echo: Callable[[str], None]
    sent: set[tuple[str, str]] = field(default_factory=set)
    previewed: set[tuple[str, str]] = field(default_factory=set)

    def all(self, kind: str) -> bool:
        results = [self.one(kind, ref, overwrite=False) for ref in self.source.refs(kind)]
        return all(results)

    def one(self, kind: str, ref: Ref, *, overwrite: bool) -> bool:
        try:
            self.send(self.source.item(kind, ref), overwrite)
        except AuthError:
            raise
        except (PartFailed, LookupError) as error:
            self.report.failed_on(kind, self.source.label(ref), str(error))
            return False
        return True

    def send(self, item: PlaceItem | EntryItem, overwrite: bool) -> None:
        if isinstance(item, PlaceItem):
            self.send_place(item, overwrite)
        else:
            self.send_entry(item, overwrite)

    def send_entry(self, item: EntryItem, overwrite: bool) -> None:
        payload = checked_references(item.payload)
        for place_ref in item.omitted_places:
            self.report.left_out("place", place_ref, "not an importable public place")
        for ref, reason in item.left_out:
            self.report.left_out("image", ref, reason)
        for kind, ref, reason in item.notes:
            self.report.left_out(kind, ref, reason)
        for place in item.places:
            self.send_place(place, overwrite=False)
        images = {image.id: image for image in item.images}
        replacement_for = item.id if overwrite else None
        sent_ids = {id: self.send_image(images[id], replacement_for) for id in payload.image_ids}
        payload = replace(
            payload,
            image_ids=tuple(sent_ids.values()),
            content=repoint_inline_photos(payload.content, sent_ids),
        )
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

    def send_image(self, item: ImageItem, replacement_for: str | None) -> str:
        data = None
        if replacement_for is not None:
            data = self.fetch_image(item)
            item = replace(
                item, id=replacement_image_id(self.source.name, replacement_for, item, data)
            )

        preview = {"file": item.key, "alt": item.alt, "caption": item.caption}

        def upload(client: Client) -> Result:
            content = self.fetch_image(item) if data is None else data
            return client.put_image(item.id, item.payload(content), overwrite=False)

        self.put("image", item.id, None, False, f"/images/{item.id}", preview, upload)
        return item.id

    def fetch_image(self, item: ImageItem) -> bytes:
        try:
            return self.media.fetch(item)
        except MediaError as error:
            raise PartFailed(f"image {item.id}: {error}") from error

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
            MappingRow(
                self.source.name, kind, source_uri, id, result.uri, result.url, result.status
            )
        )
        self.report.sent(kind, result.status)


def replacement_image_id(source: str, entry_id: str, image: ImageItem, data: bytes) -> str:
    fields = [entry_id, image.id, image.filename, image.content_type, image.alt, image.caption]
    revision = json.dumps([*fields, sha256(data).hexdigest()], ensure_ascii=False)
    return generate_id(f"{source}:image:replacement:{revision}")


def repoint_inline_photos(content: str | None, ids: dict[str, str]) -> str | None:
    """Points `![…](attachment:<id>)` photos at the ids they were sent under."""
    if content is None:
        return None
    return INLINE_PHOTO.sub(lambda m: f"](attachment:{ids.get(m[1], m[1])})", content)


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
