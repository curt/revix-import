from uuid import UUID

import pytest

from revix_import.sources.klaxon.refs import (
    Kind,
    Ref,
    RefError,
    base58_to_uuid,
    parse_ref,
    uuid_to_base58,
)

KNOWN = UUID("75d5ad05-af00-4ec3-b271-d4c45baf5467")
KNOWN_B58 = "FYweZQaXBEXj9rtNdZdsRG"


def test_converts_between_uuid_and_klaxon_base58() -> None:
    assert uuid_to_base58(KNOWN) == KNOWN_B58
    assert base58_to_uuid(KNOWN_B58) == KNOWN


def test_small_uuids_have_short_ids_and_still_round_trip() -> None:
    small = UUID(int=1024)

    assert uuid_to_base58(small) == "Jf"
    assert base58_to_uuid("Jf") == small
    assert uuid_to_base58(UUID(int=0)) == "1"


def test_refuses_base58_too_big_for_a_uuid() -> None:
    with pytest.raises(RefError, match="too long for a Klaxon id"):
        base58_to_uuid("z" * 23)


@pytest.mark.parametrize("text", [str(KNOWN), str(KNOWN).upper(), f"  {KNOWN}\n", KNOWN.hex])
def test_parses_a_uuid(text: str) -> None:
    assert parse_ref(text) == Ref(None, KNOWN)


def test_parses_a_base58_id() -> None:
    assert parse_ref(KNOWN_B58) == Ref(None, KNOWN)


@pytest.mark.parametrize(
    ("uri", "kind"),
    [
        (f"https://klaxon.example/posts/{KNOWN_B58}", "post"),
        (f"https://klaxon.example/posts/{KNOWN_B58}/", "post"),
        (f"https://klaxon.example/posts/{KNOWN_B58}/a-walk?x=1#top", "post"),
        (f"https://klaxon.example/places/{KNOWN_B58}", "place"),
        (f"https://klaxon.example/places/XHw/checkins/{KNOWN_B58}", "checkin"),
        (f"http://klaxon.example/checkins/{KNOWN_B58}", "checkin"),
    ],
)
def test_parses_a_klaxon_uri(uri: str, kind: Kind) -> None:
    assert parse_ref(uri) == Ref(kind, KNOWN)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "not an id!",
        "https://klaxon.example/",
        "https://klaxon.example/profiles/abc",
        "https://klaxon.example/posts",
        "https://klaxon.example/posts/0OIl",
    ],
)
def test_refuses_what_it_cant_read(text: str) -> None:
    with pytest.raises(RefError, match="not a Klaxon UUID, id, or URI"):
        parse_ref(text)


def test_ref_error_is_a_value_error() -> None:
    assert issubclass(RefError, ValueError)


@pytest.mark.parametrize("text", ["z" * 23, f"https://klaxon.example/posts/{'z' * 23}"])
def test_says_when_an_id_is_too_long(text: str) -> None:
    with pytest.raises(RefError, match="too long for a Klaxon id"):
        parse_ref(text)


def test_the_largest_uuid_is_the_limit() -> None:
    from revix_import.core.ids import encode_int

    largest = encode_int((1 << 128) - 1)
    assert base58_to_uuid(largest) == UUID(int=(1 << 128) - 1)

    with pytest.raises(RefError):
        base58_to_uuid(encode_int(1 << 128))


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("https://klaxon.example/", "https://klaxon.example/"),
        ("https://klaxon.example/posts/0OIl", "https://klaxon.example/posts/0OIl"),
        ("0OIl", "0OIl"),
    ],
)
def test_the_error_names_what_it_couldnt_read(text: str, named: str) -> None:
    with pytest.raises(RefError) as raised:
        parse_ref(text)

    assert str(raised.value) == f"not a Klaxon UUID, id, or URI: {named!r}"
