from pathlib import Path

import pytest

from revix_import.core.config import (
    Config,
    ConfigError,
    from_env,
    load_config,
    read_env,
    required,
)

FULL = {
    "REVIX_BASE_URL": "https://revix.example/",
    "REVIX_TOKEN": "rvx_secret",
    "DEFAULT_TZ": "America/Denver",
}


def without(*names: str) -> dict[str, str]:
    return {k: v for k, v in FULL.items() if k not in names}


def test_loads_every_setting_and_trims_trailing_slashes() -> None:
    assert load_config(FULL) == Config(
        revix_base_url="https://revix.example",
        revix_token="rvx_secret",
        default_tz="America/Denver",
    )


def test_needs_no_source_settings() -> None:
    assert load_config({"REVIX_BASE_URL": "https://revix.example"}).revix_token is None


def test_token_is_optional_and_blank_means_none() -> None:
    assert load_config(without("REVIX_TOKEN")).revix_token is None
    assert load_config({**FULL, "REVIX_TOKEN": "  "}).revix_token is None


def test_default_zone_is_utc() -> None:
    assert load_config(without("DEFAULT_TZ")).default_tz == "UTC"
    assert load_config({**FULL, "DEFAULT_TZ": ""}).default_tz == "UTC"


def test_trims_whitespace_around_values() -> None:
    config = load_config({**FULL, "DEFAULT_TZ": "  UTC \n", "REVIX_TOKEN": " t "})

    assert config.default_tz == "UTC"
    assert config.revix_token == "t"


def test_requires_the_revix_url() -> None:
    for env in (without("REVIX_BASE_URL"), {**FULL, "REVIX_BASE_URL": " "}):
        with pytest.raises(ConfigError, match=r"^missing settings: REVIX_BASE_URL$"):
            load_config(env)


def test_required_trims_and_names_every_missing_or_blank_setting() -> None:
    env = {"A": " a ", "C": " "}

    assert required({"A": " a "}, ("A",)) == {"A": "a"}
    with pytest.raises(ConfigError) as error:
        required(env, ("A", "B", "C"))
    assert str(error.value) == "missing settings: B, C"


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

    assert config.revix_base_url == "https://revix.example"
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


def test_trims_only_slashes_from_the_base_url() -> None:
    config = load_config({**FULL, "REVIX_BASE_URL": "https://revix.example/X/"})

    assert config.revix_base_url == "https://revix.example/X"


def test_read_env_layers_the_environment_over_the_dotenv_file(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("A=file\nB=file\nEMPTY\n")

    assert read_env(dotenv, environ={"B": "env"}) == {"A": "file", "B": "env"}
    assert read_env(tmp_path / "missing.env", environ={"B": "env"}) == {"B": "env"}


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
