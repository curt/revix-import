# revix-import

Imports content from another system into [Revix](https://github.com/curt/revix) through its import API. Two sources so far:

- **Klaxon**: public posts, check-ins, places, and their photos, from its database.
- **WordPress**: published posts with their photos and tags, from an export (WXR) file.

Each object is turned into what Revix's `PUT /api/import/{places,images,entries}/:id` endpoints take and sent under an id derived from its source id, so running the same import twice lands on the same Revix rows. Imported entries keep their original dates and can appear in Revix's public Atom and RSS feeds. Imports send no federation deliveries or notifications.

## Setup

Requires Python 3.14.

```sh
make setup          # creates .venv and installs revix-import into it
cp .env.example .env
```

Then fill in `.env`. Real environment variables win over it. Each source needs only its own settings.

| Setting | What it is |
|---|---|
| `REVIX_BASE_URL` | The Revix site to import into, e.g. `https://revix.example` |
| `REVIX_ALLOW_INSECURE_LOOPBACK` | Set to `true` only for an HTTP development server on loopback. HTTPS is required by default. |
| `REVIX_TOKEN` | An import token from that site (below). Not needed for `--dry-run` |
| `KLAXON_DB_URL` | A PostgreSQL URL for Klaxon's database |
| `KLAXON_PROFILE_ID` | The UUID of the Klaxon profile whose content to import |
| `KLAXON_MEDIA_BASE_URL` | Where Klaxon's media are served, e.g. `https://<bucket>.s3.amazonaws.com` |
| `WORDPRESS_EXPORT_FILE` | A WordPress export file, unless `--file` names one |
| `DEFAULT_TZ` | Zone for anything whose zone can't be found from coordinates (default `UTC`) |

### A Revix token

As the site's owner, open **Settings → API tokens**, give the token a name and a lifetime, and copy it when it's shown; it isn't shown again. Revoke it there when the import is done.

### Reaching Klaxon's database

The tool opens every connection read-only, so it can't change anything in Klaxon. If the database is on another host, forward a local port to it over SSH and point `KLAXON_DB_URL` at that port:

```sh
ssh -N -L 54329:127.0.0.1:<postgres port on the host> <klaxon host>
```

```sh
KLAXON_DB_URL=postgresql://<user>:<password>@127.0.0.1:54329/<database>
```

The profile's UUID is the one on Klaxon's local posts: `select distinct profile_id from posts where origin = 'local'`.

## Importing from Klaxon

One object at a time is the default. Name it by UUID, Klaxon id, or Klaxon URI:

```sh
.venv/bin/revix-import klaxon post https://klaxon.example/posts/Vc7hgEmdPCeaFXkR8rro92 --dry-run
.venv/bin/revix-import klaxon post https://klaxon.example/posts/Vc7hgEmdPCeaFXkR8rro92
.venv/bin/revix-import klaxon checkin https://klaxon.example/places/6p6Md9y52eRt1U8UbJAuGi/checkins/PPE47RKrwtFY9JRZc24sPu
.venv/bin/revix-import klaxon place 6p6Md9y52eRt1U8UbJAuGi
```

Everything of one kind takes `--all`, and nothing less:

```sh
.venv/bin/revix-import klaxon places --all
.venv/bin/revix-import klaxon checkins --all
.venv/bin/revix-import klaxon posts --all
```

- `--dry-run` reads and maps, prints each request it would send to Revix without writing anything there. On an entry overwrite it also reads source photos to compute their replacement IDs.
- `--overwrite` replaces an object Revix already has; without it, that object is skipped. It works only on a single object. Overwriting a check-in or post stages new photo versions and switches the entry's links after those uploads succeed. A rejected overwrite can leave unattached replacements, and existing photos remain intact. Linked places are reused, and a place is overwritten only when it is the one named.
- `--mapping FILE` names the mapping file (default `klaxon-mapping.csv`).
- `--default-tz ZONE` overrides `DEFAULT_TZ` for the run.

A check-in or post sends its places first, then its photos, then itself; a place or photo several objects share is sent once per run. If any part fails, that object stops and the run goes on to the next. At the end the tool prints what it created, skipped, or overwrote, what it left out, and what failed. It exits 0 when nothing failed, 1 when something did (or Revix refused the token, or Klaxon's database couldn't be reached), and 2 for a usage or settings mistake.

### What comes across from Klaxon

- Only the profile's published, public, local objects. Posts must be top-level, not replies.
- Linked places that are outside the profile's public import are omitted from posts and reported. A check-in keeps its required place's name and coordinates, with its description and elevation omitted when the place is outside that import.
- A post's own location becomes a place of its own, named by its location text or its coordinates.
- Times keep their original UTC moment; the zone comes from the check-in's place, or the post's first place or location, else the default.
- Photos are JPEG, PNG, GIF, or WebP; others are left out and listed. Each photo's description becomes its alt text. Attachments that use the same photo with different captions get separate Revix image IDs.

## Importing from WordPress

Export the site from WordPress (**Tools → Export → All content**). Then name a post by id, slug, or URL:

```sh
.venv/bin/revix-import wordpress post skull-mesa-again --file export.xml --dry-run
.venv/bin/revix-import wordpress post https://blog.example/2021/02/07/skull-mesa-again/ --file export.xml
.venv/bin/revix-import wordpress posts --all --file export.xml
```

`--dry-run`, `--overwrite`, `--mapping` (default `wordpress-mapping.csv`), and `--default-tz` work as they do for Klaxon.

### What comes across from WordPress

- Only published posts without a password; drafts, private posts, and pages stay behind.
- The HTML becomes Markdown. Each photo becomes a Revix inline photo where it stood, with its caption; its alt text, or else the attachment's. A featured photo not in the text goes to the gallery.
- Photos must be JPEG, PNG, GIF, or WebP files on the site's own host, fetched over HTTPS from the live site; others are left out and listed.
- Post tags become Revix tags. Categories don't come across.
- A Leaflet map with a marker becomes a place, and its zone the post's zone; otherwise `--default-tz` applies. GPX tracks, maps placed by address, other shortcodes, and reusable blocks are left out and listed.
- Links keep their WordPress URLs, with relative ones made absolute.

## The mapping file

Each object sent appends a row, so the file collects every run:

```csv
source,kind,source_uri,revix_id,revix_uri,revix_url,status
klaxon,place,https://klaxon.example/places/6p6Md9y52eRt1U8UbJAuGi,byWrVJgxTEp,https://revix.example/places/byWrVJgxTEp,https://revix.example/places/byWrVJgxTEp/duomo-di-milano,created
klaxon,image,,fHmyRjQoLCP,,,created
klaxon,checkin,https://klaxon.example/places/6p6Md9y52eRt1U8UbJAuGi/checkins/PPE47RKrwtFY9JRZc24sPu,BiZCQsicnQq,https://revix.example/checkins/BiZCQsicnQq,https://revix.example/checkins/BiZCQsicnQq/duomo-di-milano,created
```

`source` is `klaxon` or `wordpress`. `source_uri` is empty for photos and for places made from a post's location. `status` is `created`, `skipped`, or `overwritten`.

Entries imported by an older version keep their existing photo links until re-imported with `--overwrite`. Place and entry IDs are unchanged.

## Development

```sh
make check    # ruff, strict mypy, and pytest with a 90% coverage floor
make format   # ruff format and fixes
make mutate   # mutmut over src/
```

The Klaxon database tests run only when `KLAXON_TEST_DB_URL` names a scratch PostgreSQL database; each run builds `tests/fixtures/klaxon_schema.sql` in a schema of its own there and drops it after. `make mutate` needs that setting exported (`set -a; source .env; set +a`). The design and its decisions are in [docs/plan.md](docs/plan.md).
