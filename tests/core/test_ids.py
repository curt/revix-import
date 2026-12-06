import json
from pathlib import Path

import pytest

from revix_import.core.ids import decode_int, encode_int, generate_id

VECTORS = json.loads((Path(__file__).parent.parent / "fixtures" / "id_vectors.json").read_text())


@pytest.mark.parametrize("vector", VECTORS["vectors"], ids=lambda v: repr(v["input"]))
def test_generate_id_matches_revix(vector: dict[str, str]) -> None:
    assert generate_id(vector["input"]) == vector["id"]


def test_generate_id_is_always_eleven_characters() -> None:
    assert {len(generate_id(f"source-{n}")) for n in range(500)} == {11}


def test_encodes_and_decodes_integers_in_bitcoin_base58() -> None:
    assert encode_int(0) == "1"
    assert encode_int(57) == "z"
    assert encode_int(58) == "21"
    assert encode_int(1024) == "Jf"
    assert encode_int(123_456_789) == "BukQL"
    assert decode_int("BukQL") == 123_456_789
    assert decode_int("1") == 0


def test_round_trips_a_uuid_sized_integer() -> None:
    n = 0x75D5AD05AF004EC3B271D4C45BAF5467

    assert encode_int(n) == "FYweZQaXBEXj9rtNdZdsRG"
    assert decode_int("FYweZQaXBEXj9rtNdZdsRG") == n


def test_leading_ones_are_zeros() -> None:
    assert decode_int("11Jf") == 1024


@pytest.mark.parametrize("bad", ["", "0", "O", "I", "l", "ab-c", "é"])
def test_refuses_characters_outside_the_alphabet(bad: str) -> None:
    with pytest.raises(ValueError, match="not Base58"):
        decode_int(bad)


def test_refuses_negative_numbers() -> None:
    with pytest.raises(ValueError, match="negative"):
        encode_int(-1)
