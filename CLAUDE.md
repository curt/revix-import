# CLAUDE.md

This file provides guidance to Claude Code when working in this repository.

## What this is

A Python CLI that imports content from another system into [Revix](https://github.com/curt/revix) through Revix's import API (`PUT /api/import/{places,images,entries}/:id`, authenticated by an owner API token). Two sources: Klaxon (public posts, check-ins, places, and their photos, from its database) and WordPress (published posts from an export file, their HTML turned into Markdown with inline photos). `README.md` covers usage; `docs/plan.md` holds the original design and its decisions.

The API side lives in the Revix repo (`Revix.Imports`, `RevixWeb.ImportController`, `RevixWeb.Plugs.ApiTokenAuth`). When a change here depends on what the API accepts or returns, check it there rather than guessing.

## Commands

Requires Python 3.14. Everything runs from the venv through `make`:

- `make setup`: create `.venv` and install the package with its dev extras (`pip install -e '.[dev]'`)
- `make check`: ruff lint and format check, strict mypy, and pytest with a 90% coverage floor. Run it before every commit
- `make test`: pytest with coverage only
- `make format`: ruff format and autofix
- `make mutate`: mutmut over `src/revix_import/`. It needs the settings exported first (`set -a; source .env; set +a`) so the database tests run, and it keeps `--max-children 4` because more workers make those tests time out

For a narrow run during work, use `.venv/bin/pytest tests/sources/klaxon/test_runner.py -k name`. The coverage floor lives in the Makefile, not pytest's options, because mutmut runs pytest without it.

## Layout

- `src/revix_import/core/`: source-agnostic pieces
  - `config.py`: Revix-wide settings from the environment and `.env`; real environment variables win
  - `ids.py`: Base58 and `generate_id`, which must match Revix's deterministic ids
  - `payloads.py`: what each endpoint takes
  - `revix_client.py`: the httpx client, typed errors, and retries
  - `items.py`: what a mapper hands the runner; `media.py`: fetches photos by key under a base URL
  - `runner.py`: sends one object's places, then photos, then the entry, for any `Source`
  - `timezones.py`, `mapping.py` (the CSV mapping file), `report.py` (the end-of-run summary)
- `src/revix_import/sources/klaxon/`: everything Klaxon-specific
  - `cli.py`: the `klaxon` command group; `config.py`: its settings
  - `refs.py`: parses a UUID, Klaxon id, or URI into a kind and UUID
  - `db.py`: read-only queries
  - `models.py`: row types
  - `mapper.py`: rows to payloads, as pure functions
  - `runner.py`: `KlaxonSource`, Klaxon as the core runner's source
- `src/revix_import/sources/wordpress/`: everything WordPress-specific
  - `wxr.py`: reads the export (with `defusedxml`) and finds posts by id, slug, or URL
  - `content.py`: Gutenberg HTML to Markdown, photos to `![alt](attachment:<id>)` lines, map shortcodes to a location
  - `mapper.py`: posts to payloads, as pure functions; `runner.py`: `WordpressSource`
  - `cli.py`: the `wordpress` command group; `config.py`: its export file setting
- `src/revix_import/cli.py`: the Typer app, which mounts each source's group
- `src/revix_import/commands.py`: what every source's commands share: options, settings, exit codes, `run`

Keep source knowledge under `sources/<name>/`. A new source gets its own package there and its own CLI group, and reuses `core/` unchanged where it can.

## Rules that protect data

- **Never write to a source.** Klaxon connections are opened with `default_transaction_read_only=on`; keep every source connection read-only, and keep queries to `SELECT`.
- **`--dry-run` sends nothing to Revix and writes no mapping rows.** It may still read the source, including photos when an overwrite needs their bytes to compute ids.
- **One object is the default.** Bulk needs `--all`, a command with no object is refused, and `--overwrite` works only on a single named object. Don't add a fallback that imports everything.
- **Overwriting an entry never overwrites the places it links**; a place is overwritten only when it is the object named.
- **Ids are part of the contract.** Places and entries use `generate_id(<lowercase UUID text>)`; photos derive theirs from the media id and caption, and overwrite replacements from the entry, the photo's metadata, and its bytes. Changing any derivation makes re-runs create new Revix rows instead of finding the old ones, so treat it as a breaking change: say so, and note in `README.md` what happens to earlier imports.
- **Only public, published, local content of the configured profile** comes across; posts must be top-level. Anything left out is reported, not silently dropped.
- HTTPS is required for Revix. `REVIX_ALLOW_INSECURE_LOOPBACK=true` allows plain HTTP to a loopback dev server only; don't widen it.
- Don't print, log, or commit tokens or database passwords. `.env` and `*.csv` mapping files are gitignored.

## Testing

Work test-first, and mutation-test new code with `make mutate` (or targeted manual mutants) before calling it done.

- **HTTP:** stub with `respx`, both for the Revix client and for media fetches. No test touches the network.
- **Runner:** test with fake db, media, and client objects, not real ones.
- **CLI:** test with Typer's `CliRunner`, including exit codes (0 ok, 1 something failed or Revix refused the token or the source couldn't be reached, 2 a usage or settings mistake).
- **Klaxon database:** `tests/sources/klaxon/test_db.py` runs only when `KLAXON_TEST_DB_URL` names a scratch PostgreSQL database; each run builds `tests/fixtures/klaxon_schema.sql` in its own schema and drops it. That fixture is a trimmed schema-only dump of Klaxon's tables; update it when a query starts using a new table or column.
- **WordPress export:** `tests/fixtures/wordpress_export.xml` is hand-written to mirror a real export's shapes. Never commit a real export; it holds drafts and private posts.
- **Ids:** `tests/fixtures/id_vectors.json` holds input/output pairs captured from Revix's original Elixir implementation. Don't edit them to make a test pass.

## Style

- Ruff (line length 100) and strict mypy over both `src` and `tests`; every function is typed.
- Frozen dataclasses for settings, payloads, and rows. Keep mapping functions pure and push I/O to `db.py`, `media.py`, and the client.
- Commit messages follow Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `test:`) without a scope.
- When behavior a user sees changes (flags, settings, what comes across, exit codes, the mapping file), update `README.md` in the same commit.
