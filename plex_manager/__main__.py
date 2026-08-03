from __future__ import annotations

import argparse
import logging
import signal
import time

from .cache import RatingCache
from .config import Settings
from .csm import CommonSenseClient
from .logging_setup import configure_logging
from .plex import PlexClient
from .sync import Synchronizer

LOG = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one scan and exit")
    parser.add_argument("--dry-run", action="store_true", help="do not modify Plex")
    args = parser.parse_args()

    settings = Settings.from_environment()
    if args.once:
        settings = settings.__class__(**{**settings.__dict__, "run_once": True})
    if args.dry_run:
        settings = settings.__class__(**{**settings.__dict__, "dry_run": True})
    configure_logging(settings)
    LOG.debug(
        "Starting with console log level %s, file log level %s, and log file %s",
        settings.console_log_level, settings.log_level, settings.log_file or "disabled",
    )

    cache = RatingCache(settings.cache_path)
    stop = False

    def request_stop(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        while not stop:
            try:
                plex = PlexClient(settings.plex_url, settings.plex_token)
                csm = CommonSenseClient(
                    cache,
                    base_url=settings.csm_base_url,
                    delay_seconds=settings.csm_delay_seconds,
                    timeout_seconds=settings.csm_timeout_seconds,
                    miss_retry_days=settings.csm_miss_retry_days,
                )
                Synchronizer(plex, csm, settings).run()
            except Exception:
                LOG.exception("Collection synchronization failed")
                if settings.run_once:
                    raise
            if settings.run_once:
                break
            LOG.info("Next scan in %d seconds", settings.interval_seconds)
            for _ in range(max(0, settings.interval_seconds)):
                if stop:
                    break
                time.sleep(1)
    finally:
        cache.close()


if __name__ == "__main__":
    main()
