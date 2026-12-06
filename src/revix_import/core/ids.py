"""Base58 (Bitcoin alphabet) and the deterministic ids Revix gives imported objects."""

import hashlib

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
INDEX = {char: index for index, char in enumerate(ALPHABET)}
ID_LENGTH = 11


def encode_int(number: int) -> str:
    if number < 0:
        raise ValueError(f"can't encode a negative number: {number}")
    digits = []
    while True:
        number, digit = divmod(number, 58)
        digits.append(ALPHABET[digit])
        if number == 0:
            return "".join(reversed(digits))


def decode_int(text: str) -> int:
    if not text or any(char not in INDEX for char in text):
        raise ValueError(f"not Base58: {text!r}")
    number = 0
    for char in text:
        number = number * 58 + INDEX[char]
    return number


def generate_id(source_id: str) -> str:
    """Revix's id for an object imported from `source_id`: the first 8 bytes of the
    SHA-256 of its UTF-8 text, in Base58, left-padded with "1" to 11 characters."""
    digest = hashlib.sha256(source_id.encode()).digest()
    return encode_int(int.from_bytes(digest[:8])).rjust(ID_LENGTH, ALPHABET[0])
