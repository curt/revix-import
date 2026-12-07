import json
from datetime import UTC, datetime

import httpx
import pytest
import respx

from revix_import.core.config import ConfigError
from revix_import.core.payloads import ImagePayload, PlacePayload, PostPayload
from revix_import.core.revix_client import (
    AuthError,
    Conflict,
    Invalid,
    MissingReference,
    RateLimited,
    Result,
    RevixClient,
    RevixError,
)

BASE = "https://revix.test"
PLACE = PlacePayload("Blue Bird", 39.75, -104.99)
POST = PostPayload(None, "Walk", datetime(2023, 7, 1, 2, tzinfo=UTC), "UTC")
IMAGE = ImagePayload(b"\xff\xd8\xff", "a.jpg", "image/jpeg", alt="Cup")
WRITTEN = {"status": "created", "id": "PLACE111111", "uri": f"{BASE}/p", "url": f"{BASE}/p/x"}


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def client(sleeps: list[float]) -> RevixClient:
    return RevixClient(BASE, "rvx_token", sleep=sleeps.append)


@respx.mock
def test_puts_a_place_as_json_with_the_token(client: RevixClient) -> None:
    route = respx.put(f"{BASE}/api/import/places/PLACE111111").respond(201, json=WRITTEN)

    result = client.put_place("PLACE111111", PLACE)

    assert result == Result("created", "PLACE111111", f"{BASE}/p", f"{BASE}/p/x")
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer rvx_token"
    assert request.headers["accept"] == "application/json"
    assert json.loads(request.content) == PLACE.to_json()
    assert request.url.params.get("overwrite") is None


@respx.mock
def test_asks_to_overwrite_when_told(client: RevixClient) -> None:
    route = respx.put(f"{BASE}/api/import/entries/PoST1111111").respond(
        200, json={**WRITTEN, "status": "overwritten", "id": "PoST1111111"}
    )

    result = client.put_entry("PoST1111111", POST, overwrite=True)

    assert result.status == "overwritten"
    assert route.calls.last.request.url.params["overwrite"] == "true"
    assert json.loads(route.calls.last.request.content) == POST.to_json()


@respx.mock
def test_uploads_an_image_as_multipart(client: RevixClient) -> None:
    route = respx.put(f"{BASE}/api/import/images/PHoTo111111").respond(
        200, json={"status": "skipped", "id": "PHoTo111111"}
    )

    result = client.put_image("PHoTo111111", IMAGE)

    assert result == Result("skipped", "PHoTo111111", None, None)
    request = route.calls.last.request
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.content
    assert b'name="file"; filename="a.jpg"' in body
    assert b"Content-Type: image/jpeg" in body
    assert b"\xff\xd8\xff" in body
    assert b'name="alt"\r\n\r\nCup' in body


@respx.mock
def test_trims_only_a_trailing_slash_from_the_base_url(sleeps: list[float]) -> None:
    route = respx.put(f"{BASE}/siteX/api/import/places/PLACE111111").respond(201, json=WRITTEN)

    RevixClient(f"{BASE}/siteX/", "t", sleep=sleeps.append).put_place("PLACE111111", PLACE)

    assert route.called


@pytest.mark.parametrize(
    ("status", "body", "error", "message"),
    [
        (401, {"error": "invalid_token"}, AuthError, "invalid_token"),
        (403, {"error": "expired"}, AuthError, "expired"),
        (409, {"error": "conflict"}, Conflict, "conflict"),
        (422, {"error": "invalid_id"}, Invalid, "invalid_id"),
        (500, {"errors": {"detail": "Internal Server Error"}}, RevixError, "HTTP 500"),
    ],
)
@respx.mock
def test_turns_error_statuses_into_errors(
    client: RevixClient,
    status: int,
    body: dict[str, object],
    error: type[RevixError],
    message: str,
) -> None:
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(status, json=body)

    with pytest.raises(error, match=message) as raised:
        client.put_place("PLACE111111", PLACE)

    assert raised.value.status_code == status


@respx.mock
def test_names_a_missing_reference(client: RevixClient) -> None:
    respx.put(f"{BASE}/api/import/entries/PoST1111111").respond(
        404, json={"error": "missing", "kind": "image", "id": "PHoTo111111"}
    )

    with pytest.raises(MissingReference, match="image PHoTo111111") as raised:
        client.put_entry("PoST1111111", POST)

    assert (raised.value.kind, raised.value.id) == ("image", "PHoTo111111")
    assert raised.value.status_code == 404


@respx.mock
def test_carries_field_errors(client: RevixClient) -> None:
    errors = {"name": ["can't be blank", "is too long"], "latitude": ["must be at most 90"]}
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(
        422, json={"error": "invalid", "errors": errors}
    )

    with pytest.raises(Invalid) as raised:
        client.put_place("PLACE111111", PLACE)

    assert raised.value.errors == errors
    assert str(raised.value) == (
        "invalid (name: can't be blank, is too long; latitude: must be at most 90)"
    )


@respx.mock
def test_an_error_without_field_errors_is_just_its_reason(client: RevixClient) -> None:
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(422, json={"error": "invalid_id"})

    with pytest.raises(Invalid) as raised:
        client.put_place("PLACE111111", PLACE)

    assert str(raised.value) == "invalid_id"
    assert raised.value.errors == {}


@respx.mock
def test_names_the_status_when_the_body_has_no_reason(client: RevixClient) -> None:
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(401, text="Unauthorized")

    with pytest.raises(AuthError) as raised:
        client.put_place("PLACE111111", PLACE)

    assert str(raised.value) == "HTTP 401"


