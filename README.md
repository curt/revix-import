# revix-import

Imports content from another system into [Revix](https://github.com/curt/revix) through its import API. The first source is Klaxon: public posts, check-ins, places, and their photos.

Work in progress; see [docs/plan.md](docs/plan.md).

## Development

```sh
make setup    # create .venv and install with dev tools
make check    # lint, type-check, and test
```

Copy `.env.example` to `.env` and fill it in before running the tool. The Klaxon database tests run only when `KLAXON_TEST_DB_URL` names a scratch PostgreSQL database; `make mutate` needs it exported (`set -a; source .env; set +a`).
