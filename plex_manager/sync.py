from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, replace

from .config import Settings
from .csm import CommonSenseClient
from .models import Collection, LibraryItem, LibrarySection
from .plex import PlexClient

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class _ResolvedItem:
    item: LibraryItem
    rating_age: int | None
    resolved: bool


@dataclass(frozen=True)
class _PipelineFailure:
    error: Exception


class Synchronizer:
    def __init__(self, plex: PlexClient, csm: CommonSenseClient, settings: Settings):
        self.plex = plex
        self.csm = csm
        self.settings = settings

    def run(self) -> None:
        sections = self.plex.sections()
        selected = {
            value.casefold() for value in self.settings.plex_library_sections
        }
        if selected:
            sections = [
                section for section in sections
                if section.title.casefold() in selected or section.key.casefold() in selected
            ]
        if not sections:
            LOG.warning("No movie or TV library sections selected")
            return

        for section in sections:
            self._sync_section(section)

    def _sync_section(self, section: LibrarySection) -> None:
        LOG.info("Scanning Plex library %s (%s)", section.title, section.item_type)
        collections = self.plex.collections(section)
        collection_by_title = {
            collection.title: collection
            for collection in collections
            if collection.item_type == section.item_type
        }
        ratings, unresolved = self._scan_items(section)
        LOG.info("Resolved %d rated items in %s", len(ratings), section.title)

        for level in self.settings.age_levels:
            title = f"{self.settings.collection_prefix} {level}+"
            collection = collection_by_title.get(title)
            if collection is None:
                if self.settings.dry_run:
                    LOG.info("[dry-run] Would create %s in %s", title, section.title)
                    continue
                collection = self.plex.create_collection(section, title)
                collection_by_title[title] = collection
            expected_sort_title = f"!001_{title}"
            if collection.sort_title != expected_sort_title:
                if self.settings.dry_run:
                    LOG.info(
                        "[dry-run] Would set %s sort title to %s",
                        title, expected_sort_title,
                    )
                else:
                    self.plex.update_collection_sort_title(
                        section, collection.rating_key, expected_sort_title,
                    )
                    collection = replace(collection, sort_title=expected_sort_title)
                    collection_by_title[title] = collection

            desired = {
                key for key, age in ratings.items() if age <= level
            }
            # A transient CSM outage must not remove known members. A confirmed
            # cached miss will not be in unresolved and is removed normally.
            desired.update(
                key for key in unresolved if key in collection.member_keys
            )
            to_add = desired - collection.member_keys
            to_remove = collection.member_keys - desired
            LOG.info(
                "%s: %s members, adding %d, removing %d",
                title, len(desired), len(to_add), len(to_remove),
            )
            if self.settings.dry_run:
                continue
            for item_key in sorted(to_add):
                self.plex.add_to_collection(collection.rating_key, item_key)
            for item_key in sorted(to_remove):
                self.plex.remove_from_collection(collection.rating_key, item_key)
            collection_by_title[title] = replace(
                collection,
                member_keys=frozenset(desired),
            )

    def _scan_items(self, section: LibrarySection) -> tuple[dict[str, int], set[str]]:
        """Stream Plex items through a bounded scanner/CSM/updater pipeline."""
        item_queue: queue.Queue[LibraryItem | _PipelineFailure | None] = queue.Queue(
            maxsize=self.settings.pipeline_queue_size
        )
        resolved_queue: queue.Queue[_ResolvedItem | _PipelineFailure | None] = queue.Queue(
            maxsize=self.settings.pipeline_queue_size
        )
        result: dict[str, object] = {}

        def scan() -> None:
            count = 0
            try:
                for item in self.plex.iter_library_items(section):
                    item_queue.put(item)
                    count += 1
                LOG.debug("Scanner finished %s after %d items", section.title, count)
            except Exception as exc:
                LOG.exception("Plex scanner failed for %s", section.title)
                item_queue.put(_PipelineFailure(exc))
            finally:
                item_queue.put(None)

        def resolve() -> None:
            while True:
                message = item_queue.get()
                if message is None:
                    resolved_queue.put(None)
                    return
                if isinstance(message, _PipelineFailure):
                    resolved_queue.put(message)
                    continue
                item = message
                try:
                    rating_age = item.common_sense.age if item.common_sense else None
                    resolved = rating_age is not None
                    LOG.debug(
                        "Item %s (%s, key=%s): Plex CSM age=%s content rating=%s genres=%s",
                        item.title, item.item_type, item.rating_key, rating_age,
                        item.content_rating, item.genres,
                    )
                    if rating_age is None and self._should_lookup(item):
                        LOG.debug("Looking up missing CSM rating for %s", item.title)
                        fetched, resolved = self.csm.lookup_result(item)
                        rating_age = fetched.age if fetched else None
                    elif rating_age is None:
                        LOG.debug("Skipping CSM lookup for %s", item.title)
                        resolved = True
                    resolved_queue.put(_ResolvedItem(item, rating_age, resolved))
                except Exception:
                    # A single bad lookup should not stop the bounded pipeline.
                    LOG.exception("Could not resolve CSM rating for %s", item.title)
                    resolved_queue.put(_ResolvedItem(item, None, False))

        def update() -> None:
            ratings: dict[str, int] = {}
            unresolved: set[str] = set()
            failures: list[Exception] = []
            while True:
                message = resolved_queue.get()
                if message is None:
                    result["ratings"] = ratings
                    result["unresolved"] = unresolved
                    result["failures"] = failures
                    return
                if isinstance(message, _PipelineFailure):
                    failures.append(message.error)
                    continue
                if message.rating_age is not None:
                    ratings[message.item.rating_key] = message.rating_age
                elif not message.resolved:
                    unresolved.add(message.item.rating_key)

        scanner = threading.Thread(target=scan, name=f"plex-scan-{section.key}")
        resolver = threading.Thread(target=resolve, name=f"csm-resolve-{section.key}")
        updater = threading.Thread(target=update, name=f"collection-update-{section.key}")
        scanner.start()
        resolver.start()
        updater.start()
        scanner.join()
        resolver.join()
        updater.join()

        failures = result.get("failures", [])
        if failures:
            raise RuntimeError(f"Library scan failed for {section.title}") from failures[0]
        return result.get("ratings", {}), result.get("unresolved", set())

    def _should_lookup(self, item: LibraryItem) -> bool:
        if not self.settings.csm_enabled or not item.is_movie_or_show:
            return False
        if (item.content_rating or "").strip().upper() == "G":
            return True
        categories = {category.casefold() for category in self.settings.csm_categories}
        return any(
            category in genre.casefold() or genre.casefold() in category
            for genre in item.genres
            for category in categories
        )
