from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from revix_import import cli
from revix_import.core.config import Config, from_env
from revix_import.core.media import MediaFetcher
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, RevixClient
from revix_import.core.runner import Runner
from revix_import.sources.wordpress import cli as wordpress_cli
from revix_import.sources.wordpress.config import WordpressConfig
from revix_import.sources.wordpress.runner import WordpressSource
from revix_import.sources.wordpress.wxr import PostRef, WxrError

FIXTURE = Path(__file__).parent / "fixtures" / "wordpress_export.xml"
ENV = {
    "REVIX_BASE_URL": "https://revix.test",
    "REVIX_TOKEN": "rvx_token",
    "WORDPRESS_EXPORT_FILE": str(FIXTURE),
    "DEFAULT_TZ": "America/Denver",
}

cli_runner = CliRunner()


class FakeRunner:
    def __init__(self, report: Report, ok: bool, error: Exception | None) -> None:
        self.report = report
        self.ok = ok
        self.error = error
        self.calls: list[tuple[Any, ...]] = []

    def one(self, kind: str, ref: PostRef, *, overwrite: bool) -> bool:
        self.calls.append(("one", kind, ref, overwrite))
        if self.error:
            raise self.error
        self.report.sent(kind, "created")
        return self.ok

    def all(self, kind: str) -> bool:
        self.calls.append(("all", kind))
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
        wordpress_config: WordpressConfig,
        *,
        dry_run: bool,
        mapping: Path,
        default_tz: str,
        report: Report,
    ) -> Iterator[FakeRunner]:
        self.opened.append(
            {
                "config": config,
                "export_file": wordpress_config.export_file,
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
    for name in ("KLAXON_DB_URL", "KLAXON_PROFILE_ID", "KLAXON_MEDIA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    harness = Harness()
    monkeypatch.setattr(wordpress_cli, "open_runner", harness.open_runner)
    return harness


def invoke(*args: str) -> Any:
    return cli_runner.invoke(cli.app, ["wordpress", *args])


@pytest.mark.parametrize(
    ("text", "ref"),
    [
        ("28", PostRef("id", "28")),
        ("skull-mesa-again", PostRef("slug", "skull-mesa-again")),
        ("https://blog.example/?p=28", PostRef("url", "https://blog.example/?p=28")),
    ],
)
def test_imports_one_post_by_id_slug_or_url(harness: Harness, text: str, ref: PostRef) -> None:
    result = invoke("post", text)

    assert result.exit_code == 0, result.output
    assert harness.runner is not None
    assert harness.runner.calls == [("one", "post", ref, False)]
    assert result.stdout == "created: 1 (post 1)\n"


def test_defaults_need_no_klaxon_settings(harness: Harness) -> None:
    assert invoke("post", "28").exit_code == 0

    [opened] = harness.opened
    assert opened["export_file"] == FIXTURE
    assert opened["dry_run"] is False
    assert opened["mapping"] == Path("wordpress-mapping.csv")
    assert opened["default_tz"] == "America/Denver"
    assert opened["config"].revix_base_url == "https://revix.test"


def test_passes_file_overwrite_dry_run_mapping_and_zone(harness: Harness) -> None:
    result = invoke(
        "post",
        "28",
        "--file",
        "other.xml",
        "--overwrite",
        "--dry-run",
        "--mapping",
        "runs/one.csv",
        "--default-tz",
        "Asia/Tokyo",
    )

    assert result.exit_code == 0, result.output
    assert harness.runner is not None
    assert harness.runner.calls == [("one", "post", PostRef("id", "28"), True)]
    [opened] = harness.opened
    assert opened["export_file"] == Path("other.xml")
    assert (opened["dry_run"], opened["mapping"], opened["default_tz"]) == (
        True,
        Path("runs/one.csv"),
        "Asia/Tokyo",
    )
    assert result.stdout == "created: 1 (post 1)\nDry run: nothing was sent.\n"


def test_needs_an_export_file(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORDPRESS_EXPORT_FILE")

    result = invoke("post", "28")

    assert result.exit_code == 2
    assert result.stderr == "missing settings: WORDPRESS_EXPORT_FILE (or pass --file)\n"
    assert harness.opened == []


def test_refuses_what_isnt_a_post_ref(harness: Harness) -> None:
    result = invoke("post", "not a slug!")

    assert result.exit_code == 2
    assert "not a WordPress post id, slug, or URL" in result.stderr
    assert harness.opened == []


def test_imports_every_post_with_all(harness: Harness) -> None:
    result = invoke("posts", "--all", "--dry-run")

    assert result.exit_code == 0, result.output
    assert harness.runner is not None
    assert harness.runner.calls == [("all", "post")]


def test_bulk_needs_all_and_refuses_overwrite(harness: Harness) -> None:
    missing = invoke("posts")
    assert missing.exit_code == 2
    assert missing.stderr == "Name a post to import, or pass --all to import every one.\n"

    overwrite = invoke("posts", "--all", "--overwrite")
    assert overwrite.exit_code == 2
    assert overwrite.stderr == "--overwrite works only on a single post.\n"
    assert harness.opened == []


def test_exits_1_when_the_post_failed(harness: Harness) -> None:
    harness.ok = False

    assert invoke("post", "28").exit_code == 1


def test_stops_when_revix_refuses_the_token(harness: Harness) -> None:
    harness.error = AuthError("revoked", 403)

    result = invoke("post", "28")

    assert result.exit_code == 1
    assert result.stderr == "Revix refused the token: revoked\n"


def test_stops_when_the_export_cant_be_read(harness: Harness) -> None:
    harness.error = WxrError("x.xml is not a WordPress export")

    result = invoke("post", "28")

    assert result.exit_code == 1
    assert result.stderr == "Couldn't read the WordPress export: x.xml is not a WordPress export\n"


def test_open_runner_wires_the_real_parts(tmp_path: Path) -> None:
    config = from_env(tmp_path / "none.env", environ=ENV)
    report = Report()

    with wordpress_cli.open_runner(
        config,
        WordpressConfig(FIXTURE),
        dry_run=False,
        mapping=tmp_path / "m.csv",
        default_tz="UTC",
        report=report,
    ) as runner:
        assert isinstance(runner, Runner)
        assert isinstance(runner.source, WordpressSource)
        assert runner.source.default_tz == "UTC"
        assert runner.source.export.site.host == "blog.example"
        assert isinstance(runner.client, RevixClient)
        assert isinstance(runner.media, MediaFetcher)
        assert runner.media.base_url == "https://blog.example"
        assert runner.report is report
        assert runner.mapping.path == tmp_path / "m.csv"  # type: ignore[attr-defined]
        client = runner.client

    assert client.http.is_closed

    with wordpress_cli.open_runner(
        config,
        WordpressConfig(FIXTURE),
        dry_run=True,
        mapping=tmp_path / "m.csv",
        default_tz="UTC",
        report=report,
    ) as runner:
        assert runner.client is None


def test_open_runner_reports_an_unreadable_export(tmp_path: Path) -> None:
    config = from_env(tmp_path / "none.env", environ=ENV)

    with (
        pytest.raises(WxrError, match="can't read"),
        wordpress_cli.open_runner(
            config,
            WordpressConfig(tmp_path / "missing.xml"),
            dry_run=True,
            mapping=tmp_path / "m.csv",
            default_tz="UTC",
            report=Report(),
        ),
    ):
        pass


def test_help_lists_the_wordpress_source() -> None:
    result = cli_runner.invoke(cli.app, ["--help"])

    assert "wordpress" in result.output
