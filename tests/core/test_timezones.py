import pytest

from revix_import.core.timezones import zone_for


@pytest.mark.parametrize(
    ("lat", "lon", "zone"),
    [
        (39.75, -104.99, "America/Denver"),
        (35.68, 139.69, "Asia/Tokyo"),
        (42.88, -8.54, "Europe/Madrid"),
        (0.0, -30.0, "Etc/GMT+2"),
    ],
)
def test_finds_the_zone_at_coordinates(lat: float, lon: float, zone: str) -> None:
    assert zone_for(lat, lon, "UTC") == zone


@pytest.mark.parametrize(("lat", "lon"), [(None, -104.99), (39.75, None), (None, None)])
def test_falls_back_without_coordinates(lat: float | None, lon: float | None) -> None:
    assert zone_for(lat, lon, "America/Chicago") == "America/Chicago"


@pytest.mark.parametrize(("lat", "lon"), [(91.0, 0.0), (0.0, 181.0)])
def test_falls_back_for_coordinates_out_of_range(lat: float, lon: float) -> None:
    assert zone_for(lat, lon, "America/Chicago") == "America/Chicago"


def test_falls_back_when_no_zone_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoZones:
        def timezone_at(self, *, lat: float, lng: float) -> None:
            return None

    monkeypatch.setattr("revix_import.core.timezones.finder", NoZones)

    assert zone_for(39.75, -104.99, "America/Chicago") == "America/Chicago"
