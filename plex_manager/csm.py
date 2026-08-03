from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .cache import RatingCache
from .models import CommonSenseRating, LibraryItem

LOG = logging.getLogger(__name__)
AGE_RE = re.compile(r"^\s*(\d+)(?:\s*(?:\+|-\s*\d+))?\s*$")


class CommonSenseClient:
    def __init__(
        self,
        cache: RatingCache,
        base_url: str = "https://www.commonsensemedia.org",
        delay_seconds: float = 1.0,
        timeout_seconds: float = 20.0,
        miss_retry_days: int = 30,
        session: requests.Session | None = None,
    ):
        self.cache = cache
        self.base_url = base_url.rstrip("/")
        self.delay_seconds = delay_seconds
        self.timeout_seconds = timeout_seconds
        self.miss_retry_days = miss_retry_days
        self.session = session or requests.Session()
        self.session.headers.setdefault(
            "User-Agent", "plex-commonsense-collections/0.1 (+https://github.com/)"
        )
        self._last_request = 0.0
        self._review_urls: tuple[str, ...] | None = None

    def lookup(self, item: LibraryItem) -> CommonSenseRating | None:
        return self.lookup_result(item)[0]

    def lookup_result(self, item: LibraryItem) -> tuple[CommonSenseRating | None, bool]:
        """Return (rating, resolved); false means the remote lookup was unavailable."""
        cached = self.cache.get(item, self.miss_retry_days)
        if cached is not None:
            LOG.debug("Using cached CSM result for %s", item.title)
            return (None if cached is False else cached), True

        try:
            rating = self._lookup_remote(item)
        except requests.RequestException as exc:
            LOG.warning("CSM lookup unavailable for %s: %s", item.title, exc)
            return None, False
        self.cache.put(item, rating)
        LOG.debug("CSM lookup resolved for %s: %s", item.title, rating.age if rating else "no rating")
        return rating, True

    def _lookup_remote(self, item: LibraryItem) -> CommonSenseRating | None:
        review_type = "movie" if item.item_type == "movie" else "tv"
        slug = self._slug(item.title)
        direct_url = f"{self.base_url}/{review_type}-reviews/{slug}"
        LOG.debug("Trying direct CSM review URL for %s: %s", item.title, direct_url)
        try:
            html = self._get(direct_url)
            rating = self.parse_review(html, direct_url, item)
            if rating:
                return rating
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                raise

        query = quote_plus(f"{item.title} {item.year}" if item.year else item.title)
        search_url = f"{self.base_url}/search?search_api_fulltext={query}"
        LOG.debug("Searching CSM for %s: %s", item.title, search_url)
        try:
            search_html = self._get(search_url)
        except requests.RequestException as exc:
            LOG.warning("CSM search failed for %s: %s", item.title, exc)
            raise

        soup = BeautifulSoup(search_html, "html.parser")
        paths = []
        for anchor in soup.select("a[href]"):
            parsed = urlparse(urljoin(self.base_url, anchor["href"]))
            path = parsed.path.rstrip("/")
            if re.fullmatch(r"/(movie|tv)-reviews/[^/]+", path):
                if path not in paths:
                    paths.append(path)
        LOG.debug("Found %d CSM review candidates for %s", len(paths), item.title)

        for path in paths[:10]:
            url = urljoin(self.base_url, path)
            try:
                html = self._get(url)
                rating = self.parse_review(html, url, item)
            except requests.HTTPError as exc:
                if exc.response is None or exc.response.status_code != 404:
                    raise
                continue
            except requests.RequestException as exc:
                LOG.warning("CSM review fetch failed for %s: %s", item.title, exc)
                continue
            if rating:
                return rating

        # The current CSM search page renders results client-side. The review
        # sitemap is the reliable fallback when it returns no links.
        for url in self._sitemap_candidates(item)[:10]:
            try:
                html = self._get(url)
                rating = self.parse_review(html, url, item)
            except requests.HTTPError as exc:
                if exc.response is None or exc.response.status_code != 404:
                    raise
                continue
            if rating:
                return rating
        return None

    def _sitemap_candidates(self, item: LibraryItem) -> list[str]:
        if self._review_urls is None:
            self._review_urls = self._load_review_sitemap()
        expected_type = "movie" if item.item_type == "movie" else "tv"
        expected_slug = self._slug(item.title)
        expected_tokens = set(expected_slug.split("-"))
        if not expected_tokens:
            return []
        scored: list[tuple[float, str]] = []
        for url in self._review_urls:
            path = urlparse(url).path.rstrip("/")
            match = re.fullmatch(r"/(movie|tv)-reviews/([^/]+)", path)
            if not match or match.group(1) != expected_type:
                continue
            slug = match.group(2)
            candidate_tokens = set(slug.split("-"))
            token_coverage = len(expected_tokens & candidate_tokens) / len(expected_tokens)
            score = max(SequenceMatcher(None, expected_slug, slug).ratio(), token_coverage)
            if score >= 0.62:
                scored.append((score, url))
        scored.sort(reverse=True)
        LOG.debug("Found %d sitemap review candidates for %s", len(scored), item.title)
        return [url for _, url in scored]

    def _load_review_sitemap(self) -> tuple[str, ...]:
        index_url = f"{self.base_url}/reviews/sitemap.xml"
        LOG.debug("Loading CSM review sitemap index: %s", index_url)
        root = ET.fromstring(self._get_xml(index_url))
        locations = [element.text for element in root.iter() if element.tag.endswith("loc") and element.text]
        sitemap_pages = [url for url in locations if "sitemap.xml?page=" in url]
        urls: list[str] = []
        for page_url in sitemap_pages:
            page_root = ET.fromstring(self._get_xml(page_url))
            urls.extend(
                element.text for element in page_root.iter()
                if element.tag.endswith("loc") and element.text
            )
        review_urls = tuple(
            url for url in urls
            if re.search(r"/(movie|tv)-reviews/[^/]+/?$", urlparse(url).path)
        )
        LOG.debug("Loaded %d CSM review URLs from sitemap", len(review_urls))
        return review_urls

    @staticmethod
    def _slug(title: str) -> str:
        normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
        return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", normalized.casefold())).strip("-")

    def _get(self, url: str) -> str:
        response = self._request(url)
        if "text/html" not in response.headers.get("Content-Type", "text/html"):
            raise requests.RequestException(f"unexpected content type for {url}")
        return response.text

    def _get_xml(self, url: str) -> bytes:
        return self._request(url).content

    def _request(self, url: str) -> requests.Response:
        wait = self.delay_seconds - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        response = self.session.get(url, timeout=self.timeout_seconds)
        self._last_request = time.monotonic()
        LOG.debug("CSM response %s for %s", response.status_code, url)
        response.raise_for_status()
        return response

    @classmethod
    def parse_review(
        cls, html: str, url: str, item: LibraryItem | None = None
    ) -> CommonSenseRating | None:
        soup = BeautifulSoup(html, "html.parser")
        canonical = soup.select_one('link[rel="canonical"]')
        canonical_url = urljoin(url, canonical.get("href", url)) if canonical else url
        path = urlparse(canonical_url).path
        if not re.fullmatch(r"/(movie|tv)-reviews/[^/]+", path.rstrip("/")):
            return None
        if item and not cls._title_matches(soup, item.title):
            return None

        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or script.get_text())
            except (json.JSONDecodeError, TypeError):
                continue
            for object_data in cls._json_objects(data):
                age = cls._age_from_json(object_data)
                if age is not None:
                    return CommonSenseRating(age, "commonsensemedia.org", canonical_url, str(age))

        settings = soup.select_one('script[data-drupal-selector="drupal-settings-json"]')
        if settings:
            try:
                data = json.loads(settings.string or settings.get_text())
                props = data.get("csm", {}).get("amplitude_props", {})
                age = cls._parse_age(props.get("csm_review_rating_age"))
                if age is not None:
                    return CommonSenseRating(age, "commonsensemedia.org", canonical_url, str(age))
            except (json.JSONDecodeError, TypeError, AttributeError):
                pass
        return None

    @staticmethod
    def _json_objects(value: Any):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from CommonSenseClient._json_objects(child)
        elif isinstance(value, list):
            for child in value:
                yield from CommonSenseClient._json_objects(child)

    @staticmethod
    def _age_from_json(data: dict[str, Any]) -> int | None:
        audience = data.get("audience")
        if isinstance(audience, dict):
            for key in ("suggestedMinAge", "typicalAgeRange"):
                age = CommonSenseClient._parse_age(audience.get(key))
                if age is not None:
                    return age
        return None

    @staticmethod
    def _parse_age(value: Any) -> int | None:
        if value is None:
            return None
        match = AGE_RE.match(str(value).strip())
        return int(match.group(1)) if match else None

    @staticmethod
    def _title_matches(soup: BeautifulSoup, title: str) -> bool:
        wanted = " ".join(title.casefold().split())
        for selector in ("meta[property='og:title']", "h1", "title"):
            element = soup.select_one(selector)
            if not element:
                continue
            actual = " ".join((element.get("content") or element.get_text()).casefold().split())
            if wanted in actual:
                return True
        return False
