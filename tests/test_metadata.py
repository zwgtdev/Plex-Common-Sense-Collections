import requests

from plex_manager.csm import CommonSenseClient
from plex_manager.plex import PlexClient


class FakeResponse:
    def __init__(self, body, status_code=200, content_type="text/html"):
        self.text = body if isinstance(body, str) else body.decode()
        self.content = body.encode() if isinstance(body, str) else body
        self.status_code = status_code
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.headers = {}
        self.requested = []

    def get(self, url, timeout):
        self.requested.append(url)
        return self.responses[url]


def test_plex_sample_shape_extracts_common_sense_age():
    import xml.etree.ElementTree as ET

    node = ET.fromstring(
        '<Video ratingKey="1" title="Lucky Duck" type="movie" year="2014" '
        'contentRating="G"><Genre tag="Family"/><CommonSenseMedia>'
        '<AgeRating type="official" rating="4" age="4"/></CommonSenseMedia>'
        '<Guid id="imdb://tt3279276"/></Video>'
    )
    item = PlexClient._item_from_xml(node)
    assert item.common_sense is not None
    assert item.common_sense.age == 4
    assert item.genres == ("Family",)


def test_collection_sort_title_uses_plex_edit_endpoint():
    from plex_manager.models import LibrarySection

    client = object.__new__(PlexClient)
    requests = []
    client._request = lambda method, path, **kwargs: requests.append((method, path, kwargs))
    section = LibrarySection("1", "Movies", "movie")
    client.update_collection_sort_title(section, "42", "!001_CommonSense 4+")
    assert requests == [(
        "PUT", "/library/sections/1/all", {
            "params": {
                "id": "42", "type": 18,
                "titleSort.value": "!001_CommonSense 4+",
                "titleSort.locked": 1,
            },
            "allow_empty": True,
        }
    )]


def test_collections_use_subtype_to_identify_existing_media_collections():
    import xml.etree.ElementTree as ET

    from plex_manager.models import LibrarySection

    client = object.__new__(PlexClient)
    collection_root = ET.fromstring(
        '<MediaContainer><Directory ratingKey="42" title="CommonSense 4+" '
        'type="collection" subtype="movie" titleSort="!001_CommonSense 4+"/></MediaContainer>'
    )
    children_root = ET.fromstring(
        '<MediaContainer><Video ratingKey="99"/></MediaContainer>'
    )
    client._request = lambda method, path, **kwargs: (
        collection_root if path.endswith("/collections") else children_root
    )
    collections = client.collections(LibrarySection("1", "Movies", "movie"))
    assert collections[0].item_type == "movie"
    assert collections[0].member_keys == frozenset({"99"})


def test_csm_json_ld_extracts_suggested_min_age():
    html = """
    <html><head>
      <link rel="canonical" href="https://www.commonsensemedia.org/movie-reviews/demo" />
      <meta property="og:title" content="Demo - Parents' Guide &amp; Movie Review" />
      <script type="application/ld+json">
      {"@type":"Movie","name":"Demo","audience":{"suggestedMinAge":"5"}}
      </script>
    </head><body><h1>Demo</h1></body></html>
    """
    rating = CommonSenseClient.parse_review(html, "https://www.commonsensemedia.org/movie-reviews/demo")
    assert rating is not None
    assert rating.age == 5


def test_csm_json_ld_does_not_accept_editorial_star_rating_as_age():
    html = """
    <html><head>
      <link rel="canonical" href="https://www.commonsensemedia.org/movie-reviews/demo" />
      <script type="application/ld+json">
      {"@type":"Movie","name":"Demo","aggregateRating":{"ratingValue":"4"}}
      </script>
    </head><body><h1>Demo</h1></body></html>
    """
    assert CommonSenseClient.parse_review(html, "https://www.commonsensemedia.org/movie-reviews/demo") is None


def test_csm_uses_review_sitemap_when_search_has_no_server_rendered_results(tmp_path):
    base = "https://example.test"
    review_url = f"{base}/movie-reviews/some-movie-special-edition"
    responses = {
        f"{base}/movie-reviews/some-movie": FakeResponse("", 404),
        f"{base}/search?search_api_fulltext=Some+Movie+2024": FakeResponse("<html></html>"),
        f"{base}/reviews/sitemap.xml": FakeResponse(
            f"<sitemapindex><sitemap><loc>{base}/reviews/sitemap.xml?page=1</loc></sitemap></sitemapindex>",
            content_type="application/xml",
        ),
        f"{base}/reviews/sitemap.xml?page=1": FakeResponse(
            f"<urlset><url><loc>{review_url}</loc></url></urlset>",
            content_type="application/xml",
        ),
        review_url: FakeResponse(
            f"""<html><head>
            <link rel=\"canonical\" href=\"{review_url}\" />
            <meta property=\"og:title\" content=\"Some Movie - Parents' Guide\" />
            <script type=\"application/ld+json\">{{\"@type\":\"Movie\",\"name\":\"Some Movie\",\"audience\":{{\"suggestedMinAge\":\"6\"}}}}</script>
            </head></html>""",
        ),
    }
    session = FakeSession(responses)
    from plex_manager.cache import RatingCache
    from plex_manager.models import LibraryItem

    cache = RatingCache(str(tmp_path / "ratings.sqlite"))
    client = CommonSenseClient(cache, base, delay_seconds=0, session=session)
    rating = client.lookup(LibraryItem("1", "Some Movie", "movie", 2024))
    assert rating is not None and rating.age == 6
    assert f"{base}/reviews/sitemap.xml" in session.requested
    cache.close()
