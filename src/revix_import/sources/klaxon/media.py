"""Fetches Klaxon's raw photo files from where its media are served (a public bucket)."""

from types import TracebackType
from typing import Self

import httpx

from revix_import.sources.klaxon.mapper import ImageItem

# Revix's request body limit (Plug's default for multipart) is 8 MB.
MAX_BYTES = 8_000_000


class MediaError(Exception):
    """A photo couldn't be fetched, or is too big to send."""


class MediaFetcher:
    def __init__(self, base_url: str, *, max_bytes: int = MAX_BYTES, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_bytes = max_bytes
        self.http = httpx.Client(timeout=timeout, follow_redirects=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.http.close()

    def fetch(self, image: ImageItem) -> bytes:
        url = f"{self.base_url}/{image.key}"
        try:
            with self.http.stream("GET", url) as response:
                if response.status_code != 200:
                    raise MediaError(f"HTTP {response.status_code} for {url}")
                return self.read_within_limit(response, url)
        except httpx.HTTPError as error:
            raise MediaError(f"couldn't fetch {url}: {error}") from error

    def read_within_limit(self, response: httpx.Response, url: str) -> bytes:
        data = bytearray()
        for chunk in response.iter_bytes():
            data += chunk
            if len(data) > self.max_bytes:
                raise MediaError(f"{url} is over {self.max_bytes} bytes")
        return bytes(data)
