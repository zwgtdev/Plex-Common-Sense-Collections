import threading

from plex_manager.cache import RatingCache
from plex_manager.models import CommonSenseRating, LibraryItem


def test_cache_round_trip_and_aliases(tmp_path):
    cache = RatingCache(str(tmp_path / "ratings.sqlite"))
    item = LibraryItem("1", "Lucky Duck", "movie", 2014, guids=("imdb://tt3279276",))
    cache.put(item, CommonSenseRating(4, "commonsensemedia.org", "https://example.test"))
    result = cache.get(item, 30)
    assert result is not None and result.age == 4
    cache.close()


def test_cache_can_be_used_by_resolver_thread(tmp_path):
    cache = RatingCache(str(tmp_path / "threaded.sqlite"))
    item = LibraryItem("1", "Threaded", "movie", 2024)
    result = []

    def read_cache():
        result.append(cache.get(item, 30))

    thread = threading.Thread(target=read_cache)
    thread.start()
    thread.join()
    assert result == [None]
    cache.close()
