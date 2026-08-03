from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from urllib.parse import urljoin

import requests

from .models import Collection, CommonSenseRating, LibraryItem, LibrarySection

LOG = logging.getLogger(__name__)


class PlexError(RuntimeError):
    pass


class PlexClient:
    def __init__(self, base_url: str, token: str, session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.update({
            "X-Plex-Token": token,
            "X-Plex-Client-Identifier": "plex-commonsense-collections",
            "X-Plex-Product": "Plex Common Sense Collections",
            "Accept": "application/xml",
        })
        self.machine_identifier = self._identity()

    def _request(self, method: str, path: str, **kwargs) -> ET.Element:
        allow_empty = kwargs.pop("allow_empty", False)
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        LOG.debug("Plex request %s %s params=%s", method, path, kwargs.get("params", {}))
        response = self.session.request(method, url, **kwargs)
        LOG.debug("Plex response %s for %s %s", response.status_code, method, path)
        if not response.ok:
            raise PlexError(f"Plex {method} {path} returned {response.status_code}: {response.text[:200]}")
        if allow_empty and not response.content.strip():
            return ET.Element("MediaContainer")
        try:
            return ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise PlexError(f"Plex returned invalid XML for {method} {path}") from exc

    def _identity(self) -> str:
        root = self._request("GET", "/identity")
        identifier = root.attrib.get("machineIdentifier")
        if not identifier:
            raise PlexError("Plex identity did not contain machineIdentifier")
        return identifier

    def sections(self) -> list[LibrarySection]:
        root = self._request("GET", "/library/sections")
        sections = [
            LibrarySection(node.attrib["key"], node.attrib["title"], node.attrib.get("type", ""))
            for node in root.findall("Directory")
            if node.attrib.get("type") in {"movie", "show"}
        ]
        LOG.debug("Plex sections: %s", [(section.key, section.title, section.item_type) for section in sections])
        return sections

    def library_items(self, section: LibrarySection) -> list[LibraryItem]:
        return list(self.iter_library_items(section))

    def iter_library_items(self, section: LibrarySection) -> Iterator[LibraryItem]:
        """Yield detailed library items page-by-page instead of retaining the library."""
        start = 0
        size = 100
        while True:
            root = self._request(
                "GET", f"/library/sections/{section.key}/all",
                params={"X-Plex-Container-Start": start, "X-Plex-Container-Size": size},
            )
            nodes = [node for node in root if node.tag in {"Video", "Directory"}]
            LOG.debug("Plex section %s returned %d items at offset %d", section.title, len(nodes), start)
            items = [
                self._item_from_xml(node)
                for node in nodes
                if node.attrib.get("ratingKey")
            ]
            for item in items:
                try:
                    root = self._request("GET", f"/library/metadata/{item.rating_key}")
                    node = next(
                        (child for child in root if child.attrib.get("ratingKey") == item.rating_key),
                        None,
                    )
                    yield self._item_from_xml(node if node is not None else root[0])
                except (PlexError, IndexError):
                    LOG.warning("Could not read full Plex metadata for %s", item.title)
                    yield item
            if len(nodes) < size:
                break
            start += size

    @staticmethod
    def _item_from_xml(node: ET.Element) -> LibraryItem:
        attrs = node.attrib
        year = None
        try:
            year = int(attrs["year"]) if attrs.get("year") else None
        except ValueError:
            pass
        genres = tuple(child.attrib["tag"] for child in node.findall("Genre") if child.attrib.get("tag"))
        guids = tuple(child.attrib["id"] for child in node.findall("Guid") if child.attrib.get("id"))
        csm = None
        age_node = node.find("./CommonSenseMedia/AgeRating")
        if age_node is not None and age_node.attrib.get("age"):
            try:
                csm = CommonSenseRating(
                    age=int(age_node.attrib["age"]),
                    source="plex",
                    raw_age=age_node.attrib["age"],
                )
            except ValueError:
                pass
        return LibraryItem(
            rating_key=attrs["ratingKey"],
            title=attrs.get("title", ""),
            item_type=attrs.get("type", ""),
            year=year,
            content_rating=attrs.get("contentRating"),
            genres=genres,
            guids=guids,
            common_sense=csm,
        )

    def collections(self, section: LibrarySection) -> list[Collection]:
        root = self._request("GET", f"/library/sections/{section.key}/collections")
        result = []
        for node in root.findall("Directory"):
            if not node.attrib.get("ratingKey"):
                continue
            children = self._request("GET", f"/library/metadata/{node.attrib['ratingKey']}/children")
            members = frozenset(
                child.attrib["ratingKey"]
                for child in children
                if child.attrib.get("ratingKey")
            )
            result.append(Collection(
                node.attrib["ratingKey"], node.attrib.get("title", ""),
                node.attrib.get("subtype", section.item_type), section.key, members,
                node.attrib.get("titleSort"),
            ))
        LOG.debug("Plex section %s collections: %s", section.title, [(item.title, len(item.member_keys)) for item in result])
        return result

    def create_collection(self, section: LibrarySection, title: str) -> Collection:
        root = self._request(
            "POST", "/library/collections",
            params={"type": 1 if section.item_type == "movie" else 2,
                    "title": title, "titleSort": f"!001_{title}",
                    "smart": 0, "sectionId": section.key},
        )
        node = next((child for child in root if child.attrib.get("ratingKey")), root)
        return Collection(
            node.attrib["ratingKey"], title, section.item_type, section.key,
            # Plex creation may accept titleSort but does not consistently
            # persist it; the synchronizer applies it through the edit API.
            sort_title=None,
        )

    def update_collection_sort_title(
        self, section: LibrarySection, collection_key: str, sort_title: str
    ) -> None:
        LOG.debug(
            "Setting Plex collection %s sort title to %s", collection_key, sort_title
        )
        self._request(
            "PUT", f"/library/sections/{section.key}/all",
            params={
                "id": collection_key,
                "type": 18,
                "titleSort.value": sort_title,
                "titleSort.locked": 1,
            },
            allow_empty=True,
        )

    def add_to_collection(self, collection_key: str, item_key: str) -> None:
        uri = f"server://{self.machine_identifier}/com.plexapp.library/library/metadata/{item_key}"
        LOG.debug("Adding Plex item %s to collection %s", item_key, collection_key)
        self._request(
            "PUT", f"/library/collections/{collection_key}/items",
            params={"uri": uri}, allow_empty=True,
        )

    def remove_from_collection(self, collection_key: str, item_key: str) -> None:
        LOG.debug("Removing Plex item %s from collection %s", item_key, collection_key)
        self._request(
            "DELETE", f"/library/collections/{collection_key}/items/{item_key}",
            allow_empty=True,
        )
