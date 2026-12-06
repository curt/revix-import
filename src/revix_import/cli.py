"""The `revix-import` command."""

from typing import Annotated

import typer

from revix_import import __version__

app = typer.Typer(no_args_is_help=True, help="Import content into Revix through its import API.")
klaxon = typer.Typer(
    no_args_is_help=True, help="Import public posts, check-ins, and places from Klaxon."
)
app.add_typer(klaxon, name="klaxon")


def show_version(value: bool) -> None:
    if value:
        typer.echo(f"revix-import {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option("--version", callback=show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Import content into Revix through its import API."""


@klaxon.callback()
def klaxon_main() -> None:
    """Import public posts, check-ins, and places from Klaxon."""
