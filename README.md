# Plex Common Sense Collections

This container scans movie and TV libraries and maintains collections named
`CommonSense 4+`, `CommonSense 5+`, and so on. A collection is a threshold:
an item with a Common Sense Media age of 4 belongs to every configured
collection from `4+` upward.

The scanner first uses the `CommonSenseMedia/AgeRating` element in Plex
metadata. For unrated items that are rated `G` or have a configured child/
family genre, it looks up Common Sense Media, validates the review page, and
stores the result in a local SQLite cache. Discovery falls back to the CSM
review sitemap because the site's search results are client-rendered. Cache
misses are retained for the configured retry period. CSM ratings fetched from
the website are used for collection membership but are not written into Plex
metadata.

## Run With Docker Compose

1. Copy `.env.example` to `.env` and set `PLEX_URL` and `PLEX_TOKEN`.
2. Adjust `PLEX_LIBRARY_SECTIONS` if only selected libraries should be scanned.
3. Start it with `docker compose up -d --build`.

The SQLite cache is stored in `./data` and survives container recreation. The
default scan interval is one day. For an initial test, set `RUN_ONCE=true` or
run `docker compose run --rm plex-commonsense --once --dry-run`.

## Configuration

All configuration is through environment variables. `CSM_AGE_LEVELS` controls
which collections exist. `CSM_LOOKUP_CATEGORIES` is a comma-separated list of
case-insensitive Plex genres that qualify an unrated item for lookup.
Library items are streamed through a bounded pipeline; `PIPELINE_QUEUE_SIZE`
controls its back-pressure queue and defaults to `100`.

Logs are written to Docker stdout and `/data/plex-commonsense.log`. Console
logging defaults to `INFO`; the file defaults to `DEBUG`, including request,
cache, lookup, and reconciliation diagnostics. Use `CONSOLE_LOG_LEVEL` and
`LOG_LEVEL` to configure them independently. The file rotates at 5 MB and
keeps three backups.

Only collections with the exact configured prefix and age suffix are managed.
Other Plex collections are not changed. Managed collections use the Plex sort
title prefix `!001_` so they appear at the top of the collections list. A
temporary CSM network failure does not remove an existing member; a cached,
confirmed miss does.

Common Sense Media is a third-party site. Keep the request delay conservative,
respect its terms and robots policy, and do not use this project to bypass
access controls or rate limits.

## License and Disclaimer

The code is released under the [MIT License](LICENSE). See
[DISCLAIMER.md](DISCLAIMER.md) for third-party service, data accuracy, user
responsibility, and liability information.

## Development

```text
python -m venv .venv
. .venv/bin/activate
pip install -e . pytest
pytest
```
