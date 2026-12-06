from typer.testing import CliRunner

from revix_import import __version__
from revix_import.cli import app

runner = CliRunner()


def test_prints_its_version() -> None:
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output == f"revix-import {__version__}\n"


def test_lists_the_klaxon_source_in_help() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "klaxon" in result.output


def test_shows_help_without_arguments() -> None:
    result = runner.invoke(app, [])

    assert "Usage" in result.output
    assert "klaxon" in result.output


def test_klaxon_shows_help_without_arguments() -> None:
    result = runner.invoke(app, ["klaxon"])

    assert "Usage" in result.output
    assert "Klaxon" in result.output
