from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> tuple[str, ...]:
    value = os.getenv(name, default)
    return tuple(part.strip() for part in value.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    plex_url: str
    plex_token: str
    plex_library_sections: tuple[str, ...]
    age_levels: tuple[int, ...]
    collection_prefix: str
    interval_seconds: int
    run_once: bool
    dry_run: bool
    cache_path: str
    csm_enabled: bool
    csm_base_url: str
    csm_delay_seconds: float
    csm_timeout_seconds: float
    csm_miss_retry_days: int
    csm_categories: tuple[str, ...]
    log_level: str = "DEBUG"
    log_file: str = "/data/plex-commonsense.log"
    console_log_level: str = "INFO"
    pipeline_queue_size: int = 100

    @classmethod
    def from_environment(cls) -> "Settings":
        plex_url = os.getenv("PLEX_URL", "").strip().rstrip("/")
        plex_token = os.getenv("PLEX_TOKEN", "").strip()
        if not plex_url or not plex_token:
            raise ValueError("PLEX_URL and PLEX_TOKEN must be set")

        levels = tuple(sorted({int(value) for value in _list(
            "CSM_AGE_LEVELS", "4,5,6,7,8,9,10,11,12,13,14,15,16,17,18"
        )}))
        if not levels or any(level < 0 for level in levels):
            raise ValueError("CSM_AGE_LEVELS must contain non-negative ages")

        pipeline_queue_size = int(os.getenv("PIPELINE_QUEUE_SIZE", "100"))
        if pipeline_queue_size < 1:
            raise ValueError("PIPELINE_QUEUE_SIZE must be at least 1")

        return cls(
            plex_url=plex_url,
            plex_token=plex_token,
            plex_library_sections=_list("PLEX_LIBRARY_SECTIONS", ""),
            age_levels=levels,
            collection_prefix=os.getenv("CSM_COLLECTION_PREFIX", "CommonSense").strip(),
            interval_seconds=int(os.getenv("RUN_INTERVAL_SECONDS", "86400")),
            run_once=_bool("RUN_ONCE", False),
            dry_run=_bool("DRY_RUN", False),
            cache_path=os.getenv("CSM_CACHE_PATH", "/data/csm-cache.sqlite3"),
            csm_enabled=_bool("CSM_LOOKUP_ENABLED", True),
            csm_base_url=os.getenv(
                "CSM_BASE_URL", "https://www.commonsensemedia.org"
            ).rstrip("/"),
            csm_delay_seconds=float(os.getenv("CSM_REQUEST_DELAY_SECONDS", "1.0")),
            csm_timeout_seconds=float(os.getenv("CSM_REQUEST_TIMEOUT_SECONDS", "20")),
            csm_miss_retry_days=int(os.getenv("CSM_MISS_RETRY_DAYS", "30")),
            csm_categories=_list(
                "CSM_LOOKUP_CATEGORIES",
                "animation,family,kids,children,educational,holiday,musical",
            ),
            log_level=os.getenv("LOG_LEVEL", "DEBUG").strip().upper(),
            log_file=os.getenv("LOG_FILE", "/data/plex-commonsense.log").strip(),
            console_log_level=os.getenv("CONSOLE_LOG_LEVEL", "INFO").strip().upper(),
            pipeline_queue_size=pipeline_queue_size,
        )
