from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from typer.testing import CliRunner

from revix_import import cli
from revix_import.core.config import Config, from_env
from revix_import.core.media import MediaFetcher
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, RevixClient
from revix_import.core.runner import Runner
from revix_import.sources.klaxon import cli as klaxon_cli
from revix_import.sources.klaxon.config import KlaxonConfig, load_klaxon_config
from revix_import.sources.klaxon.db import KlaxonDb
from revix_import.sources.klaxon.runner import KlaxonSource

KNOWN = UUID("75d5ad05-af00-4ec3-b271-d4c45baf5467")
KNOWN_B58 = "FYweZQaXBEXj9rtNdZdsRG"
ENV = {
    "REVIX_BASE_URL": "https://revix.test",
    "REVIX_TOKEN": "rvx_token",
    "KLAXON_DB_URL": "postgresql://klaxon@127.0.0.1:54329/klaxon",
    "KLAXON_PROFILE_ID": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "KLAXON_MEDIA_BASE_URL": "https://media.test",
    "DEFAULT_TZ": "America/Denver",
}

cli_runner = CliRunner()


class FakeRunner:
    def __init__(self, report: Report, ok: bool, error: Exception | None) -> None:
        self.report = report
        self.ok = ok
        self.error = error
        self.calls: list[tuple[Any, ...]] = []

    def one(self, kind: str, id: UUID, *, overwrite: bool) -> bool:
        self.calls.append(("one", kind, id, overwrite))
        if self.error:
            raise self.error
        self.report.sent(kind, "created")
        return self.ok

    def all(self, kind: str) -> bool:
        self.calls.append(("all", kind))
        if not self.ok:
            self.report.failed_on(kind, "x", "conflict")
        return self.ok


class Harness:
    def __init__(self) -> None:
        self.ok = True
        self.error: Exception | None = None
        self.opened: list[dict[str, Any]] = []
        self.runner: FakeRunner | None = None

    @contextmanager
    def open_runner(
        self,
        config: Config,
        klaxon_config: KlaxonConfig,
        *,
        dry_run: bool,
        mapping: Path,
        default_tz: str,
        report: Report,
    ) -> Iterator[FakeRunner]:
        self.opened.append(
            {
                "config": config,
                "klaxon_config": klaxon_config,
                "dry_run": dry_run,
                "mapping": mapping,
                "default_tz": default_tz,
            }
        )
        self.runner = FakeRunner(report, self.ok, self.error)
        yield self.runner


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Harness:
    monkeypatch.chdir(tmp_path)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    harness = Harness()
    monkeypatch.setattr(klaxon_cli, "open_runner", harness.open_runner)
    return harness


def invoke(*args: str) -> Any:
    return cli_runner.invoke(cli.app, ["klaxon", *args])


@pytest.mark.parametrize("kind", ["post", "checkin", "place"])
def test_imports_one_object_by_uuid_or_id(harness: Harness, kind: str) -> None:
    for ref in (str(KNOWN), KNOWN_B58):
        result = invoke(kind, ref)

        assert result.exit_code == 0, result.output
        assert harness.runner is not None
        assert harness.runner.calls == [("one", kind, KNOWN, False)]
    assert f"created: 1 ({kind} 1)" in result.output


def test_passes_overwrite_dry_run_mapping_and_zone(harness: Harness) -> None:
    result = invoke(
        "post",
        f"https://klaxon.example/posts/{KNOWN_B58}",
        "--overwrite",
        "--dry-run",
        "--mapping",
        "runs/one.csv",
        "--default-tz",
        "Asia/Tokyo",
    )

    assert result.exit_code == 0, result.output
    assert harness.runner is not None
    assert harness.runner.calls == [("one", "post", KNOWN, True)]
    [opened] = harness.opened
    assert opened["dry_run"] is True
    assert opened["mapping"] == Path("runs/one.csv")
    assert opened["default_tz"] == "Asia/Tokyo"
    assert opened["config"].revix_base_url == "https://revix.test"
    assert opened["klaxon_config"].db_url == ENV["KLAXON_DB_URL"]
    assert result.stdout == "created: 1 (post 1)\nDry run: nothing was sent.\n"


def test_defaults(harness: Harness) -> None:
    result = invoke("place", KNOWN_B58)

    assert result.stdout == "created: 1 (place 1)\n"

    [opened] = harness.opened
    assert opened["dry_run"] is False
    assert opened["mapping"] == Path("klaxon-mapping.csv")
    assert opened["default_tz"] == "America/Denver"


def test_refuses_to_run_without_an_object(harness: Harness) -> None:
    result = invoke("post")

    assert result.exit_code == 2
    assert harness.opened == []


def test_refuses_a_uri_for_another_kind(harness: Harness) -> None:
    result = invoke("post", f"https://klaxon.example/places/P/checkins/{KNOWN_B58}")

    assert result.exit_code == 2
    assert "names a checkin, not a post" in result.output
    assert harness.opened == []


