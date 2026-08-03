from plex_manager.models import Collection, CommonSenseRating, LibraryItem, LibrarySection
from plex_manager.sync import Synchronizer


class FakePlex:
    def __init__(self):
        self.section = LibrarySection("1", "Movies", "movie")
        self.items = [
            LibraryItem("a", "Young", "movie", common_sense=CommonSenseRating(4, "plex")),
            LibraryItem("b", "Older", "movie", common_sense=CommonSenseRating(5, "plex")),
        ]
        self.current = [Collection("c4", "CommonSense 4+", "movie", "1", frozenset({"old"}))]
        self.created = []
        self.added = []
        self.removed = []
        self.sort_updates = []

    def sections(self):
        return [self.section]

    def library_items(self, _section):
        return self.items

    def iter_library_items(self, _section):
        yield from self.items

    def collections(self, _section):
        return self.current

    def create_collection(self, section, title):
        collection = Collection(f"new-{title}", title, section.item_type, section.key)
        self.current.append(collection)
        self.created.append(title)
        return collection

    def add_to_collection(self, collection_key, item_key):
        self.added.append((collection_key, item_key))

    def remove_from_collection(self, collection_key, item_key):
        self.removed.append((collection_key, item_key))

    def update_collection_sort_title(self, section, collection_key, sort_title):
        self.sort_updates.append((section.key, collection_key, sort_title))


class FakeCsm:
    def lookup_result(self, _item):
        return None, True


def test_sync_reconciles_thresholds_and_removes_stale_members():
    from plex_manager.config import Settings

    settings = Settings(
        plex_url="http://plex", plex_token="token", plex_library_sections=(),
        age_levels=(4, 5), collection_prefix="CommonSense", interval_seconds=1,
        run_once=True, dry_run=False, cache_path=":memory:", csm_enabled=True,
        csm_base_url="https://example.test", csm_delay_seconds=0,
        csm_timeout_seconds=1, csm_miss_retry_days=1, csm_categories=("family",),
    )
    plex = FakePlex()
    Synchronizer(plex, FakeCsm(), settings).run()
    assert ("c4", "a") in plex.added
    assert ("c4", "old") in plex.removed
    assert "CommonSense 5+" in plex.created
    assert ("1", "c4", "!001_CommonSense 4+") in plex.sort_updates
