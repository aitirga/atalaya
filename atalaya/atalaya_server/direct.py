"""How an app on the Apple TV is told to play a title by itself, without the remote.

A tap on a series should end with its episode playing. The Apple TV opens links
(Home Assistant's play_media with a url), but each app takes them its own way.
What is written here was tried on a real Apple TV (December 2026):

- Disney+ plays an episode from https://www.disneyplus.com/play/<id>, where it
  was left. The id is the one it reports while it plays.
- Crunchyroll's tvOS app refuses web links, and the numbers it reports
  ("EPISODE-910897") lead nowhere. It does open a series by the id of its page
  (crunchyroll://series/GG5H5XQX4), with what to continue in focus: one «select»
  starts the episode the household is on. The id is the one in the address of
  the series on crunchyroll.com, looked up once (guide.crunchyroll_series).
- The Apple TV app opens an episode's page by its canonical id. No key is
  pressed there: the button in focus may be a purchase.
- Netflix refuses links on tvOS and Prime Video was not tried: they just open.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .catalog import fold

APPLE_TV = "com.apple.TVWatchList"
DISNEY = "com.disney.disneyplus"
CRUNCHYROLL = "com.crunchyroll.iphone"

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_CRUNCHYROLL_ID = re.compile(r"[A-Z0-9]{9}")
_CRUNCHYROLL_PAGE = re.compile(
    r"crunchyroll\.com/(?:[a-z]{2}(?:-[a-z0-9]{2,3})?/)?series/([A-Z0-9]{9})(?:/([a-z0-9-]+))?"
)


@dataclass(frozen=True)
class Way:
    link: str
    press: bool = False  # the link lands on the title's page with «continue» in focus: «select» starts it


def slug(text: str) -> str:
    return fold(text).replace(" ", "-")[:60] or "show"


def is_crunchyroll(app: str | None, app_id: str | None = None) -> bool:
    return app_id == CRUNCHYROLL or fold(app) == "crunchyroll"


def crunchyroll_way(ref: str | None) -> Way | None:
    """The series with this page id, started with one «select»."""
    if ref and _CRUNCHYROLL_ID.fullmatch(ref):
        return Way(f"crunchyroll://series/{ref}", press=True)
    return None


def crunchyroll_ref(address: Any, name: str) -> str | None:
    """The series id in the address of a Crunchyroll page, when the page is this series'.

    The address comes from a model that searched the web: one whose words share
    nothing with the name is another series, and is not taken.
    """
    found = _CRUNCHYROLL_PAGE.search(str(address or ""))
    if not found:
        return None
    words = {word for word in fold(name).split() if len(word) > 2}
    whole, page = fold(name).replace(" ", ""), (found[2] or "").replace("-", "")
    if page and words and not (words & set(found[2].split("-")) or whole in page or page in whole):
        return None  # «Dandadan» is /dan-da-dan: the words run together count too
    return found[1]


def way(show: Any, ref: str | None = None) -> Way | None:
    """How a show watched before is put back on by itself; None when its app can only be opened.

    `ref` is what was looked up for it: the id of its series' page, for Crunchyroll.
    """
    content = str(show.content_id or "")
    if show.app_id == DISNEY and _UUID.fullmatch(content):
        return Way(f"https://www.disneyplus.com/play/{content.lower()}")
    if show.app_id == APPLE_TV and content.startswith("umc.cmc."):
        return Way(f"https://tv.apple.com/es/episode/{slug(show.episode_title or show.name)}/{content}")
    if is_crunchyroll(show.app, show.app_id) and show.series:
        return crunchyroll_way(ref)
    return None
