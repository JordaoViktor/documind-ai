"""Settings and health endpoint unit tests."""

import pytest
from pydantic import ValidationError

from documind.settings import Settings


def test_settings_defaults_are_local_and_not_paid() -> None:
    settings = Settings()
    assert settings.is_local
    assert settings.allow_paid_providers is False
    assert settings.embedding_dimension == 384


def test_settings_rejects_unknown_log_level() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="LOUD")


def test_settings_secret_fields_are_hidden() -> None:
    settings = Settings(supabase_jwt_secret="super-secret-value")
    assert "super-secret-value" not in repr(settings)
    assert settings.supabase_jwt_secret.get_secret_value() == "super-secret-value"
