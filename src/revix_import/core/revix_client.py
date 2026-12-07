"""Talks to Revix's import API (`PUT /api/import/{places,images,entries}/:id`)."""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Literal, Self

import httpx

from revix_import.core.config import validate_revix_url
from revix_import.core.payloads import EntryPayload, ImagePayload, PlacePayload

type Status = Literal["created", "skipped", "overwritten"]

# The API allows 120 requests a minute; these waits add up to more than that window.
RATE_LIMIT_WAITS = (5, 15, 30, 60)


@dataclass(frozen=True)
class Result:
    status: Status
    id: str
    uri: str | None
    url: str | None


class RevixError(Exception):
    def __init__(self, message: str, status_code: int | None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthError(RevixError):
    """The token is missing, wrong, expired, revoked, or not the owner's."""


class Conflict(RevixError):
    """The id belongs to a remote object or someone else's."""


class RateLimited(RevixError):
    """Still rate-limited after every wait."""


class MissingReference(RevixError):
    def __init__(self, kind: str, id: str, status_code: int) -> None:
        super().__init__(f"missing {kind} {id}", status_code)
        self.kind = kind
        self.id = id


class Invalid(RevixError):
    def __init__(self, reason: str, errors: dict[str, list[str]], status_code: int) -> None:
        details = "; ".join(f"{field}: {', '.join(msgs)}" for field, msgs in errors.items())
        super().__init__(f"{reason} ({details})" if details else reason, status_code)
        self.errors = errors


class RevixClient:
    def __init__(
        self,
        base_url: str,
        token: str | None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        rate_limit_waits: Sequence[float] = RATE_LIMIT_WAITS,
        timeout: float = 60.0,
        allow_insecure_loopback: bool = False,
    ) -> None:
        if not token:
            raise ValueError("REVIX_TOKEN is needed to send anything to Revix")
        destination = validate_revix_url(base_url, allow_insecure_loopback=allow_insecure_loopback)
        self.http = httpx.Client(
            base_url=destination + "/api/import",
            trust_env=destination.startswith("https://"),
            headers={"authorization": f"Bearer {token}", "accept": "application/json"},
            timeout=timeout,
        )
        self.sleep = sleep
        self.rate_limit_waits = tuple(rate_limit_waits)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.http.close()

    def put_place(self, id: str, place: PlacePayload, *, overwrite: bool = False) -> Result:
        return self.put(f"/places/{id}", overwrite, json=place.to_json())

    def put_entry(self, id: str, entry: EntryPayload, *, overwrite: bool = False) -> Result:
        return self.put(f"/entries/{id}", overwrite, json=entry.to_json())

    def put_image(self, id: str, image: ImagePayload, *, overwrite: bool = False) -> Result:
        return self.put(
            f"/images/{id}", overwrite, data=image.form_fields(), files={"file": image.file()}
        )

    def put(self, path: str, overwrite: bool, **body: Any) -> Result:
        params = {"overwrite": "true"} if overwrite else {}
        waits = iter(self.rate_limit_waits)
        while True:
            try:
                response = self.http.put(path, params=params, **body)
            except httpx.RequestError as error:
                raise RevixError(
                    f"request failed ({type(error).__name__}). Write outcome is unknown.",
                    None,
                ) from error
            if retryable(response) and (wait := next(waits, None)) is not None:
                self.sleep(retry_delay(response, wait))
                continue
            return result(response)


def retryable(response: httpx.Response) -> bool:
    return response.status_code == 429 or (
        response.status_code == 503 and json_body(response).get("error") == "import_busy"
    )


def retry_delay(response: httpx.Response, fallback: float) -> float:
    # Revix supplies a delta in seconds. Cap the delay to bound the total wait.
    try:
        seconds = int(response.headers.get("retry-after", ""))
    except ValueError:
        return fallback
    return min(seconds, 60) if seconds >= 0 else fallback


def result(response: httpx.Response) -> Result:
    body = json_body(response)
    if response.status_code in (200, 201):
        return Result(body["status"], body["id"], body.get("uri"), body.get("url"))
    raise error_for(response.status_code, body, response.text)


def json_body(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def error_for(status: int, body: dict[str, Any], text: str) -> RevixError:
    reason = str(body.get("error") or f"HTTP {status}")
    match status:
        case 401 | 403:
            return AuthError(reason, status)
        case 404 if reason == "missing":
            return MissingReference(body["kind"], body["id"], status)
        case 409:
            return Conflict(reason, status)
        case 422:
            return Invalid(reason, body.get("errors", {}), status)
        case 429:
            return RateLimited(reason, status)
        case _:
            return RevixError(f"HTTP {status}: {text}", status)
