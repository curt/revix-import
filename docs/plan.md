# Klaxon → Revix import: implementation plan (phase 1)

## Context

Klaxon content (posts, checkins, places, photos) needs to move into Revix without repeating `revix-migrate`'s database-to-database approach. The design is in `~/Desktop/2026-12-06-klaxon-import-plan.md`. This plan turns that design into concrete work in two repos:

- **revix-dev:** a token-protected import API that writes rows with caller-supplied IDs and original timestamps, and sends nothing to feeds, notifications or federation.
- **revix-import (new, empty, local only):** a Python CLI that reads one public Klaxon object from prod's database, fetches its raw photos from the public S3 bucket, and PUTs everything to that API.

**Prod facts (checked 2026-12-06), from Compose project `klaxoncaminosinnombrecom` on `angele`:**

| What | Count or form |
|---|---|
| Local published public posts | 113, of which 96 have an inline location |
| Local published public checkins | 119 |
| Local places | 103, of which 69 have no `source` text |
| Local post tags | 0 |
| In-scope images | 308, all JPEG or PNG, at most 4.6 MB, all present in S3 |
| Klaxon `uri` column | public URL with Base58 IDs, e.g. `…/posts/9tSm…`, `…/places/XHw…/checkins/2i6F…` |

**Decisions in force:**
- **Selection:** one object per run, given as a UUID, a Base58 ID or a URI. With no object, the CLI refuses to run. Bulk needs `--all`, and `--overwrite` together with `--all` is an error.
- **What's imported:** public objects only. Every place is new, with no OSM matching.
- **Post locations:** `post_places` become `entry_places`, and an inline location becomes a new place.
- **IDs:** `generate_id(lowercase hyphenated UUID text)`, as before.
- **Time zones:** looked up from coordinates in Python, with `--default-tz` as the fallback.
- **Re-runs:** skip by default. Overwriting an entry replaces its images but not its place.
- **Mapping file:** one CSV row per object.
- **Tokens:** import-only, hashed, expiring, revocable.
- **Old importer:** removed.
- **Tags:** dropped from phase 1, since prod has none.

## Part A: Revix (`/Users/curt/Projects/revix-dev`)

Each step gets its own topic branch cut from `main` and its own PR into `main`. Commits use Conventional Commits. Work test-first with mutation testing (tdd-mutation skill), and keep new modules at ≥90% coverage. Run `make tests` mid-task and `make precommit` before committing.

### A1. API tokens

- **Migration `create_api_tokens`:**
  - `id` char(11)
  - `person_uri` text
  - `name` text
  - `token_hash` binary, unique
  - `scopes` text[] (default `{import}`)
  - `expires_at`, `last_used_at`, `revoked_at` (utc)
  - timestamps
- **`lib/revix/api_tokens/api_token.ex`:** schema using `Revix.Schema`, so it gets Base58 IDs.
- **`lib/revix/api_tokens.ex`:**
  - `create_token(scope, attrs)` returns `{:ok, token, plain}`. The plain token is `"rvx_" <> Base.url_encode64(:crypto.strong_rand_bytes(32), padding: false)` and only its SHA-256 is stored. Owner only.
  - `verify_token(plain, required_scope)` returns `{:ok, person}` or `{:error, :invalid | :expired | :revoked | :forbidden}`. It touches `last_used_at` and requires the person to still have the `:owner` role.
  - `revoke_token(scope, id)` and `list_tokens(scope)`.
  - Follow the `*_ok_or_not_found/1` convention, with branches as private multi-clause functions.
- **`lib/revix_web/live/api_tokens_live.ex` + `.html.heex`:** at `/settings/tokens` in the owner `live_session` next to `BlocksLive` (`router.ex:131-132`). Create (name, expiry days, default 30), show the token once, list, revoke. Mirror `blocks_live.ex` for structure.
- **`lib/revix_web/plugs/api_token_auth.ex`:**
  - reads `Authorization: Bearer …`, calls `ApiTokens.verify_token(…, "import")`, and assigns `current_scope` with `Revix.People.Scope.for_person/1`
  - returns JSON 401 (missing or invalid) or 403 (expired, revoked, wrong scope, not owner)
  - rate-limits with `Revix.RateLimiter.hit({:import_api, token_id}, 120, 60_000)` and returns 429 (pattern: `lib/revix_web/sign_in_throttle.ex`)
