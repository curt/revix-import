"""The `revix-import klaxon` commands."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

import psycopg
import typer

from revix_import.commands import All, DefaultTz, DryRun, Overwrite, run, usage_error
from revix_import.core.config import Config
from revix_import.core.mapping import MappingWriter
from revix_import.core.media import MediaFetcher
from revix_import.core.report import Report
from revix_import.core.revix_client import RevixClient
from revix_import.core.runner import Runner
from revix_import.sources.klaxon.config import KlaxonConfig, load_klaxon_config
from revix_import.sources.klaxon.db import KlaxonDb
from revix_import.sources.klaxon.refs import Kind, RefError, parse_ref
from revix_import.sources.klaxon.runner import klaxon_runner

klaxon = typer.Typer(
    no_args_is_help=True, help="Import public posts, check-ins, and places from Klaxon."
)

DEFAULT_MAPPING = Path("klaxon-mapping.csv")

MappingFile = Annotated[
    Path, typer.Option("--mapping", help="CSV file to append Klaxon → Revix rows to.")
]
Ref = Annotated[str, typer.Argument(help="Its UUID, Klaxon id, or Klaxon URI.")]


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
    run_klaxon(
        lambda runner: runner.one(kind, ref.uuid, overwrite=overwrite), dry_run, mapping, default_tz
    )


def import_all(
    kind: Kind, all: bool, overwrite: bool, dry_run: bool, mapping: Path, default_tz: str | None
) -> None:
    if not all:
        usage_error(f"Name a {kind} to import, or pass --all to import every one.")
    if overwrite:
        usage_error("--overwrite works only on a single checkin, place, or post.")
    run_klaxon(lambda runner: runner.all(kind), dry_run, mapping, default_tz)


def run_klaxon(
    action: Callable[[Runner[UUID]], bool], dry_run: bool, mapping: Path, default_tz: str | None
) -> None:
    run(
        load_source=load_klaxon_config,
        open_runner=open_runner,
        action=action,
        unreadable=((psycopg.OperationalError,), "Couldn't read Klaxon's database"),
        dry_run=dry_run,
        mapping=mapping,
        default_tz=default_tz,
    )


@contextmanager
def open_runner(
    config: Config,
    klaxon_config: KlaxonConfig,
    *,
    dry_run: bool,
    mapping: Path,
    default_tz: str,
    report: Report,
) -> Iterator[Runner[UUID]]:
    with ExitStack() as stack:
        db = stack.enter_context(KlaxonDb.connect(klaxon_config.db_url, klaxon_config.profile_id))
        media = stack.enter_context(MediaFetcher(klaxon_config.media_base_url))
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
        yield klaxon_runner(
            db=db,
            media=media,
            client=client,
            mapping=MappingWriter(mapping),
            report=report,
            default_tz=default_tz,
            echo=typer.echo,
        )
