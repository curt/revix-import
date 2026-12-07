"""The `revix-import` command."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Annotated, NoReturn

import psycopg
import typer

from revix_import import __version__
from revix_import.core.config import Config, ConfigError, from_env, known_zone
from revix_import.core.mapping import MappingWriter
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError, RevixClient
from revix_import.sources.klaxon.db import KlaxonDb
from revix_import.sources.klaxon.media import MediaFetcher
from revix_import.sources.klaxon.refs import Kind, RefError, parse_ref
from revix_import.sources.klaxon.runner import Runner

app = typer.Typer(no_args_is_help=True, help="Import content into Revix through its import API.")
klaxon = typer.Typer(
    no_args_is_help=True, help="Import public posts, check-ins, and places from Klaxon."
)
app.add_typer(klaxon, name="klaxon")

DEFAULT_MAPPING = Path("klaxon-mapping.csv")

Overwrite = Annotated[
    bool, typer.Option("--overwrite", help="Replace it in Revix if it's already there.")
]
DryRun = Annotated[
    bool, typer.Option("--dry-run", help="Print what would be sent, and send nothing.")
]
MappingFile = Annotated[
    Path, typer.Option("--mapping", help="CSV file to append Klaxon → Revix rows to.")
]
DefaultTz = Annotated[
    str | None,
    typer.Option("--default-tz", help="Zone where none comes from a place. [default: DEFAULT_TZ]"),
]
Ref = Annotated[str, typer.Argument(help="Its UUID, Klaxon id, or Klaxon URI.")]
All = Annotated[bool, typer.Option("--all", help="Import every one.")]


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


@klaxon.command()
def post(
    ref: Ref,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import one post, with its places and photos."""
    import_one("post", ref, overwrite, dry_run, mapping, default_tz)


@klaxon.command()
def checkin(
    ref: Ref,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import one check-in, with its place and photos."""
    import_one("checkin", ref, overwrite, dry_run, mapping, default_tz)


@klaxon.command()
def place(
    ref: Ref,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import one place."""
    import_one("place", ref, overwrite, dry_run, mapping, default_tz)


@klaxon.command()
def posts(
    all: All = False,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import every public post, newest first."""
    import_all("post", all, overwrite, dry_run, mapping, default_tz)


@klaxon.command()
def checkins(
    all: All = False,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import every public check-in, newest first."""
    import_all("checkin", all, overwrite, dry_run, mapping, default_tz)


@klaxon.command()
def places(
    all: All = False,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import every public place, newest first."""
    import_all("place", all, overwrite, dry_run, mapping, default_tz)


def import_one(
    kind: Kind, text: str, overwrite: bool, dry_run: bool, mapping: Path, default_tz: str | None
) -> None:
    try:
        ref = parse_ref(text)
    except RefError as error:
        usage_error(str(error))
    if ref.kind is not None and ref.kind != kind:
        usage_error(f"{text} names a {ref.kind}, not a {kind}")
    run(
        lambda runner: runner.one(kind, ref.uuid, overwrite=overwrite), dry_run, mapping, default_tz
    )


def import_all(
    kind: Kind, all: bool, overwrite: bool, dry_run: bool, mapping: Path, default_tz: str | None
) -> None:
    if not all:
        usage_error(f"Name a {kind} to import, or pass --all to import every one.")
    if overwrite:
        usage_error("--overwrite works only on a single checkin, place, or post.")
    run(lambda runner: runner.all(kind), dry_run, mapping, default_tz)


def run(
    action: Callable[[Runner], bool], dry_run: bool, mapping: Path, default_tz: str | None
) -> NoReturn:
    try:
        config = from_env()
        zone = known_zone(default_tz) if default_tz else config.default_tz
    except ConfigError as error:
        usage_error(str(error))
    if not dry_run and not config.revix_token:
        usage_error("REVIX_TOKEN is needed to send anything to Revix (or pass --dry-run).")

    report = Report()
    try:
        with open_runner(
            config, dry_run=dry_run, mapping=mapping, default_tz=zone, report=report
        ) as runner:
            ok = action(runner)
    except AuthError as error:
        fail(f"Revix refused the token: {error}")
    except psycopg.OperationalError as error:
        fail(f"Couldn't read Klaxon's database: {error}")

    typer.echo(report.summary())
    if dry_run:
        typer.echo("Dry run: nothing was sent.")
    raise typer.Exit(0 if ok else 1)


@contextmanager
def open_runner(
    config: Config, *, dry_run: bool, mapping: Path, default_tz: str, report: Report
) -> Iterator[Runner]:
    with ExitStack() as stack:
        db = stack.enter_context(KlaxonDb.connect(config.klaxon_db_url, config.klaxon_profile_id))
        media = stack.enter_context(MediaFetcher(config.klaxon_media_base_url))
        client = (
            None
            if dry_run
            else stack.enter_context(
                RevixClient(
                    config.revix_base_url,
                    config.revix_token,
                    allow_insecure_loopback=config.allow_insecure_loopback,
                )
            )
        )
        yield Runner(
            db=db,
            media=media,
            client=client,
            mapping=MappingWriter(mapping),
            report=report,
            default_tz=default_tz,
            echo=typer.echo,
        )


def usage_error(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(2)


def fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)