- **Tests:** `test/revix/api_tokens_test.exs`, `test/revix_web/plugs/api_token_auth_test.exs`, `test/revix_web/live/api_tokens_live_test.exs`, plus `test/support/fixtures/api_tokens_fixtures.ex`.

### A2. `Revix.Imports` domain context

**New changesets**, which reuse the existing private helpers in the same modules:

- **`Entry.import_checkin_changeset/2`**
  - casts `content`, `published_at_utc`, `published_tz`, `starts_at_utc`, `starts_tz`
  - requires all except `content`
  - runs `validate_timezone/2` on both zone fields and `maybe_convert_content_to_html/1`
  - adds a new private helper that derives `*_local` from UTC plus zone
  - calls `set_context/1` only when the context is nil
  - doesn't call `set_published_at` or `validate_starts_at_window`
  - lives in `lib/revix/entries/entry.ex`
- **`Entry.import_post_changeset/2`:** the same for `name`, `content`, `published_at_utc`, `published_tz`.
- **`Place.import_changeset/2`:** `create_changeset/2` plus `content` and `altitude`. It renders `content` with `Revix.Markdown.to_safe_html/1` into `content_html`, which `place_html/show.html.heex:34` already displays.

**`lib/revix/imports.ex`**, with every function taking `(scope, id, attrs, opts)`. Options are `overwrite: boolean` plus injected `uri_fn`/`url_fn`, so there are no `RevixWeb` calls from the domain layer.

- **Common lookup** is a private multi-clause function. Its branches:
  - not found → insert
  - found, `origin: :local`, owned, no overwrite → `{:ok, :skipped, row}`
  - found, owned, overwrite → update and return `{:ok, :overwritten, row}`
  - remote or another author → `{:error, :conflict}`
  - malformed ID → `{:error, :invalid_id}`
- **`put_place`:** inserts `%Place{id:, origin: :local, uri: uri_fn.(id)}`. Build the canonical URL as `Places.put_canonical_url/2` does (make it public, or share it).
- **`put_image`:** attrs carry a `%Plug.Upload{}`.
  - Insert: add an `id` option to `Media.create_image/1`, so it becomes `create_image(attrs, opts \\ [])` and still captures dimensions.
  - Overwrite: delete the stored versions (`Revix.Uploaders.Image.delete/1`) and their dimension rows, update the file with `Image.changeset/2`, then recapture dimensions.
  - Images are authored by `scope.person.uri`.
- **`put_entry`:**
  - Resolve references first: `place_id` (checkin), `place_ids` (post) and `image_ids` must exist, be local and belong to the owner. Otherwise return `{:error, {:missing, kind, id}}`.
  - In one `Repo.transaction`, do the following:
    - insert or update the entry (`type`, `origin: :local`, `author_uri`, `uri_fn.(id)`, and the URL computed the way `create_local_post/5` computes `post_pseudo`)
    - replace `entry_images` in order, using `Media.attach_image_to_entry/3` and `remove_image_from_entry/2`
    - after commit, call `Media.delete_orphaned_images/1` for the images that were dropped
    - for posts, replace `entry_places` using `EntryPlaces.add_place/2` and `remove_place/2`
- **No side effects:** never call `broadcast_feed`, `maybe_enqueue_delivery`, `Events.maybe_notify_subscribers` or companion notifications.
- **Tests:** `test/revix/imports_test.exs` covers:
  - every branch above, ordered images, missing references and malformed IDs
  - original timestamps preserved, `*_local` derived correctly
  - no jobs enqueued (`refute_enqueued` with Oban in `testing: :manual`)
  - nothing on the feed topic (subscribe with `Entries.subscribe_to_feed/0`, then `refute_receive`)
  - Use the existing fixtures in `test/support/fixtures/` (`places_fixtures.ex`, `media_fixtures.ex`, `test.jpg`/`test.png`).

### A3. Import endpoints

- **Router:** add `pipeline :import_api do plug RevixWeb.Plugs.ApiTokenAuth end`, then a `scope "/api/import", RevixWeb` with `pipe_through [:api, :import_api]` and:
  - `put "/places/:id"`
  - `put "/images/:id"` (multipart)
  - `put "/entries/:id"`
- **`lib/revix_web/controllers/import_controller.ex` + `import_json.ex`:**
  - take only the permitted keys from params (never pass raw params)
  - parse ISO-8601 times
  - pass the `RevixWeb.CanonicalRoutes` functions (`place_uri/1`, `place_url/1`, `checkin_uri/1`, `checkin_url/2`, `post_uri/1`, `post_url/1`)
  - map results: 201 created, 200 skipped or overwritten (body `{status, id, uri, url}`), 404 missing reference, 409 conflict, 422 changeset errors or a malformed ID
  - `overwrite` comes from `?overwrite=true`