@respx.mock
def test_reports_a_json_body_that_isnt_an_object(client: RevixClient) -> None:
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(500, json=["oops"])

    with pytest.raises(RevixError, match=r'HTTP 500: \["oops"\]'):
        client.put_place("PLACE111111", PLACE)


@respx.mock
def test_reports_a_body_that_isnt_json(client: RevixClient) -> None:
    respx.put(f"{BASE}/api/import/places/PLACE111111").respond(502, text="Bad Gateway")

    with pytest.raises(RevixError, match="HTTP 502: Bad Gateway"):
        client.put_place("PLACE111111", PLACE)


@respx.mock
def test_waits_and_retries_when_rate_limited(client: RevixClient, sleeps: list[float]) -> None:
    route = respx.put(f"{BASE}/api/import/places/PLACE111111")
    route.side_effect = [
        httpx.Response(429, json={"error": "rate_limited"}),
        httpx.Response(429, json={"error": "rate_limited"}),
        httpx.Response(201, json=WRITTEN),
    ]

    assert client.put_place("PLACE111111", PLACE).status == "created"
    assert sleeps == [5, 15]
    assert route.call_count == 3


@respx.mock
def test_gives_up_after_the_last_wait(sleeps: list[float]) -> None:
    client = RevixClient(BASE, "t", sleep=sleeps.append, rate_limit_waits=(1, 2))
    route = respx.put(f"{BASE}/api/import/places/PLACE111111").respond(
        429, json={"error": "rate_limited"}
    )

    with pytest.raises(RateLimited) as raised:
        client.put_place("PLACE111111", PLACE)

    assert raised.value.status_code == 429
    assert str(raised.value) == "rate_limited"
    assert sleeps == [1, 2]
    assert route.call_count == 3


@respx.mock
def test_resends_the_whole_upload_on_retry(client: RevixClient) -> None:
    route = respx.put(f"{BASE}/api/import/images/PHoTo111111")
    route.side_effect = [
        httpx.Response(429, json={"error": "rate_limited"}),
        httpx.Response(201, json={"status": "created", "id": "PHoTo111111"}),
    ]

    client.put_image("PHoTo111111", IMAGE)

    assert b"\xff\xd8\xff" in route.calls.last.request.content


def test_needs_a_token() -> None:
    with pytest.raises(ValueError) as raised:
        RevixClient(BASE, None)

    assert str(raised.value) == "REVIX_TOKEN is needed to send anything to Revix"


def test_waits_a_minute_for_a_response_by_default() -> None:
    assert RevixClient(BASE, "t").http.timeout == httpx.Timeout(60.0)
    assert RevixClient(BASE, "t", timeout=5).http.timeout == httpx.Timeout(5.0)


@respx.mock
@pytest.mark.parametrize("kind", ["places", "entries", "images"])
def test_each_kind_overwrites_only_when_told(client: RevixClient, kind: str) -> None:
    respx.put(url__regex=rf"{BASE}/api/import/{kind}/.*").respond(200, json=WRITTEN)

    def send(**options: bool) -> None:
        match kind:
            case "places":
                client.put_place("PLACE111111", PLACE, **options)
            case "entries":
                client.put_entry("PoST1111111", POST, **options)
            case _:
                client.put_image("PHoTo111111", IMAGE, **options)

    send(overwrite=True)
    assert respx.calls.last.request.url.params["overwrite"] == "true"

    send()
    assert "overwrite" not in respx.calls.last.request.url.params


def test_closes_its_connection_pool() -> None:
    with RevixClient(BASE, "t") as client:
        pass

    assert client.http.is_closed


@respx.mock
def test_translates_a_transport_failure_without_retrying_an_uncertain_write(
    client: RevixClient, sleeps: list[float]
) -> None:
    route = respx.put(f"{BASE}/api/import/places/PLACE111111").mock(
        side_effect=httpx.ReadTimeout("response timed out")
    )

    with pytest.raises(RevixError, match="Write outcome is unknown") as raised:
        client.put_place("PLACE111111", PLACE)

    assert raised.value.status_code is None
    assert route.call_count == 1
    assert sleeps == []


@respx.mock
def test_retries_revix_import_busy_using_the_retry_after_header(
    client: RevixClient, sleeps: list[float]
) -> None:
    route = respx.put(f"{BASE}/api/import/places/PLACE111111")
    route.side_effect = [
        httpx.Response(503, json={"error": "import_busy"}, headers={"Retry-After": "1"}),
        httpx.Response(201, json=WRITTEN),
    ]

    assert client.put_place("PLACE111111", PLACE).status == "created"
    assert sleeps == [1]
    assert route.call_count == 2


@respx.mock
def test_does_not_retry_an_unrelated_503(client: RevixClient, sleeps: list[float]) -> None:
    route = respx.put(f"{BASE}/api/import/places/PLACE111111").respond(503, text="maintenance")

    with pytest.raises(RevixError, match="maintenance"):
        client.put_place("PLACE111111", PLACE)

    assert sleeps == []
    assert route.call_count == 1


def test_rejects_plain_http_before_constructing_an_authenticated_client() -> None:
    with pytest.raises(ConfigError, match="HTTPS"):
        RevixClient("http://revix.test", "rvx_token")
    with pytest.raises(ConfigError, match="HTTPS"):
        RevixClient("http://127.0.0.1:4000", "rvx_token")
