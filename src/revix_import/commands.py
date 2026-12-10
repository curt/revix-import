"""What every source's commands share: options, settings, exit codes, and the run."""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from revix_import.core.config import Config, ConfigError, known_zone, load_config, read_env
from revix_import.core.report import Report
from revix_import.core.revix_client import AuthError

Overwrite = Annotated[
    bool, typer.Option("--overwrite", help="Replace it in Revix if it's already there.")
]
DryRun = Annotated[
    bool, typer.Option("--dry-run", help="Print what would be sent, and send nothing.")
]
DefaultTz = Annotated[
    str | None,
    typer.Option("--default-tz", help="Zone where none comes from a place. [default: DEFAULT_TZ]"),
]
All = Annotated[bool, typer.Option("--all", help="Import every one.")]


def run[S, R](
    *,
    load_source: Callable[[Mapping[str, str]], S],
    open_runner: Callable[..., AbstractContextManager[R]],
    action: Callable[[R], bool],
    unreadable: tuple[tuple[type[Exception], ...], str],
    dry_run: bool,
    mapping: Path,
    default_tz: str | None,
) -> NoReturn:
    """Loads the settings, opens the source's runner, and exits 0 if `action` succeeded.

    `unreadable` names the source's own errors and what to say before them.
    """
    try:
        environ = read_env()
        config: Config = load_config(environ)
        source = load_source(environ)
        zone = known_zone(default_tz) if default_tz else config.default_tz
    except ConfigError as error:
        usage_error(str(error))
    if not dry_run and not config.revix_token:
        usage_error("REVIX_TOKEN is needed to send anything to Revix (or pass --dry-run).")

    errors, message = unreadable
    report = Report()
    try:
        with open_runner(
            config, source, dry_run=dry_run, mapping=mapping, default_tz=zone, report=report
        ) as runner:
            ok = action(runner)
    except AuthError as error:
        fail(f"Revix refused the token: {error}")
    except errors as error:
        fail(f"{message}: {error}")

    typer.echo(report.summary())
    if dry_run:
        typer.echo("Dry run: nothing was sent.")
    raise typer.Exit(0 if ok else 1)


def usage_error(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(2)


def fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)
