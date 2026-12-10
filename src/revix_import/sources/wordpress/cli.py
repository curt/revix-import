"""The `revix-import wordpress` commands."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Annotated

import typer

from revix_import.commands import All, DefaultTz, DryRun, Overwrite, run, usage_error
from revix_import.core.config import Config
from revix_import.core.mapping import MappingWriter
from revix_import.core.media import MediaFetcher
from revix_import.core.report import Report
from revix_import.core.revix_client import RevixClient
from revix_import.core.runner import Runner
from revix_import.sources.wordpress.config import WordpressConfig, load_wordpress_config
from revix_import.sources.wordpress.runner import WordpressSource
from revix_import.sources.wordpress.wxr import PostRef, RefError, WxrError, parse_ref, read_export

wordpress = typer.Typer(
    no_args_is_help=True, help="Import published posts from a WordPress export file."
)

DEFAULT_MAPPING = Path("wordpress-mapping.csv")

MappingFile = Annotated[
    Path, typer.Option("--mapping", help="CSV file to append WordPress → Revix rows to.")
]
ExportFile = Annotated[
    Path | None,
    typer.Option("--file", help="The export (WXR) file. [default: WORDPRESS_EXPORT_FILE]"),
]
Ref = Annotated[str, typer.Argument(help="Its WordPress post id, slug, or URL.")]


@wordpress.callback()
def wordpress_main() -> None:
    """Import published posts from a WordPress export file."""


@wordpress.command()
def post(
    ref: Ref,
    file: ExportFile = None,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import one post, with its photos, tags, and map location."""
    try:
        post_ref = parse_ref(ref)
    except RefError as error:
        usage_error(str(error))
    run_wordpress(
        lambda runner: runner.one("post", post_ref, overwrite=overwrite),
        file,
        dry_run,
        mapping,
        default_tz,
    )


@wordpress.command()
def posts(
    all: All = False,
    file: ExportFile = None,
    overwrite: Overwrite = False,
    dry_run: DryRun = False,
    mapping: MappingFile = DEFAULT_MAPPING,
    default_tz: DefaultTz = None,
) -> None:
    """Import every published post, newest first."""
    if not all:
        usage_error("Name a post to import, or pass --all to import every one.")
    if overwrite:
        usage_error("--overwrite works only on a single post.")
    run_wordpress(lambda runner: runner.all("post"), file, dry_run, mapping, default_tz)


def run_wordpress(
    action: Callable[[Runner[PostRef]], bool],
    file: Path | None,
    dry_run: bool,
    mapping: Path,
    default_tz: str | None,
) -> None:
    run(
        load_source=lambda environ: load_wordpress_config(environ, file),
        open_runner=open_runner,
        action=action,
        unreadable=((WxrError,), "Couldn't read the WordPress export"),
        dry_run=dry_run,
        mapping=mapping,
        default_tz=default_tz,
    )


@contextmanager
def open_runner(
    config: Config,
    wordpress_config: WordpressConfig,
    *,
    dry_run: bool,
    mapping: Path,
    default_tz: str,
    report: Report,
) -> Iterator[Runner[PostRef]]:
    export = read_export(wordpress_config.export_file)
    with ExitStack() as stack:
        # Photos come only over HTTPS from the site's own host; the mapper leaves out the rest.
        media = stack.enter_context(MediaFetcher(f"https://{export.site.host}"))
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
            source=WordpressSource(export, default_tz),
            media=media,
            client=client,
            mapping=MappingWriter(mapping),
            report=report,
            echo=typer.echo,
        )
