import pytest

from revix_import.core.config import ConfigError
from revix_import.sources.klaxon.config import KlaxonConfig, load_klaxon_config

FULL = {
    "KLAXON_DB_URL": " postgresql://klaxon@127.0.0.1:54329/klaxon ",
    "KLAXON_PROFILE_ID": "  75d5ad05-af00-4ec3-b271-d4c45baf5467 \n",
    "KLAXON_MEDIA_BASE_URL": "https://media.example/bucketX//",
}


def without(*names: str) -> dict[str, str]:
    return {k: v for k, v in FULL.items() if k not in names}


def test_loads_trimmed_settings_and_trims_slashes_from_the_media_url() -> None:
    assert load_klaxon_config(FULL) == KlaxonConfig(
        db_url="postgresql://klaxon@127.0.0.1:54329/klaxon",
        profile_id="75d5ad05-af00-4ec3-b271-d4c45baf5467",
        media_base_url="https://media.example/bucketX",
    )


def test_names_every_missing_or_blank_setting() -> None:
    env = {**without("KLAXON_MEDIA_BASE_URL"), "KLAXON_DB_URL": " "}

    with pytest.raises(ConfigError) as error:
        load_klaxon_config(env)

    assert str(error.value) == "missing settings: KLAXON_DB_URL, KLAXON_MEDIA_BASE_URL"


@pytest.mark.parametrize("name", list(FULL))
def test_each_setting_is_required(name: str) -> None:
    with pytest.raises(ConfigError, match=rf"^missing settings: {name}$"):
        load_klaxon_config(without(name))


def test_is_frozen() -> None:
    config = load_klaxon_config(FULL)

    with pytest.raises(AttributeError):
        config.db_url = "other"  # type: ignore[misc]
