"""Which Klaxon object the user named: a UUID, Klaxon's Base58 id, or a Klaxon URI.

Klaxon shows ids as the UUID's 128-bit number in Base58, without padding.
"""

from dataclasses import dataclass
from itertools import pairwise
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from revix_import.core.ids import decode_int, encode_int

type Kind = Literal["post", "checkin", "place"]

KINDS: dict[str, Kind] = {"posts": "post", "checkins": "checkin", "places": "place"}


class RefError(ValueError):
    """The text doesn't name a Klaxon object."""


@dataclass(frozen=True)
class Ref:
    kind: Kind | None
    uuid: UUID


def uuid_to_base58(uuid: UUID) -> str:
    return encode_int(uuid.int)


def base58_to_uuid(text: str) -> UUID:
    number = decode_int(text)
    if number >= 1 << 128:
        raise RefError(f"too long for a Klaxon id: {text}")
    return UUID(int=number)


def parse_ref(text: str) -> Ref:
    text = text.strip()
    if "/" in text:
        return parse_uri(text)
    try:
        return Ref(None, UUID(text))
    except ValueError:
        return Ref(None, parse_id(text))


def parse_uri(uri: str) -> Ref:
    """The last `/posts/:id`, `/checkins/:id`, or `/places/:id` in the path wins, so
    `/places/:place/checkins/:id` names the checkin."""
    segments = [segment for segment in urlsplit(uri).path.split("/") if segment]
    pairs = [
        (KINDS[segment], following) for segment, following in pairwise(segments) if segment in KINDS
    ]
    if not pairs:
        raise unreadable(uri)
    kind, id = pairs[-1]
    return Ref(kind, parse_id(id, uri))


def parse_id(id: str, text: str | None = None) -> UUID:
    try:
        return base58_to_uuid(id)
    except RefError:
        raise
    except ValueError as error:
        raise unreadable(text or id) from error


def unreadable(text: str) -> RefError:
    return RefError(f"not a Klaxon UUID, id, or URI: {text!r}")