- **Upload size:** Plug's default multipart limit (8 MB) covers prod's 4.6 MB maximum, so leave `endpoint.ex` unchanged.
- **Tests:** `test/revix_web/controllers/import_controller_test.exs` covers every status code, a multipart upload with `test.jpg`, and an unsupported file type.

### A4. Cleanup and docs

- Delete `lib/revix/import/loader.ex`, `lib/revix/import/id_utils.ex`, their tests, and `contrib/import_*_klaxon_to_revix.sql`.
- Before deleting, copy 5 or more `IdUtils.generate_id/1` input/output pairs into revix-import's test fixtures.
- Add a short "Importing content" section to `README.md` (tokens screen, API, link to revix-import), keeping within ~20% more words.

## Part B: revix-import (`/Users/curt/Projects/revix-import`)

Python 3.14 in a venv: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`.

- **Runtime dependencies:** `typer`, `httpx`, `psycopg[binary]` (v3), `timezonefinder`, `python-dotenv`.
- **Dev dependencies:** `pytest`, `pytest-cov`, `respx`, `ruff`, `mypy`, `mutmut`.
- **Makefile targets:** `test`, `lint`, `format`, `typecheck`, `check` (all of them).
- Work test-first, with ≥90% coverage and mutmut on new modules.

**Layout:**

```
pyproject.toml  Makefile  README.md  .gitignore  .env.example  docs/plan.md
src/revix_import/
  cli.py                      # Typer app; `klaxon` subcommand group
  core/config.py              # env/.env → frozen dataclass
  core/ids.py                 # generate_id(); base58 encode/decode (Bitcoin alphabet)
  core/payloads.py            # PlacePayload, ImagePayload, EntryPayload dataclasses
  core/revix_client.py        # httpx; put_place/put_image/put_entry(overwrite=) → Result; typed errors
  core/timezones.py           # zone_for(lat, lon, default)
  core/mapping.py             # append CSV: source,kind,klaxon_uri,revix_id,revix_uri,revix_url,status
  core/report.py              # counts + skipped-with-reason list, printed at end
  sources/klaxon/refs.py      # parse UUID | Base58 | URI → (kind, uuid); uuid ↔ base58
  sources/klaxon/db.py        # psycopg queries; connection forced read-only
  sources/klaxon/media.py     # fetch raw bytes from KLAXON_MEDIA_BASE_URL/media/{scope}/{b58}/raw.{ext}
  sources/klaxon/mapper.py    # Klaxon rows → payloads (pure functions)
  sources/klaxon/runner.py    # orchestrates one object: places → images → entry; mapping + report
