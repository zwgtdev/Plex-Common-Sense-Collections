from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CommonSenseRating:
    age: int
    source: str
    url: str | None = None
    raw_age: str | None = None


@dataclass(frozen=True)
class LibraryItem:
    rating_key: str
    title: str
    item_type: str
    year: int | None = None
    content_rating: str | None = None
    genres: tuple[str, ...] = ()
    guids: tuple[str, ...] = ()
    common_sense: CommonSenseRating | None = None

    @property
    def is_movie_or_show(self) -> bool:
        return self.item_type in {"movie", "show"}


@dataclass(frozen=True)
class LibrarySection:
    key: str
    title: str
    item_type: str


@dataclass(frozen=True)
class Collection:
    rating_key: str
    title: str
    item_type: str
    section_key: str
    member_keys: frozenset[str] = field(default_factory=frozenset)
    sort_title: str | None = None
