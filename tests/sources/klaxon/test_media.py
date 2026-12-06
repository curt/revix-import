import httpx
import pytest
import respx

from revix_import.sources.klaxon.mapper import ImageItem
from revix_import.sources.klaxon.media import MediaError, MediaFetcher

BASE = "https://media.test/bucket"
IMAGE = ImageItem("PHoTo111111", "media/post/Abc/raw.jpg", "Abc.jpg", "image/jpeg", None, None)
URL = f"{BASE}/media/post/Abc/raw.jpg"


@respx.mock
def test_fetches_the_raw_file() -> None:
    respx.get(URL).respond(200, content=b"\xff\xd8\xff")

    with MediaFetcher(BASE) as fetcher:
        assert fetcher.fetch(IMAGE) == b"\xff\xd8\xff"


@respx.mock
def test_trims_a_trailing_slash_from_the_base_url() -> None:
    respx.get(URL).respond(200, content=b"x")

    assert MediaFetcher(f"{BASE}/").fetch(IMAGE) == b"x"


@respx.mock
def test_reports_a_file_it_cant_get() -> None:
    respx.get(URL).respond(403, text="AccessDenied")

    with pytest.raises(MediaError) as raised:
        MediaFetcher(BASE).fetch(IMAGE)

    assert str(raised.value) == f"HTTP 403 for {URL}"


@respx.mock
def test_reports_a_network_failure() -> None:
    respx.get(URL).mock(side_effect=httpx.ConnectError("refused"))

    with pytest.raises(MediaError, match=f"couldn't fetch {URL}: refused"):
        MediaFetcher(BASE).fetch(IMAGE)


@respx.mock
def test_refuses_a_file_over_the_limit() -> None:
    respx.get(URL).respond(200, content=b"x" * 11)

    with pytest.raises(MediaError) as raised:
        MediaFetcher(BASE, max_bytes=10).fetch(IMAGE)

    assert str(raised.value) == f"{URL} is over 10 bytes"


@respx.mock
def test_takes_a_file_exactly_at_the_limit() -> None:
    respx.get(URL).respond(200, content=b"x" * 10)

    assert MediaFetcher(BASE, max_bytes=10).fetch(IMAGE) == b"x" * 10


@respx.mock
def test_stops_reading_once_a_file_passes_the_limit() -> None:
    chunks = [b"x" * 6, b"x" * 6, b"never read"]
    read: list[bytes] = []

    def stream() -> httpx.SyncByteStream:
        class Stream(httpx.SyncByteStream):
            def __iter__(self):  # type: ignore[no-untyped-def]
                for chunk in chunks:
                    read.append(chunk)
                    yield chunk

        return Stream()

    respx.get(URL).mock(return_value=httpx.Response(200, stream=stream()))

    with pytest.raises(MediaError):
        MediaFetcher(BASE, max_bytes=10).fetch(IMAGE)

    assert read == chunks[:2]


def test_default_limit_matches_revix_uploads() -> None:
    assert MediaFetcher(BASE).max_bytes == 8_000_000


def test_closes_its_connection_pool() -> None:
    with MediaFetcher(BASE) as fetcher:
        pass

    assert fetcher.http.is_closed


@respx.mock
def test_trims_only_slashes_from_the_base_url() -> None:
    respx.get("https://media.test/bucketX/media/post/Abc/raw.jpg").respond(200, content=b"x")

    assert MediaFetcher("https://media.test/bucketX/").fetch(IMAGE) == b"x"


@respx.mock
def test_follows_redirects() -> None:
    respx.get(URL).respond(302, headers={"location": "https://cdn.test/raw.jpg"})
    respx.get("https://cdn.test/raw.jpg").respond(200, content=b"moved")

    assert MediaFetcher(BASE).fetch(IMAGE) == b"moved"


def test_waits_a_minute_for_a_response_by_default() -> None:
    assert MediaFetcher(BASE).http.timeout == httpx.Timeout(60.0)
    assert MediaFetcher(BASE, timeout=5).http.timeout == httpx.Timeout(5.0)