tests/  (mirrors src; fixtures/klaxon_schema.sql, fixtures/id_vectors.json)
```

### B1. Skeleton

- `pyproject.toml` (hatchling, `src` layout, `revix-import` console script).
- Ruff (format and lint, line length 100) and strict mypy settings.
- `.gitignore` (`.venv`, `.env`, `*.csv`), `.env.example`, a README stub.
- `docs/plan.md` holds a copy of this plan.
- **Config:** `REVIX_BASE_URL`, `REVIX_TOKEN`, `KLAXON_DB_URL`, `KLAXON_PROFILE_ID`, `KLAXON_MEDIA_BASE_URL`, `DEFAULT_TZ`.

### B2. Core

- **`ids`:** checked against the `id_vectors.json` pairs captured from Revix in A4. Base58 is checked against the known pair `75d5ad05-af00-4ec3-b271-d4c45baf5467` ↔ `FYweZQaXBEXj9rtNdZdsRG`.
- **`revix_client`:** tested with `respx` for every status code. Errors become `Conflict`, `MissingReference`, `Invalid`, `AuthError`, `RateLimited`.
- **`timezones`:** tested with known coordinates and the fallback.
- **`mapping`:** writes the CSV header once, then appends.

### B3. Klaxon reader and mapper

- **`db`** connects with `options='-c default_transaction_read_only=on'`. Its queries filter on `origin='local' AND status='published' AND visibility='public' AND profile_id=%s`:
  - `get_post(uuid)` with attachments plus media (ordered by `inserted_at`), `post_places` plus places, and the inline `lat`/`lon`/`ele`/`location`
  - `get_checkin(uuid)` with its place and attachments plus media
  - `get_place(uuid)`
  - `list_ids(kind)`, newest first, for `--all`
- **`mapper`** produces these mappings:

  | Klaxon | Revix payload |
  |---|---|
  | `source` | `content` |
  | `title` | `name` |
  | `published_at` | `published_at_utc` |
  | `checked_in_at` | `starts_at_utc` |
  | zone looked up from the checkin's place, or the post's first place or inline location, otherwise `DEFAULT_TZ` | `published_tz` / `starts_tz` |
  | `media.description` | `alt` |
  | the attachment `caption` | `caption` |

  - A post's inline location becomes a place with ID `generate_id(post_uuid)`, name `location` (falling back to `"lat, lon"`), and the post's coordinates.
  - Mime types other than JPEG, PNG, GIF and WebP are skipped and reported.
- **`media`** does an httpx GET with a size check, and returns `(bytes, filename, content_type)`.
- **Tests:**
  - Mapper unit tests on dict fixtures.
  - `db` tests against a throwaway database built from `fixtures/klaxon_schema.sql`, a trimmed `pg_dump --schema-only` of the Klaxon tables in use. They are skipped unless `KLAXON_TEST_DB_URL` is set.
  - `media` is tested with `respx`.

### B4. CLI and runner

```
revix-import klaxon post|checkin|place <uuid|base58|uri> [--overwrite] [--dry-run] [--mapping FILE] [--default-tz TZ]
revix-import klaxon posts|checkins|places --all [--dry-run] [--mapping FILE]
```

- **Argument rules:** the object type must match what the URI says. `--overwrite` is passed through to every PUT for that object, except the place PUT, unless the place itself is the selected object.
- **Run order:** place(s), then images, then the entry. Each object writes its mapping row and report entry.
- **Failures:** a failure stops that object. Under `--all`, the run continues with the next one, and the exit code is non-zero if anything failed.
- **`--dry-run`** reads and maps, prints the payloads (image bytes summarized), and makes no API calls or mapping writes.
- **Tests:** the runner is tested with fake db/media/client objects. CLI argument rules are tested with Typer's `CliRunner`.

### B5. README

Covers setup, config, an SSH tunnel to the prod database (`ssh -L 54329:127.0.0.1:$POSTGRES_PORT angele`, read-only is enforced), creating a token in Revix, examples, and the mapping file format.

## Checkpoints

Every step (A1–A4, B1–B5, and the end-to-end check) ends at a checkpoint:

1. Tests, lint and coverage pass for that step (`make precommit` in revix-dev, `make check` in revix-import).
2. Commit locally on the step's branch (Conventional Commits, with the attribution line).
3. **Stop.** Report what changed, the test and coverage results, and anything unexpected. Then wait.
4. Push a branch or open a PR only after you explicitly approve it. Start the next step only when you say so.

Nothing is pushed without approval. revix-import has no remote, so its checkpoints end at the local commit.

## Order of work

1. A1 and B1/B2 can go in parallel (different repos).
2. A2 → A3, then B3 → B4 against the contract, then a live check against A3.
3. End-to-end verification below, then A4 and B5.

**After approval, before coding:**
- Update the memory note `project_klaxon_import_decisions.md`: tags dropped, venv + pip.
- Save this plan as `revix-import/docs/plan.md`.

## Verification

- **Unit tests:** `make precommit` in revix-dev (coverage ≥90% for `Revix.ApiTokens`, `Revix.Imports`, `ImportController`, the plug and `ApiTokensLive`). `make check` in revix-import. Mutation runs on new modules.
- **End to end against local Revix:**
  1. Start Revix with `set -a; source .env; set +a; mix phx.server`.
  2. Create a token at `/settings/tokens`.
  3. Open a read-only SSH tunnel to the prod Klaxon database.
  4. `revix-import klaxon post <uri of a post with photos + inline location> --dry-run`, and check the payloads.
  5. Run it for real. The post page shows its photos in order, the original date and the linked place. The mapping CSV has a row for it.
  6. Run a checkin with photos the same way. It shows the right place, local time and zone.
  7. Re-run both. Every object reports `skipped`.
  8. Run `--overwrite` on the post. The status is `overwritten`, and the place is untouched.
  9. Confirm side effects. No new `oban_jobs` rows for delivery or notifications, nothing new on the home feed during the run, and no notification emails in `/dev/mailbox`.
  10. Confirm the CLI's refusals: no object given, `--all` with `--overwrite`, and an expired or revoked token (403).
