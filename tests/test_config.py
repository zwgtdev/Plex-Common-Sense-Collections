import pytest

from plex_manager.config import Settings


def test_settings_loads_runtime_and_logging_configuration(monkeypatch):
    monkeypatch.setenv("PLEX_URL", "http://plex:32400/")
    monkeypatch.setenv("PLEX_TOKEN", "test-token")
    monkeypatch.setenv("CSM_AGE_LEVELS", "5,4,5")
    monkeypatch.setenv("PIPELINE_QUEUE_SIZE", "25")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("CONSOLE_LOG_LEVEL", "warning")

    settings = Settings.from_environment()

    assert settings.plex_url == "http://plex:32400"
    assert settings.age_levels == (4, 5)
    assert settings.pipeline_queue_size == 25
    assert settings.log_level == "DEBUG"
    assert settings.console_log_level == "WARNING"


def test_settings_rejects_invalid_queue_size(monkeypatch):
    monkeypatch.setenv("PLEX_URL", "http://plex")
    monkeypatch.setenv("PLEX_TOKEN", "test-token")
    monkeypatch.setenv("PIPELINE_QUEUE_SIZE", "0")

    with pytest.raises(ValueError, match="PIPELINE_QUEUE_SIZE"):
        Settings.from_environment()
