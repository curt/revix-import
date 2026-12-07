from pathlib import Path

import pytest

from revix_import.core.config import Config, ConfigError, from_env, load_config

FULL = {
    "REVIX_BASE_URL": "https://revix.example/",
    "REVIX_TOKEN": "rvx_secret",
    "KLAXON_DB_URL": "postgresql://klaxon@127.0.0.1:54329/klaxon",
    "KLAXON_PROFILE_ID": "75d5ad05-af00-4ec3-b271-d4c45baf5467",
    "KLAXON_MEDIA_BASE_URL": "https://media.example//",
    "DEFAULT_TZ": "America/Denver",
}


def without(*names: str) -> dict[str, str]:
    return {k: v for k, v in FULL.items() if k not in names}


def test_loads_every_setting_and_trims_trailing_slashes() -> None:
    assert load_config(FULL) == Config(
        revix_base_url="https://revix.example",
        revix_token="rvx_secret",
        klaxon_db_url="postgresql://klaxon@127.0.0.1:54329/klaxon",
        klaxon_profile_id="75d5ad05-af00-4ec3-b271-d4c45baf5467",
        klaxon_media_base_url="https://media.example",
        default_tz="America/Denver",
    )


def test_token_is_optional_and_blank_means_none() -> None:
    assert load_config(without("REVIX_TOKEN")).revix_token is None
    assert load_config({**FULL, "REVIX_TOKEN": "  "}).revix_token is None


def test_default_zone_is_utc() -> None:
    assert load_config(without("DEFAULT_TZ")).default_tz == "UTC"
    assert load_config({**FULL, "DEFAULT_TZ": ""}).default_tz == "UTC"


def test_trims_whitespace_around_values() -> None:
    config = load_config({**FULL, "KLAXON_PROFILE_ID": "  abc \n", "REVIX_TOKEN": " t "})

    assert config.klaxon_profile_id == "abc"
    assert config.revix_token == "t"


def test_names_every_missing_or_blank_setting() -> None:
    env = {**without("REVIX_BASE_URL", "KLAXON_MEDIA_BASE_URL"), "KLAXON_DB_URL": " "}

    with pytest.raises(ConfigError) as error:
        load_config(env)

    assert str(error.value) == (
        "missing settings: REVIX_BASE_URL, KLAXON_DB_URL, KLAXON_MEDIA_BASE_URL"
    )


@pytest.mark.parametrize(
    "name", ["REVIX_BASE_URL", "KLAXON_DB_URL", "KLAXON_PROFILE_ID", "KLAXON_MEDIA_BASE_URL"]
)
def test_each_required_setting_is_required(name: str) -> None:
    with pytest.raises(ConfigError, match=f"missing settings: {name}$"):
        load_config(without(name))


def test_refuses_an_unknown_zone() -> None:
    with pytest.raises(ConfigError, match="DEFAULT_TZ is not a known time zone: Mars/Olympus"):
        load_config({**FULL, "DEFAULT_TZ": "Mars/Olympus"})


def test_config_is_frozen() -> None:
    config = load_config(FULL)

    with pytest.raises(AttributeError):
        config.revix_token = "other"  # type: ignore[misc]


def test_reads_a_dotenv_file_under_the_real_environment(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("".join(f"{k}={v}\n" for k, v in without("REVIX_TOKEN").items()))

    config = from_env(dotenv, environ={"REVIX_TOKEN": "from-env", "DEFAULT_TZ": "Asia/Tokyo"})

    assert config.klaxon_profile_id == FULL["KLAXON_PROFILE_ID"]
    assert config.revix_token == "from-env"
    assert config.default_tz == "Asia/Tokyo"


def test_works_without_a_dotenv_file(tmp_path: Path) -> None:
    assert from_env(tmp_path / "missing.env", environ=FULL) == load_config(FULL)


def test_uses_the_process_environment_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in FULL.items():
        monkeypatch.setenv(name, value)

    assert from_env(tmp_path / "missing.env") == load_config(FULL)


def test_trims_only_slashes_from_base_urls() -> None:
    env = {
        **FULL,
        "REVIX_BASE_URL": "https://revix.example/X/",
        "KLAXON_MEDIA_BASE_URL": "https://media.example/bucketX/",
    }

    config = load_config(env)

    assert config.revix_base_url == "https://revix.example/X"
    assert config.klaxon_media_base_url == "https://media.example/bucketX"


def test_http_requires_explicit_loopback_opt_in() -> None:
    insecure = {**FULL, "REVIX_BASE_URL": "http://127.0.0.1:4000"}
    with pytest.raises(ConfigError, match="HTTPS"):
        load_config(insecure)
    config = load_config({**insecure, "REVIX_ALLOW_INSECURE_LOOPBACK": "true"})
    assert config.allow_insecure_loopback
    assert config.revix_base_url == "http://127.0.0.1:4000"
    with pytest.raises(ConfigError, match="HTTPS"):
        load_config(
            {
                **insecure,
                "REVIX_BASE_URL": "http://revix.test",
                "REVIX_ALLOW_INSECURE_LOOPBACK": "true",
            }
        )
