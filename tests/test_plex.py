import xml.etree.ElementTree as ET

from plex_manager.models import LibrarySection
from plex_manager.plex import PlexClient


def test_plex_request_parses_xml_and_accepts_empty_mutation_response():
    client = object.__new__(PlexClient)
    client.base_url = "http://plex:32400"

    class Response:
        ok = True
        status_code = 200
        text = ""
        content = b""

    class Session:
        def request(self, method, url, **kwargs):
            return Response()

    client.session = Session()
    root = client._request("PUT", "/library/sections/1/all", allow_empty=True)
    assert root.tag == "MediaContainer"


def test_plex_iter_library_items_fetches_details_page_by_page():
    client = object.__new__(PlexClient)
    section = LibrarySection("1", "Movies", "movie")
    partial = ET.fromstring(
        '<MediaContainer><Video ratingKey="7" title="Partial" type="movie"/></MediaContainer>'
    )
    detailed = ET.fromstring(
        '<MediaContainer><Video ratingKey="7" title="Detailed" type="movie" year="2024">'
        '<Genre tag="Family"/></Video></MediaContainer>'
    )

    def request(method, path, **kwargs):
        return partial if path.endswith("/all") else detailed

    client._request = request
    items = list(client.iter_library_items(section))
    assert len(items) == 1
    assert items[0].title == "Detailed"
    assert items[0].genres == ("Family",)


def test_plex_create_collection_sends_sort_title_and_collection_type():
    client = object.__new__(PlexClient)
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return ET.fromstring('<MediaContainer><Directory ratingKey="55"/></MediaContainer>')

    client._request = request
    collection = client.create_collection(LibrarySection("1", "Movies", "movie"), "CommonSense 4+")
    assert collection.rating_key == "55"
    assert calls[0][2]["params"] == {
        "type": 1,
        "title": "CommonSense 4+",
        "titleSort": "!001_CommonSense 4+",
        "smart": 0,
        "sectionId": "1",
    }


def test_plex_add_and_remove_collection_items_use_mutation_requests():
    client = object.__new__(PlexClient)
    client.machine_identifier = "machine"
    calls = []
    client._request = lambda method, path, **kwargs: calls.append((method, path, kwargs))

    client.add_to_collection("55", "7")
    client.remove_from_collection("55", "7")

    assert calls[0][0:2] == ("PUT", "/library/collections/55/items")
    assert calls[0][2]["allow_empty"] is True
    assert "metadata/7" in calls[0][2]["params"]["uri"]
    assert calls[1] == (
        "DELETE", "/library/collections/55/items/7", {"allow_empty": True}
    )
