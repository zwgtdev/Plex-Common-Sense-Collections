from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import Settings


def configure_logging(settings: Settings) -> None:
    """Send normal logs to Docker stdout and detailed logs to a rotating file."""
    file_level = getattr(logging, settings.log_level, None)
    console_level = getattr(logging, settings.console_log_level, None)
    if not isinstance(file_level, int):
        raise ValueError(f"Invalid LOG_LEVEL: {settings.log_level}")
    if not isinstance(console_level, int):
        raise ValueError(f"Invalid CONSOLE_LOG_LEVEL: {settings.console_log_level}")

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = []
    stdout_handler = logging.StreamHandler()
    stdout_handler.setLevel(console_level)
    stdout_handler.setFormatter(formatter)
    handlers.append(stdout_handler)

    if settings.log_file:
        log_path = Path(settings.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(file_level)
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    logging.basicConfig(level=min(file_level, console_level), handlers=handlers, force=True)
