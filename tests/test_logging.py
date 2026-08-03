import logging

from plex_manager.config import Settings
from plex_manager.logging_setup import configure_logging


def test_console_info_and_file_debug_levels(tmp_path, capsys):
    log_file = tmp_path / "plex.log"
    settings = Settings(
        plex_url="http://plex", plex_token="token", plex_library_sections=(),
        age_levels=(4,), collection_prefix="CommonSense", interval_seconds=1,
        run_once=True, dry_run=True, cache_path=":memory:", csm_enabled=False,
        csm_base_url="https://example.test", csm_delay_seconds=0,
        csm_timeout_seconds=1, csm_miss_retry_days=1, csm_categories=(),
        log_level="DEBUG", log_file=str(log_file), console_log_level="INFO",
    )
    configure_logging(settings)
    logger = logging.getLogger("test.logging")
    logger.info("visible info")
    logger.debug("file debug")

    assert "visible info" in capsys.readouterr().err
    contents = log_file.read_text()
    assert "visible info" in contents
    assert "file debug" in contents
