import pytest
from pydantic import ValidationError

from app.config import Settings

DB_URL = "postgresql+psycopg://tier0:s3cret-pw@localhost:5432/tier0"


def test_database_url_has_no_default():
    assert Settings.model_fields["database_url"].is_required()


def test_missing_database_url_fails_loudly(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_database_url_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    settings = Settings(_env_file=None)
    assert settings.database_url.get_secret_value() == DB_URL


def test_database_password_is_not_printed(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    settings = Settings(_env_file=None)
    assert "s3cret-pw" not in repr(settings)
    assert "s3cret-pw" not in str(settings)


def test_llm_provider_defaults_to_fake(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert Settings(_env_file=None).llm_provider == "fake"


def test_unknown_llm_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_approval_and_housekeeping_settings_have_safe_defaults(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    settings = Settings(_env_file=None)
    assert settings.approval_ttl_hours == 24
    assert settings.sweep_interval_seconds == 60
    assert settings.recovery_min_age_seconds == 300
    assert settings.background_sweeper is True


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("approval_ttl_hours", 0),  # a request that expires at once could never be approved
        ("approval_ttl_hours", -1),
        ("sweep_interval_seconds", 0),  # a busy loop
        ("recovery_min_age_seconds", 0),  # would mark a tool that is running right now uncertain
        ("recovery_min_age_seconds", 29),  # a tool call can legitimately take this long
    ],
)
def test_a_dangerous_housekeeping_value_is_refused(monkeypatch, field, bad):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: bad})


def test_log_level_defaults_to_info_and_refuses_a_made_up_level(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    assert Settings(_env_file=None).log_level == "INFO"

    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)