def test_refuses_what_isnt_a_klaxon_object(harness: Harness) -> None:
    result = invoke("post", "nonsense!")

    assert result.exit_code == 2
    assert "not a Klaxon UUID, id, or URI" in result.output


@pytest.mark.parametrize(
    ("command", "kind"), [("posts", "post"), ("checkins", "checkin"), ("places", "place")]
)
def test_imports_every_object_of_a_kind_with_all(harness: Harness, command: str, kind: str) -> None:
    result = invoke(command, "--all")

    assert result.exit_code == 0, result.output
    assert harness.runner is not None
    assert harness.runner.calls == [("all", kind)]


def test_all_takes_dry_run_and_mapping(harness: Harness) -> None:
    invoke("posts", "--all", "--dry-run", "--mapping", "all.csv", "--default-tz", "UTC")

    [opened] = harness.opened
    assert (opened["dry_run"], opened["mapping"], opened["default_tz"]) == (
        True,
        Path("all.csv"),
        "UTC",
    )


def test_bulk_needs_all(harness: Harness) -> None:
    result = invoke("posts")

    assert result.exit_code == 2
    assert result.stderr == "Name a post to import, or pass --all to import every one.\n"
    assert result.stdout == ""
    assert harness.opened == []


def test_bulk_refuses_overwrite(harness: Harness) -> None:
    result = invoke("checkins", "--all", "--overwrite")

    assert result.exit_code == 2
    assert result.stderr == "--overwrite works only on a single checkin, place, or post.\n"
    assert harness.opened == []


def test_exits_1_when_anything_failed(harness: Harness) -> None:
    harness.ok = False

    result = invoke("posts", "--all")

    assert result.exit_code == 1
    assert "failed:" in result.output


def test_exits_1_when_the_one_object_failed(harness: Harness) -> None:
    harness.ok = False

    assert invoke("post", KNOWN_B58).exit_code == 1


def test_stops_when_revix_refuses_the_token(harness: Harness) -> None:
    harness.error = AuthError("expired", 403)

    result = invoke("post", KNOWN_B58)

    assert result.exit_code == 1
    assert result.stderr == "Revix refused the token: expired\n"
    assert result.stdout == ""


def test_stops_when_it_cant_reach_klaxons_database(harness: Harness) -> None:
    harness.error = psycopg.OperationalError("connection refused")

    result = invoke("post", KNOWN_B58)

    assert result.exit_code == 1
    assert "Couldn't read Klaxon's database: connection refused" in result.output


def test_reports_missing_settings(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KLAXON_DB_URL")

    result = invoke("post", KNOWN_B58)

    assert result.exit_code == 2
    assert "missing settings: KLAXON_DB_URL" in result.output
    assert harness.opened == []


def test_needs_a_token_unless_dry_run(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REVIX_TOKEN")

    refused = invoke("post", KNOWN_B58)
    assert refused.exit_code == 2
    assert refused.stderr == (
        "REVIX_TOKEN is needed to send anything to Revix (or pass --dry-run).\n"
    )

    assert invoke("post", KNOWN_B58, "--dry-run").exit_code == 0


def test_refuses_an_unknown_default_zone(harness: Harness) -> None:
    result = invoke("post", KNOWN_B58, "--default-tz", "Mars/Olympus")

    assert result.exit_code == 2
    assert "not a known time zone: Mars/Olympus" in result.output


class FakeDb:
    closed = False

    def __enter__(self) -> FakeDb:
        return self

    def __exit__(self, *args: object) -> None:
        FakeDb.closed = True


def test_open_runner_wires_the_real_parts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    connected: list[tuple[str, str]] = []

    def connect(conninfo: str, profile_id: str) -> FakeDb:
        connected.append((conninfo, profile_id))
        return FakeDb()

    monkeypatch.setattr(KlaxonDb, "connect", connect)
    config = from_env(tmp_path / "none.env", environ=ENV)
    klaxon_config = load_klaxon_config(ENV)
    report = Report()

    with klaxon_cli.open_runner(
        config,
        klaxon_config,
        dry_run=False,
        mapping=tmp_path / "m.csv",
        default_tz="UTC",
        report=report,
    ) as runner:
        assert isinstance(runner, Runner)
        assert isinstance(runner.client, RevixClient)
        assert isinstance(runner.media, MediaFetcher)
        assert runner.media.base_url == "https://media.test"
        assert runner.report is report
        assert isinstance(runner.source, KlaxonSource)
        assert runner.source.default_tz == "UTC"
        assert runner.mapping.path == tmp_path / "m.csv"  # type: ignore[attr-defined]
        client = runner.client

    assert connected == [(ENV["KLAXON_DB_URL"], ENV["KLAXON_PROFILE_ID"])]
    assert FakeDb.closed
    assert client.http.is_closed

    with klaxon_cli.open_runner(
        config,
        klaxon_config,
        dry_run=True,
        mapping=tmp_path / "m.csv",
        default_tz="UTC",
        report=report,
    ) as runner:
        assert runner.client is None
