"""What is live now in the games the house follows.

Twitch: with a Twitch app's client id and secret (dev.twitch.tv, free; the twitch_client_id and
twitch_client_secret options) its Helix API lists the live streams of each game, the most watched
first, in Spanish and English, with the house's favourite channels on top. Without them, the
public preview is used to check favourite channels.

YouTube: each favourite channel's streams tab lists every live video it has on at once (LoL Esports
often streams two leagues, a radio channel several moods), each marked live (no key needed); a page
that does not read as one falls back to the channel's /live address, which leads to one live video.
Its consent page is skipped with the cookie a «reject all» leaves. The same tab shows the streams a
channel has announced («Upcoming», «Scheduled for …»): their ids are given to whoever wants to know
when (creators.py, which reads the hour from each one's own page).

Answers are kept for a minute and a half: the page asks each time it is opened. Thumbnails are
fetched by the server (thumb), from Twitch's and YouTube's image hosts only, so the page loads
nothing from outside.

What was already broadcast (past): the archives of the official channels, to watch a match later.
YouTube lists a channel's finished live streams in a public feed (the playlist «UULV» + the
channel's id, no key needed); Twitch's Helix gives a channel's archives with the app's key. These
are whole broadcasts, named before they began, so their names give no result away.

A tournament on now (esports_tournaments.py tells which) is also looked up on YouTube by its name:
the broadcaster of a Twitch stream often has a YouTube copy too, and casters in other languages run
their own. YouTube's search with its «Live» filter gives what is on; the plain search gives the
finished broadcasts («Streamed 21h ago»). Only videos whose title names the tournament are kept.

What is played today, the tournaments and the results are another matter: the day's briefing
(esports_brief.py), which also serves all of this to the page.
"""

from __future__ import annotations

import asyncio
import html
import itertools
import json
import re
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import aiohttp

from .hub import log

CACHE_SECONDS = 90.0
PAST_SECONDS = 1800.0  # what was broadcast changes a few times a day
ARCHIVE_SLOTS = 4  # searches asked of YouTube at once, whoever asks: a crowd of them gets empty pages
SLIPS_TO_REST = 5  # refused in a row, and the searches stop for a while
REST_SECONDS = 900
PAST_AGAIN_SECONDS = 300.0  # and one of its feeds that failed is asked again this much later
FEED_AGAIN_SECONDS = 0.8  # YouTube's feeds answer 5xx now and then: asked once more after this
PAST_DAYS = 45  # older broadcasts are not offered
MAX_PAST = 12
PAST_PER_CHANNEL = 6
TOKEN_MARGIN_SECONDS = 300.0
MAX_STREAMS = 24
MAX_LIVES_PER_CHANNEL = 8  # a radio channel can have twenty on at once: its most watched
LANGUAGES = ("es", "en")
# Twitch's and YouTube's pictures, the channels' own (creators.py), and the teams' logos of PandaScore.
THUMB_HOSTS = frozenset(
    {
        "static-cdn.jtvnw.net",
        "i.ytimg.com",
        "yt3.googleusercontent.com",
        "yt3.ggpht.com",
        "cdn.pandascore.co",
        "cdn-api.pandascore.co",
        "files.kick.com",  # Kick's channel pictures (kick.py)
        "images.kick.com",  # and its live streams' pictures
        "web.kick.com",  # and its past broadcasts'
    }
)
YOUTUBE_LIVE_BADGE = "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"
YOUTUBE_LIVE_FILTER = "EgJAAQ=="  # the «Live» filter of YouTube's search
SEARCH_LIVE_SECONDS = 240.0  # a tournament's live videos, looked up on YouTube again after this long
MAX_EVENTS = 4  # tournaments of a game looked up on YouTube at once
MAX_PER_EVENT = 6  # live videos (or past broadcasts) of one tournament found by the search
MIN_BROADCAST_SECONDS = 1800  # a finished broadcast shorter than this is a fragment, not a day's broadcast
YOUTUBE_COOKIES = {"SOCS": "CAI", "CONSENT": "PENDING+999"}  # what a «reject all» leaves
# Twitch's picture of a channel's stream, public: the picture while it is live, a redirect to a grey
# placeholder when it is not. Without a Twitch key it says, for each favourite, whether it is live.
TWITCH_PREVIEW = "https://static-cdn.jtvnw.net/previews-ttv/live_user_{login}-1280x720.jpg"
# The pictures come at 1280x720: a card is at most ~400 px wide, so that stays sharp on a 3x screen.
# YouTube has maxresdefault only for videos uploaded in HD: without it, hqdefault (480x360, always there).
YOUTUBE_BEST, YOUTUBE_ALWAYS = "/maxresdefault", "/hqdefault"
MAX_THUMB = 600 * 1024
THUMBS_KEPT = 120
THUMB_SECONDS = 180.0
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass(frozen=True)
class Game:
    """A competition the house can follow. Not every one is a videogame: one without a Twitch category
    (`twitch_id` "") and no Twitch channels lives on YouTube alone, and Twitch is never asked about it."""

    name: str
    twitch_id: str  # Twitch's id of the game (category); "" when it has none
    channels: tuple[str, ...]  # favourite Twitch channels, shown first
    youtube: tuple[str, ...] = ()  # favourite YouTube channels, by their @handle
    archives: tuple[tuple[str, str], ...] = ()  # YouTube channels whose past broadcasts are offered: (@handle, id)
    broadcasters: tuple[str, ...] = ()  # Twitch channels whose archives are offered (the official broadcasts)
    follows: tuple[str, ...] = ()  # the teams or players followed until the house says its own (esports_brief.py)
    sources: str = ""  # where the day's briefing is told to look
    hours: float = 3.0  # how long a match of it lasts when its format does not say
    # Words one of its videos' titles must have (any of them, accents and case aside), for channels that also
    # broadcast other things (EITB: the news, football): what is live and what was broadcast keep only those.
    keywords: tuple[str, ...] = ()
    uploads: bool = False  # its archives are the channels' uploads, not only their finished live streams
    about: str = ""  # what the day's briefing is told of it when it is not a videogame (esports_brief.py)
    # YouTube channels that keep the whole broadcasts of its championships, years of them: (@handle, language).
    # Only searched when a championship is opened (esports_archive.py), never asked on their own.
    library: tuple[tuple[str, str], ...] = ()

    @property
    def on_twitch(self) -> bool:
        """Whether Twitch has anything of it: a category or a favourite channel."""
        return bool(self.twitch_id or self.channels)

    def about_it(self, title: Any) -> bool:
        """Whether a video's title is of this game: always, for a game without keywords."""
        if not self.keywords:
            return True
        said = words(str(title or ""))
        return any(words(word) in said for word in self.keywords)


DEFAULT_GAMES = ("lol", "chess", "sc2")
GAMES: dict[str, Game] = {
    "lol": Game(
        "League of Legends",
        "21779",
        ("les", "lec", "lck", "riotgames", "lolesports", "lvpes", "caedrel"),
        ("@LESESPORTS", "@LEC", "@LCKglobal", "@lolesports"),
        archives=(
            ("@LESESPORTS", "UCREdaAMF06mp7bNjNmUrLqA"),
            ("@LCKglobal", "UCKVlixycWmapnGQ_wht4cHQ"),
            ("@lolesports", "UCvqRdlKsE5Q8mf8YXbdIJLw"),
            ("@LEC", "UCWWZjhmokTbezUQr1kbbEYQ"),
        ),
        library=(
            ("@LESESPORTS", "es"),
            ("@lolesportsla", "es"),
            ("@LVPward", "es"),
            ("@Ibai_Extra", "es"),
            ("@lolesports", "en"),
            ("@LEC", "en"),
            ("@LCKglobal", "en"),
            ("@LPL_English", "en"),
            ("@LCS", "en"),
            ("@EpicSkillshot", "en"),
            ("@Caedrel", "en"),
            ("@lolpacificen", "en"),
            ("@eventvods", "en"),
        ),
        broadcasters=("les", "lec", "lck", "lvpes"),
        follows=("G2 Esports", "Movistar KOI", "T1"),
        sources=(
            "lolesports.com/schedule (LEC, LCK, LPL, LCS, international), LES, regional cups and "
            "off-season events, Liquipedia (liquipedia.net/leagueoflegends), Leaguepedia, lvp.global"
        ),
    ),
    "chess": Game(
        "Ajedrez",
        "743",
        ("chess", "chesscomes", "gmhikaru", "gothamchess", "botezlive"),
        ("@chess", "@ChesscomES", "@GMHikaru"),
        archives=(
            ("@ChesscomES", "UC3Pi-wg_YPjnd3RSEDQ2V8w"),
            ("@chess", "UC5kS0l76kC0xOzMPtOmSFGw"),
        ),
        library=(
            ("@ChesscomESEventos", "es"),
            ("@ChesscomES", "es"),
            ("@FIDE_chess", "en"),
            ("@ChesscomEvents", "en"),
            ("@chess", "en"),
            ("@ChessBaseIndiachannel", "en"),
            ("@STLChessClub", "en"),
            ("@freestyle_chess", "en"),
            ("@tatasteelchesstournament", "en"),
            ("@maestroluison", "es"),
            ("@TakeTakeTakeApp", "en"),
            ("@NorwayChess", "en"),
            ("@EWC_Extra", "en"),
        ),
        follows=("Magnus Carlsen", "Hikaru Nakamura", "Gukesh"),
        sources="chess.com/events, fide.com, lichess.org/broadcast, theweekinchess.com, chessbase.com",
        hours=4.0,
    ),
    "sc2": Game(
        "StarCraft II",
        "490422",
        ("esl_sc2", "wardiii", "harstem", "rotterdam08", "starcraft"),
        ("@WardiTV", "@StarCraft"),
        archives=(("@WardiTV", "UC-kJ4M7QkznEU9nUDepR1Lw"),),
        library=(
            ("@EnkiAlexanderTV", "es"),
            ("@SOOPesports_EN", "en"),
            ("@WardiTV", "en"),
            ("@ReviveSC2", "en"),
            ("@taketv", "en"),
            ("@PiGCasts", "en"),
            ("@esl", "en"),
            ("@ESLArchives", "en"),
            ("@EWC_Extra", "en"),
            ("@StarCraftEsports", "en"),
            ("@WinterStarcraft", "en"),
            ("@CranKyDucklings", "en"),
            ("@ZombieGrub", "en"),
            ("@steadfastsc2", "en"),
        ),
        broadcasters=("esl_sc2", "wardiii"),
        follows=("Serral", "Clem", "Maru"),
        sources=(
            "Liquipedia (liquipedia.net/starcraft2), tl.net calendar, SOOP GSL, WardiTV, "
            "weekly cups, sc2tools.com/live, ESL Pro Tour"
        ),
        hours=2.0,
    ),
    "valorant": Game(
        "VALORANT",
        "516575",
        ("valorant", "valorant_emea"),
        ("@ValorantEsports",),
        archives=(("@ValorantEsports", "UCA1d3HFGFUmkKr2JIUA5Vlw"),),
        library=(
            ("@VALORANTEsportsLA", "es"),
            ("@ValorantEsports", "en"),
            ("@valorant_americas", "en"),
            ("@vctemea", "en"),
            ("@VCTPacific", "en"),
            ("@VALORANTEsportsCN", "en"),
            ("@VALORANTChallengersAmericas", "en"),
        ),
        broadcasters=("valorant",),
        sources="valorantesports.com, vlr.gg",
    ),
    "cs2": Game(
        "Counter-Strike 2",
        "32399",
        ("eslcs", "blastpremier"),
        ("@ESLCS", "@BLASTPremier"),
        archives=(
            ("@BLASTPremier", "UC9k--dE_UE0Faxzgb_DDkYQ"),
            ("@ESLCS", "UCPq2ETz4aAGo2Z-8JisDPIA"),
        ),
        library=(
            ("@Peluso33YT", "es"),
            ("@ESLCS", "en"),
            ("@BLASTPremier", "en"),
            ("@pgl", "en"),
            ("@ESLArchives", "en"),
            ("@BLASTPremierVOD", "en"),
            ("@PGL_VODs", "en"),
            ("@EWC_Extra", "en"),
        ),
        broadcasters=("eslcs", "blastpremier"),
        sources="hltv.org, blast.tv/cs/tournaments, pro.eslgaming.com",
    ),
    "dota2": Game(
        "Dota 2",
        "29595",
        ("dota2ti",),
        ("@dota2",),
        archives=(("@dota2", "UCTQKT5QqO3h7y32G8VzuySQ"),),
        library=(
            ("@americaesportsdota2", "es"),
            ("@dota2", "en"),
            ("@PGL_DOTA2", "en"),
            ("@ESLDota2", "en"),
            ("@BLASTDota", "en"),
            ("@ESLArchives", "en"),
            ("@wxcdota", "en"),
            ("@EWC_Extra", "en"),
        ),
        broadcasters=("dota2ti",),
        sources="dota2.com/esports, Liquipedia Dota 2",
    ),
    "rl": Game(
        "Rocket League",
        "30921",
        ("rocketleague",),
        ("@rlesports",),
        archives=(("@rlesports", "UCdKuPY64fEpI4cdlBSyvEJw"),),
        library=(
            ("@RocketCaliente", "es"),
            ("@rlesports", "en"),
            ("@EWC_Extra", "en"),
            ("@gezzlyrl", "en"),
            ("@joejonrl", "en"),
        ),
        broadcasters=("rocketleague",),
        sources="rocketleague.com, Liquipedia Rocket League",
    ),
    # Not a videogame: Basque improvised sung verse, on YouTube only. The championship (bertso.py) is kept by hand.
    "bertso": Game(
        "Bertsolaritza",
        "",
        (),
        ("@EitbEus",),
        archives=(
            ("@Tartalorentxokoa", "UCBFcadn9GMcGy2hOrdrZsMw"),
            ("@EitbEus", "UCOHCRQDAr9HC5d59XvziJFQ"),
            ("@bertsolaritza", "UCYgqqaJXzI-ZokBrMjkydbQ"),
            ("@berriatb", "UC2hbw0O8Z6v0KHjVcT0XfsQ"),
        ),
        follows=(
            "Maialen Lujanbio",
            "Nerea Ibarzabal",
            "Amets Arzallus",
            "Aitor Mendiluze",
            "Alaia Martin",
            "Beñat Gaztelumendi",
            "Sustrai Colina",
            "Joanes Illarregi",
        ),
        sources="bertsoa.eus, orain.eus/eu/kultura/bertsolaritza, bertsozale.eus, eitb.eus (Hitzetik Hortzera)",
        hours=3.5,
        keywords=("bertso", "txapelket", "finalaurreko", "hitzetik hortzera"),
        uploads=True,
        about=(
            "Bertsolaritza is not a videogame: it is Basque improvised sung verse, judged by a jury. A match is a "
            "saio (a session: a semifinal, a final, a provincial championship's day) where several bertsolaris "
            'sing, never two sides. Give each saio with `title` its phase and place ("Finala · Iruñea"), `a` and '
            '`b` null, `stage` the phase and `format` "Saioa"; name its bertsolaris in the summary. In results, '
            '`a` is the saio\'s winner and `b` the runner-up, `score` their points ("750-746"), `winner` "a". '
            "The Euskal Herriko Bertsolari Txapelketa, every four years, is the top tier; the provincial "
            "championships (Bizkaia, Gipuzkoa, Nafarroa, Araba, Xilaba) are major."
        ),
    ),
}


class EsportsError(ValueError):
    pass


STREAM_HOSTS = frozenset({"twitch.tv", "youtube.com", "youtu.be", "kick.com"})
# How a game is asked for aloud («el briefing de ajedrez»): what is said -> its key.
SAID_GAMES = {
    "lol": "lol",
    "league": "lol",
    "league of legends": "lol",
    "liga de leyendas": "lol",
    "ajedrez": "chess",
    "chess": "chess",
    "sc2": "sc2",
    "starcraft": "sc2",
    "starcraft 2": "sc2",
    "starcraft ii": "sc2",
    "csgo": "cs2",
    "cs go": "cs2",
    "cs 2": "cs2",
    "counter strike": "cs2",
    "dota": "dota2",
    "vct": "valorant",
    "valo": "valorant",
    "rlcs": "rl",
    "bertsolaritza": "bertso",
    "bertsoak": "bertso",
    "bertsos": "bertso",
    "bertsolaris": "bertso",
    "bertsolariak": "bertso",
    "bertsolari": "bertso",
    "bertso txapelketa": "bertso",
    "txapelketa nagusia": "bertso",
    "bertsolari txapelketa": "bertso",
}


def words(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value if not unicodedata.combining(c))))


def said_game(value: Any, catalog: dict[str, Game] | None = None) -> list[str] | None:
    """Only an omitted game means all games. Never fall through to an unrelated broadcast."""
    if value is None:
        return None
    catalog = catalog or GAMES
    term = words(value) if isinstance(value, str) else ""
    for key, game in catalog.items():
        if term and (term in (words(key), words(game.name)) or SAID_GAMES.get(term) == key):
            return [key]
    raise EsportsError("unknown game: search the esports catalog first")


def web_link(value: Any) -> str | None:
    """A web page's address, or None: what the model gives as a link is shown, never run."""
    url = str(value or "").strip()
    if url and "://" not in url and "." in url.split("/")[0]:
        url = f"https://{url}"
    if "\\" in url or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.username is not None or parts.port is not None:
            return None
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or len(url) > 400 or " " in url:
        return None
    return url


def stream_link(value: Any) -> str | None:
    """A Twitch, YouTube or Kick address: the only ones a broadcast may have, since it is opened on the TV's PC."""
    url = web_link(value)
    if url is None:
        return None
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    return "https://" + url.split("://", 1)[1] if host in STREAM_HOSTS else None


def channel_of(url: str | None) -> str:
    """What names a broadcast's channel in its address: «lck» of twitch.tv/lck, «@lolesports» of YouTube's."""
    parts = urlsplit(url or "")
    path = parts.path.strip("/").split("/")
    if path[0] == "watch":
        return "video:" + parse_qs(parts.query).get("v", [""])[0]
    if parts.hostname == "youtu.be":
        return "video:" + path[0]
    if path[0] in ("videos", "channel", "live", "shorts"):
        return "/".join(path[:2])
    return path[0].casefold()


async def read_image(response: aiohttp.ClientResponse) -> bytes:
    """The whole picture, or one byte past MAX_THUMB: `content.read(n)` gives only what has come so far."""
    body = bytearray()
    async for chunk in response.content.iter_chunked(64 * 1024):
        body += chunk
        if len(body) > MAX_THUMB:
            break
    return bytes(body)


def thumb_path(url: str) -> str:
    return f"api/esports/thumb?u={quote(url, safe='')}" if url else ""


def parse_youtube_live(page: str, handle: str) -> dict[str, Any] | None:
    """The live video a channel's /live page leads to, or None when the channel is not live."""
    canonical = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', page)
    if not canonical or not re.search(r'"isLive(?:Now)?":true', page):
        return None
    video = canonical.group(1)
    title = re.search(r'<meta name="title" content="([^"]*)"', page)
    owner = re.search(r'"ownerChannelName":"((?:[^"\\]|\\.)*)"', page)
    viewers = re.search(r'"originalViewCount":"(\d+)"', page)
    return {
        "id": f"yt:{video}",
        "platform": "youtube",
        "channel": handle,
        "name": html.unescape(owner.group(1)) if owner else handle.lstrip("@"),
        "title": html.unescape(title.group(1)) if title else "",
        "viewers": int(viewers.group(1)) if viewers else None,
        "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/maxresdefault_live.jpg"),
        "url": f"https://www.youtube.com/watch?v={video}",
        "live": True,
        "featured": True,
    }


_DATA_MARK = re.compile(r"""ytInitialData(?:["']\])?\s*=\s*(?:JSON\.parse\(\s*)?(?=[{'"])""")
_JS_TEXT = re.compile(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)\"""", re.S)
_JS_ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|(.))", re.S)
_JS_LETTERS = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


def _js_text(text: str) -> str:
    """What a JavaScript string literal says: «\\x7b\\x22a\\x22» as «{"a"»."""

    def one(found: re.Match[str]) -> str:
        code = found[1] or found[2]
        return chr(int(code, 16)) if code else _JS_LETTERS.get(found[3], found[3])

    return _JS_ESCAPE.sub(one, text).encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def youtube_data(page: str) -> dict[str, Any] | None:
    """The data a YouTube page is drawn from (ytInitialData), or None when the page has none. It comes as an
    object, or as an object written inside a text: which one depends on who asks and from where."""
    for mark in _DATA_MARK.finditer(page):
        try:
            if page[mark.end()] == "{":
                data, _ = json.JSONDecoder().raw_decode(page, mark.end())
            elif text := _JS_TEXT.match(page, mark.end()):
                data = json.loads(_js_text(text[1] or text[2] or ""))
            else:
                continue
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def data_seen(page: str) -> str:
    """What a page with no data has where it should be, for the log: enough to learn a new shape from it."""
    title = re.search(r"<title>([^<]{0,60})", page)
    around = [page[m.end() : m.end() + 40] for m in itertools.islice(re.finditer("ytInitialData", page), 3)]
    return f"{len(page)} bytes, title {title[1] if title else None!r}, after its name: {around}"


def _lockups(data: Any) -> Iterator[dict[str, Any]]:
    """Every video card (lockupViewModel) in a page's data, in the order the page shows them."""
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("lockupViewModel"), dict):
                yield node["lockupViewModel"]
                continue
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def count_of(text: Any) -> int | None:
    """«5.7K watching», «1,234 watching», «927K» as a number (YouTube's English, asked with hl=en)."""
    found = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*([KMB])?\b", str(text or ""))
    if not found:
        return None
    number = float(found.group(1).replace(",", ""))
    return int(number * {"K": 1e3, "M": 1e6, "B": 1e9}.get(found.group(2) or "", 1))


def youtube_channel(data: dict[str, Any]) -> dict[str, Any]:
    """Who a channel page belongs to: {name, channel_id, handle, avatar, about}, what it says of each."""
    meta = (data.get("metadata") or {}).get("channelMetadataRenderer") or {}
    vanity = re.search(r"/(@[\w.-]{3,30})$", str(meta.get("vanityChannelUrl") or ""))
    thumbs = (meta.get("avatar") or {}).get("thumbnails") or [{}]
    avatar = str(thumbs[0].get("url") or "")
    uid = str(meta.get("externalId") or "")
    return {
        "name": html.unescape(str(meta.get("title") or ""))[:80] or None,
        "channel_id": uid if re.fullmatch(r"UC[\w-]{22}", uid, re.ASCII) else None,
        "handle": vanity.group(1) if vanity else None,
        "avatar": avatar if urlsplit(avatar).hostname in THUMB_HOSTS else None,
        "about": " ".join(str(meta.get("description") or "").split())[:280] or None,
    }


def _badges(lockup: dict[str, Any]) -> list[dict[str, Any]]:
    """The badges on a card's picture: {badgeStyle, text}, «LIVE», «1:02:03», «Upcoming»."""
    image = (lockup.get("contentImage") or {}).get("thumbnailViewModel") or {}
    return [
        badge.get("thumbnailBadgeViewModel") or {}
        for overlay in image.get("overlays") or []
        for kind in overlay.values()
        if isinstance(kind, dict)
        for badge in [*(kind.get("badges") or []), *(kind.get("thumbnailBadges") or [])]
        if isinstance(badge, dict)
    ]


def _lockup_text(lockup: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """A card's metadata and the parts of its lines under the title («7.8K watching», «Scheduled for …»)."""
    meta = (lockup.get("metadata") or {}).get("lockupMetadataViewModel") or {}
    rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
    parts = [
        str(((part.get("text") or {}).get("content")) or "") for row in rows for part in row.get("metadataParts") or []
    ]
    return meta, parts


def parse_youtube_streams(page: str, handle: str) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    """Every live video a channel's streams tab shows, and the channel; None when the page is not one.

    A card is live when its picture carries the live badge; the ones that ended carry their length.
    """
    data = youtube_data(page)
    return None if data is None else read_youtube_streams(data, handle)


def read_youtube_streams(data: dict[str, Any], handle: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """parse_youtube_streams, from the page's data already read."""
    channel = youtube_channel(data)
    lives: dict[str, dict[str, Any]] = {}
    for lockup in _lockups(data):
        video = str(lockup.get("contentId") or "")
        if not re.fullmatch(r"[\w-]{11}", video, re.ASCII) or f"yt:{video}" in lives:
            continue
        if YOUTUBE_LIVE_BADGE not in {str(badge.get("badgeStyle")) for badge in _badges(lockup)}:
            continue
        meta, parts = _lockup_text(lockup)
        watching = next((part for part in parts if "watching" in part), parts[0] if parts else "")
        lives[f"yt:{video}"] = {
            "id": f"yt:{video}",
            "platform": "youtube",
            "channel": handle,
            "name": channel["name"] or handle.lstrip("@"),
            "title": html.unescape(str((meta.get("title") or {}).get("content") or "")),
            "viewers": count_of(watching),
            "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/maxresdefault_live.jpg"),
            "url": f"https://www.youtube.com/watch?v={video}",
            "live": True,
            "featured": True,
        }
    return sorted(lives.values(), key=lambda item: -(item["viewers"] or 0)), channel


def youtube_upcoming(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The streams a channel's tab announces and has not begun: [{id, title}], in the tab's order.

    Such a card says «Upcoming» on its picture and «Scheduled for …» under its title (asked with hl=en); the
    hour it gives is in YouTube's own zone, not the house's, so it is read from each video's page instead.
    """
    found: dict[str, dict[str, Any]] = {}
    for lockup in _lockups(data):
        video = str(lockup.get("contentId") or "")
        if not re.fullmatch(r"[\w-]{11}", video, re.ASCII) or f"yt:{video}" in found:
            continue
        badges = _badges(lockup)
        if YOUTUBE_LIVE_BADGE in {str(badge.get("badgeStyle")) for badge in badges}:
            continue
        meta, parts = _lockup_text(lockup)
        if not any(str(badge.get("text")) == "Upcoming" for badge in badges) and not any(
            part.startswith("Scheduled for") for part in parts
        ):
            continue
        title = html.unescape(str((meta.get("title") or {}).get("content") or ""))
        found[f"yt:{video}"] = {"id": f"yt:{video}", "title": title}
    return list(found.values())


def _instant(value: Any) -> int | None:
    try:
        return int(datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def broadcast_title(title: str) -> str:
    """A past broadcast's name without what only made sense while it was on («LIVE : …»)."""
    return re.sub(r"^\s*(?:🔴\s*)?(?:LIVE|EN DIRECTO|DIRECTO)\s*[:|-]\s*", "", html.unescape(title), flags=re.I).strip()


def parse_youtube_feed(feed: str, handle: str) -> list[dict[str, Any]]:
    """The finished broadcasts a channel's live-streams feed lists, the newest first.

    The feed also carries the ones announced and not begun (nobody has seen them yet) and the
    vertical copies made for phones: both are left out.
    """
    owner = re.search(r"<author>\s*<name>([^<]*)</name>", feed)
    name = html.unescape(owner.group(1)) if owner else handle.lstrip("@")
    items = []
    for entry in re.findall(r"<entry>(.*?)</entry>", feed, re.S):
        video = re.search(r"<yt:videoId>([\w-]{11})</yt:videoId>", entry)
        title = re.search(r"<title>([^<]*)</title>", entry)
        views = re.search(r'<media:statistics views="(\d+)"', entry)
        start = _instant((re.search(r"<published>([^<]+)</published>", entry) or [None, None])[1])
        if not video or not title or start is None or not views or int(views.group(1)) == 0:
            continue
        named = broadcast_title(title.group(1))
        if not named or re.match(r"vertical\b", named, re.I):
            continue
        items.append(
            {
                "id": f"yt:{video.group(1)}",
                "platform": "youtube",
                "channel": handle,
                "name": name,
                "title": named,
                "start": start,
                "seconds": None,
                "views": int(views.group(1)),
                "thumb": thumb_path(f"https://i.ytimg.com/vi/{video.group(1)}/maxresdefault.jpg"),
                "url": f"https://www.youtube.com/watch?v={video.group(1)}",
            }
        )
    return sorted(items, key=lambda item: -item["start"])


def event_words(name: Any) -> list[str]:
    """The words a video's title must have to be of a tournament: those of its name before any «:» or « - »
    («Stellar Fest 2: Lunar Cup» -> stellar, fest), numbers and short words aside; [] when none is left."""
    head = re.split(r":| [-–|] ", str(name or ""), maxsplit=1)[0]
    found = [word for word in words(head).split() if len(word) >= 3 and not word.isdigit()]
    return found[:4]


def event_query(name: Any) -> str:
    """What YouTube is asked for a tournament: its name before any «:» or « - » («Stellar Fest 2»)."""
    head = re.split(r":| [-–|] ", str(name or ""), maxsplit=1)[0].strip()
    return head[:80] if event_words(head) else ""


def names_event(title: Any, wanted: list[str]) -> bool:
    said = f" {words(str(title or ''))} "
    return bool(wanted) and all(f" {word} " in said for word in wanted)


def _plain(value: Any) -> str:
    """A text of YouTube's page data: its simpleText or its runs."""
    if not isinstance(value, dict):
        return ""
    if "simpleText" in value:
        return str(value["simpleText"])
    return "".join(str(run.get("text") or "") for run in value.get("runs") or [] if isinstance(run, dict))


def _renderers(data: Any) -> Iterator[dict[str, Any]]:
    """Every result of a search page (videoRenderer), in the page's order."""
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("videoRenderer"), dict):
                yield node["videoRenderer"]
                continue
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


AGO_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 30 * 86400, "y": 365 * 86400}


def ago(text: Any, now: float) -> int | None:
    """«Streamed 21h ago», «Streamed 2 days ago», «3 weeks ago» (hl=en) as the moment it was, near enough."""
    found = re.search(r"(\d+)\s*(seconds?|s|minutes?|min|m|hours?|h|days?|d|weeks?|w|months?|mo|years?|y)\b", str(text))
    if not found:
        return None
    unit = found.group(2)
    key = "mo" if unit.startswith("mo") else "m" if unit.startswith("mi") or unit == "m" else unit[0]
    return int(now - int(found.group(1)) * AGO_UNITS[key])


def _about(text: str) -> int:
    """How far off «3 years ago» can be: one of its unit and a half (YouTube rounds down)."""
    now = 10**10
    said = ago(text, now)
    count = int(found.group()) if (found := re.search(r"\d+", text)) else 1
    return int(1.5 * (now - said) / max(count, 1)) if said is not None else 0


def clock_length(text: Any) -> int | None:
    """«6:45:57» as seconds."""
    parts = str(text or "").strip().split(":")
    if not 2 <= len(parts) <= 3 or not all(part.isdigit() for part in parts):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds


def title_language(title: Any) -> str:
    """The language a title says between brackets («[FR] Shin vs Solar»), or ""."""
    found = re.search(r"[\[(]\s*([A-Za-z]{2})\s*[\])]", str(title or ""))
    code = found.group(1).lower() if found else ""
    return {"kr": "ko", "cn": "zh", "jp": "ja", "br": "pt"}.get(code, code)


def parse_youtube_search(data: Any, now: float, uploads: bool = False) -> list[dict[str, Any]]:
    """The live videos and the finished live broadcasts of a YouTube search page, in its order.

    A live one carries the «LIVE» badge and «N watching»; a finished broadcast says «Streamed … ago» and
    its length. Uploads (highlights, recaps), announced streams and short fragments are left out; with
    `uploads`, the long ones are kept too, each row saying whether it was `streamed`, and `about` how far off
    the day it gives can be, in seconds («3 years ago»)."""
    items: dict[str, dict[str, Any]] = {}
    for found in _renderers(data):
        video = str(found.get("videoId") or "")
        if not re.fullmatch(r"[\w-]{11}", video, re.ASCII) or f"yt:{video}" in items:
            continue
        owner = next(iter((found.get("ownerText") or found.get("shortBylineText") or {}).get("runs") or []), {})
        browse = ((owner.get("navigationEndpoint") or {}).get("browseEndpoint")) or {}
        base = str(browse.get("canonicalBaseUrl") or "").lstrip("/")
        uid = str(browse.get("browseId") or "")
        if re.fullmatch(r"@[\w.-]{1,60}", base):
            handle = base
        elif re.fullmatch(r"UC[\w-]{22}", uid):
            handle = f"channel/{uid}"
        elif uploads and owner.get("text"):
            handle = ""  # a video two channels sign has no address of either: its own page says whose it is
        else:
            continue
        title = html.unescape(_plain(found.get("title")))
        badges = {
            str((badge.get("metadataBadgeRenderer") or {}).get("style"))
            for badge in found.get("badges") or []
            if isinstance(badge, dict)
        }
        row = {
            "id": f"yt:{video}",
            "platform": "youtube",
            "channel": handle,
            "name": str(owner.get("text") or handle.lstrip("@")),
            "title": title,
            "url": f"https://www.youtube.com/watch?v={video}",
            "language": title_language(title),
        }
        if "BADGE_STYLE_TYPE_LIVE_NOW" in badges:
            items[row["id"]] = {
                **row,
                "viewers": count_of(_plain(found.get("viewCountText"))),
                "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/maxresdefault_live.jpg"),
                "live": True,
                "featured": False,
            }
            continue
        when = _plain(found.get("publishedTimeText"))
        seconds = clock_length(_plain(found.get("lengthText")))
        start = ago(when, now)
        streamed = when.startswith("Streamed")
        if start is None or not (streamed or uploads) or (seconds or 0) < MIN_BROADCAST_SECONDS:
            continue
        if uploads:
            row |= {"streamed": streamed, "about": _about(when)}
        items[row["id"]] = {
            **row,
            "title": broadcast_title(title),
            "start": start,
            "seconds": seconds,
            "views": count_of(_plain(found.get("viewCountText"))) or 0,
            "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/maxresdefault.jpg"),
        }
    return list(items.values())


def twitch_seconds(duration: Any) -> int | None:
    """Twitch's «3h8m33s» as seconds."""
    found = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", str(duration or ""))
    if not found or not any(found.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in found.groups())
    return hours * 3600 + minutes * 60 + seconds


def twitch_video(video: dict[str, Any]) -> dict[str, Any] | None:
    """One of a Twitch channel's archives, as a past broadcast."""
    start = _instant(video.get("created_at"))
    mark = str(video.get("id") or "")
    if start is None or not mark.isdigit():
        return None
    thumb = str(video.get("thumbnail_url") or "").replace("%{width}", "1280").replace("%{height}", "720")
    login = str(video.get("user_login") or "")
    return {
        "id": f"tv:{mark}",
        "platform": "twitch",
        "channel": login,
        "name": str(video.get("user_name") or login),
        "title": broadcast_title(str(video.get("title") or "")),
        "start": start,
        "seconds": twitch_seconds(video.get("duration")),
        "views": video.get("view_count"),
        "stream_id": str(video.get("stream_id") or "") or None,  # the broadcast it records: still on, maybe
        "thumb": thumb_path(thumb) if urlsplit(thumb).hostname in THUMB_HOSTS else "",
        "url": f"https://www.twitch.tv/videos/{mark}",
    }


def twitch_item(stream: dict[str, Any], featured: set[str]) -> dict[str, Any]:
    login = str(stream.get("user_login") or "")
    thumb = str(stream.get("thumbnail_url") or "").replace("{width}", "1280").replace("{height}", "720")
    return {
        "started": _instant(stream.get("started_at")),  # when it went live
        "category": str(stream.get("game_name") or "") or None,  # what is streamed: a game, «Just Chatting»
        "id": f"tw:{login}",
        "platform": "twitch",
        "channel": login,
        "name": str(stream.get("user_name") or login),
        "title": str(stream.get("title") or ""),
        "viewers": stream.get("viewer_count"),
        "lang": stream.get("language"),
        "thumb": thumb_path(thumb),
        "url": f"https://www.twitch.tv/{login}",
        "live": True,
        "featured": login.lower() in featured,
    }


def channel_item(login: str, live: bool | None = None) -> dict[str, Any]:
    """A favourite Twitch channel without a Twitch key: live or not as its preview says, None when unknown."""
    preview = TWITCH_PREVIEW.format(login=login.lower())
    return {
        "id": f"tw:{login}",
        "platform": "twitch",
        "channel": login,
        "name": login,
        "title": "",
        "viewers": None,
        "thumb": thumb_path(preview) if live else "",
        "url": f"https://www.twitch.tv/{login}",
        "live": live,
        "featured": True,
    }


def arrange(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The favourites that are live first, then the rest of the live streams, the most watched first."""
    seen: set[str] = set()
    unique = [item for item in items if not (item["id"] in seen or seen.add(item["id"]))]
    return sorted(unique, key=lambda item: (not item["live"], not item["featured"], -(item["viewers"] or 0)))


class Esports:
    def __init__(self, client_id: str = "", client_secret: str = "") -> None:
        self.client_id = client_id.strip()
        self.catalog = dict(GAMES)
        self.client_secret = client_secret.strip()
        self._session: aiohttp.ClientSession | None = None
        self._token: tuple[str, float] | None = None
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._thumbs: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}
        self._searches: dict[tuple[str, bool], tuple[float, list[dict[str, Any]]]] = {}
        self._archives: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}
        self._archive_slots = asyncio.Semaphore(ARCHIVE_SLOTS)
        self._slips = 0
        self._rest_until = 0.0
        self._aired: dict[tuple[str, int], list[dict[str, Any]]] = {}  # what each archive had when it last answered
        # The tournaments of a game to look up on YouTube: (game, live) -> [{id, name}]. Set by
        # esports_tournaments.py; live=True wants the ones on now, False also those ended these weeks.
        self.events: Callable[[str, bool], list[dict[str, Any]]] = lambda _game, _live: []

    @property
    def twitch(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=12), headers={"User-Agent": USER_AGENT}
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    def cached(self, key: str, kind: str) -> list[dict[str, Any]]:
        kept = self._cache.get(key if kind == "live" else f"past:{key}")
        return kept[1]["items"] if kept and kept[0] > time.monotonic() else []

    async def _twitch_token(self) -> str:
        if self._token and self._token[1] > time.time():
            return self._token[0]
        params = {"client_id": self.client_id, "client_secret": self.client_secret, "grant_type": "client_credentials"}
        async with self.session().post("https://id.twitch.tv/oauth2/token", params=params) as response:
            if response.status != 200:
                raise EsportsError(f"Twitch refused the app's key ({response.status})")
            data = await response.json()
        self._token = (
            str(data["access_token"]),
            time.time() + float(data.get("expires_in", 3600)) - TOKEN_MARGIN_SECONDS,
        )
        return self._token[0]

    async def _helix(self, params: list[tuple[str, str]], what: str = "streams") -> list[dict[str, Any]]:
        body = await self._helix_body(params, what)
        if body is None:
            raise EsportsError("Twitch answered 404")
        return list(body.get("data") or [])

    async def _helix_body(self, params: list[tuple[str, str]], what: str) -> dict[str, Any] | None:
        """Helix's whole answer (its data and its pagination cursor); None when Twitch has nothing there (404),
        as a channel without a schedule."""
        headers = {"Client-Id": self.client_id, "Authorization": f"Bearer {await self._twitch_token()}"}
        async with self.session().get(f"https://api.twitch.tv/helix/{what}", params=params, headers=headers) as answer:
            if answer.status == 401:
                self._token = None
            if answer.status == 404:
                return None
            if answer.status != 200:
                raise EsportsError(f"Twitch answered {answer.status}")
            body = await answer.json()
            return body if isinstance(body, dict) else {}

    async def _twitch_live(self, game: Game) -> list[dict[str, Any]]:
        featured = {login.lower() for login in game.channels}
        top = [("game_id", game.twitch_id), ("first", str(MAX_STREAMS)), *(("language", lang) for lang in LANGUAGES)]
        mine = [("user_login", login) for login in game.channels]

        async def none() -> list[dict[str, Any]]:
            return []

        # Helix asked with no channel at all lists the whole of Twitch: each half is asked only when it has something.
        favourites, category = await asyncio.gather(
            self._helix(mine) if mine else none(), self._helix(top) if game.twitch_id else none()
        )
        if not game.twitch_id:
            return [twitch_item(s, featured) for s in favourites]
        # A favourite channel counts here only while it streams this game.
        streams = [s for s in favourites if str(s.get("game_id")) == game.twitch_id] + category
        return [twitch_item(stream, featured) for stream in streams]

    async def _twitch_preview(self, login: str) -> dict[str, Any]:
        """A favourite channel, live or not, from its public preview (kept as its thumbnail when live)."""
        url = TWITCH_PREVIEW.format(login=login.lower())
        async with self.session().get(url, allow_redirects=False) as response:
            kind = response.headers.get("Content-Type", "").split(";")[0]
            if response.status in (301, 302, 303, 307, 308):
                return channel_item(login, live=False)
            if response.status != 200 or not kind.startswith("image/"):
                return channel_item(login)
            body = await read_image(response)
        if len(body) <= MAX_THUMB:
            self._keep_thumb(url, body, kind)
        return channel_item(login, live=True)

    async def youtube_streams(self, handle: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Every live video of a channel (its streams tab), and who the channel is; ([], {}) when the tab
        does not read and its /live address leads nowhere. `handle` is an @handle or channel/UC…

        With the tab read, who the channel is also says `lives`, the ids of every video it has on (more than
        the ones given), and `upcoming`, the streams it announces (youtube_upcoming)."""
        headers = {"Accept-Language": "en-US,en;q=0.9"}
        url = f"https://www.youtube.com/{handle}/streams"
        async with self.session().get(url, params={"hl": "en"}, cookies=YOUTUBE_COOKIES, headers=headers) as answer:
            if answer.status == 404:
                return [], {}  # no such channel
            if answer.status != 200:
                raise EsportsError(f"YouTube answered {answer.status}")
            data = youtube_data(await answer.text())
        if data is not None:
            lives, channel = read_youtube_streams(data, handle)
            extra = {"lives": [one["id"] for one in lives], "upcoming": youtube_upcoming(data)}
            return lives[:MAX_LIVES_PER_CHANNEL], {**channel, **extra}
        async with self.session().get(f"https://www.youtube.com/{handle}/live", cookies=YOUTUBE_COOKIES) as answer:
            if answer.status != 200:
                raise EsportsError(f"YouTube answered {answer.status}")
            one = parse_youtube_live(await answer.text(), handle)
        return ([one] if one else []), {}

    async def channel_videos(self, handle: str) -> list[dict[str, Any]]:
        """Resolve a YouTube channel on demand, including live videos missed by the streams tab."""
        if not isinstance(handle, str) or not re.fullmatch(r"@[\w.-]{1,60}|channel/UC[\w-]{22}", handle):
            raise EsportsError("invalid_channel")
        items, meta = await self.youtube_streams(handle)
        if items or not meta:
            return items
        async with self.session().get(f"https://www.youtube.com/{handle}/live", cookies=YOUTUBE_COOKIES) as response:
            if response.status != 200:
                raise EsportsError("provider_unavailable")
            one = parse_youtube_live(await response.text(), handle)
            return [one] if one else []

    async def _youtube_live(self, handle: str) -> list[dict[str, Any]]:
        return (await self.youtube_streams(handle))[0]

    async def youtube_search(self, query: str, live: bool) -> list[dict[str, Any]]:
        """What YouTube's search finds for `query` (parse_youtube_search): with its «Live» filter only what is
        on, without it the finished broadcasts too. Kept a few minutes (live) or half an hour."""
        mark = (query.casefold(), live)
        kept = self._searches.get(mark)
        if kept and kept[0] > time.monotonic():
            return kept[1]
        params = {"search_query": query, "hl": "en", **({"sp": YOUTUBE_LIVE_FILTER} if live else {})}
        headers = {"Accept-Language": "en-US,en;q=0.9"}
        async with self.session().get(
            "https://www.youtube.com/results", params=params, cookies=YOUTUBE_COOKIES, headers=headers
        ) as answer:
            if answer.status != 200:
                raise EsportsError(f"YouTube's search answered {answer.status}")
            page = await answer.text()
        data = youtube_data(page)
        items = parse_youtube_search(data, time.time()) if data is not None else []
        if data is None:  # YouTube changed its page: say so, or the tournaments' videos go missing unseen
            log.warning("esports: YouTube's search page for %r has no data: %s", query, data_seen(page))
        if len(self._searches) > 40:
            self._searches = {k: v for k, v in self._searches.items() if v[0] > time.monotonic()}
        self._searches[mark] = (time.monotonic() + (SEARCH_LIVE_SECONDS if live else PAST_SECONDS), items)
        return items

    async def youtube_archive(self, query: str, handle: str = "") -> list[dict[str, Any]]:
        """The long videos YouTube finds for `query`, in everything or inside one channel (`handle`), however old:
        finished broadcasts and uploads of half an hour or more. Kept half an hour, also when there are none."""
        mark = (handle.casefold(), query.casefold())
        kept = self._archives.get(mark)
        if kept and kept[0] > time.monotonic():
            return kept[1]
        async with self._archive_slots:
            if self.youtube_rests():
                raise EsportsError("YouTube asked for a rest")
            try:
                async with asyncio.timeout(12):
                    return await self._ask_archive(mark, query, handle)
            except EsportsError:  # refused, or a page with nothing in it: too many searches at once
                self._slips += 1
                if self._slips >= SLIPS_TO_REST:
                    self._rest_until, self._slips = time.monotonic() + REST_SECONDS, 0
                    log.warning("esports: YouTube stopped answering searches; none for %d minutes", REST_SECONDS // 60)
                raise

    def youtube_rests(self) -> bool:
        """Whether YouTube stopped answering the searches a moment ago, and they wait."""
        return time.monotonic() < self._rest_until

    async def _ask_archive(self, mark: tuple[str, str], query: str, handle: str) -> list[dict[str, Any]]:
        url = f"https://www.youtube.com/{handle}/search" if handle else "https://www.youtube.com/results"
        params = {"query" if handle else "search_query": query, "hl": "en", "gl": "ES"}
        headers = {"Accept-Language": "en-US,en;q=0.9"}
        async with self.session().get(url, params=params, cookies=YOUTUBE_COOKIES, headers=headers) as answer:
            if answer.status == 404:  # the channel has gone
                return []
            if answer.status != 200:
                raise EsportsError(f"YouTube's search answered {answer.status}")
            page = await answer.text()
        data = youtube_data(page)
        if data is None:
            if not self._slips:
                log.warning("esports: YouTube's search page for %r has no data: %s", query, data_seen(page))
            raise EsportsError("YouTube's search page had no data")
        items = [item for item in parse_youtube_search(data, time.time(), uploads=True) if "start" in item]
        self._slips = 0
        if len(self._archives) > 160:
            self._archives = {k: v for k, v in self._archives.items() if v[0] > time.monotonic()}
        self._archives[mark] = (time.monotonic() + PAST_SECONDS, items)
        return items

    async def twitch_archive(self, logins: list[str], since: float, until: float) -> list[dict[str, Any]]:
        """What those Twitch channels broadcast between two moments and still keep (weeks; more when they saved it)."""
        if not self.twitch or not logins:
            return []
        users = await self._helix([("login", login) for login in logins[:20]], "users")

        async def one(user: str) -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            cursor = ""
            for _page in range(4):
                asked = [("user_id", user), ("type", "all"), ("sort", "time"), ("first", "100")]
                body = await self._helix_body([*asked, *([("after", cursor)] if cursor else [])], "videos") or {}
                rows = [item for row in body.get("data") or [] if (item := twitch_video(row))]
                found += [row for row in rows if since <= row["start"] <= until]
                cursor = str((body.get("pagination") or {}).get("cursor") or "")
                if not cursor or not rows or rows[-1]["start"] < since:
                    break
            return found

        results = await asyncio.gather(*(one(str(u["id"])) for u in users if u.get("id")), return_exceptions=True)
        return [item for result in results if isinstance(result, list) for item in result]

    async def _event_videos(self, key: str, game: Game, live: bool) -> list[dict[str, Any]]:
        """The YouTube videos of the game's tournaments on now (live) or these weeks (past), by their names.
        A search that fails loses only its own videos: it is not the game's channels failing."""
        try:
            events = self.events(key, live)[:MAX_EVENTS]
        except (KeyError, TypeError, ValueError) as error:
            log.info("esports %s: no tournaments to look up on YouTube: %s", key, error)
            return []

        async def one(event: dict[str, Any]) -> list[dict[str, Any]]:
            wanted, query = event_words(event.get("name")), event_query(event.get("name"))
            if not query:
                return []
            try:
                async with asyncio.timeout(10):
                    found = await self.youtube_search(query, live)
            except (EsportsError, aiohttp.ClientError, OSError, TimeoutError) as error:
                log.info("esports %s: YouTube's search for %s: %s", key, query, error)
                return []
            kept = [
                {**item, "event": event.get("id")}
                for item in found
                if item.get("live", False) is live
                and names_event(item["title"], wanted)
                and game.about_it(item["title"])
            ][:MAX_PER_EVENT]
            return kept

        results = await asyncio.gather(*(one(event) for event in events))
        return [item for result in results for item in result]

    async def live(self, key: str) -> dict[str, Any]:
        """{game, name, items, twitch: whether Twitch is asked, errors}: what is live now in that game."""
        game = self.catalog.get(key)
        if game is None:
            raise EsportsError(f"unknown game {key!r}")
        async with self._locks.setdefault(key, asyncio.Lock()):
            kept = self._cache.get(key)
            if kept and kept[0] > time.monotonic():
                return kept[1]
            jobs: list[Any] = [self._youtube_live(handle) for handle in game.youtube]
            jobs.append(self._event_videos(key, game, live=True))
            asks_twitch = self.twitch and game.on_twitch
            if asks_twitch:
                jobs.append(self._twitch_live(game))
            else:
                jobs.extend(self._twitch_preview(login) for login in game.channels)
            results = await asyncio.gather(*jobs, return_exceptions=True)
            items: list[dict[str, Any]] = []
            errors = []
            for result in results:
                if isinstance(result, BaseException):
                    log.info("esports %s: %s", key, result)
                    errors.append("provider_unavailable")
                elif isinstance(result, list):
                    # A broad YouTube channel (EITB) is live with other things too: only this game's are kept.
                    items.extend(
                        item for item in result if item["platform"] != "youtube" or game.about_it(item["title"])
                    )
                elif result:
                    items.append(result)
            if not self.twitch or errors:  # a favourite whose preview could not be asked is still offered
                found = {item["id"] for item in items}
                items.extend(channel_item(login) for login in game.channels if f"tw:{login}" not in found)
            answer = {"game": key, "name": game.name, "items": arrange(items), "twitch": asks_twitch, "errors": errors}
            self._cache[key] = (time.monotonic() + CACHE_SECONDS, answer)
            return answer

    async def youtube_feed(self, params: dict[str, str], handle: str) -> list[dict[str, Any]] | None:
        """One of YouTube's public feeds (parse_youtube_feed), asked twice when YouTube stumbles; None when
        there is no such feed."""
        url = "https://www.youtube.com/feeds/videos.xml"
        for last in (False, True):
            async with self.session().get(url, params=params) as response:
                if response.status == 200:
                    return parse_youtube_feed(await response.text(), handle)
                if response.status == 404:
                    return None
                if last or response.status < 500:
                    raise EsportsError(f"YouTube answered {response.status} for {handle}'s broadcasts")
            await asyncio.sleep(FEED_AGAIN_SECONDS)
        return None

    async def _youtube_past(self, handle: str, channel: str, uploads: bool = False) -> list[dict[str, Any]]:
        # The channel's finished live streams (UULV…); for a game kept in uploads (EITB's programmes), all of them.
        lives = {"playlist_id": "UULV" + channel.removeprefix("UC")}
        params = {"channel_id": channel} if uploads else lives
        found = await self.youtube_feed(params, handle)
        if found is None:
            raise EsportsError(f"YouTube has no feed of {handle}'s broadcasts")
        return found

    async def _twitch_past(self, logins: tuple[str, ...]) -> list[dict[str, Any]]:
        users = await self._helix([("login", login) for login in logins], "users")
        asked = [
            self._helix([("user_id", str(user["id"])), ("type", "archive"), ("first", str(PAST_PER_CHANNEL))], "videos")
            for user in users
            if user.get("id")
        ]
        found = await asyncio.gather(*asked, return_exceptions=True)
        items = [
            item
            for videos in found
            if isinstance(videos, list)
            for video in videos
            if (item := twitch_video(video)) and item["title"]
        ]
        if not items and any(isinstance(v, BaseException) for v in found):
            raise EsportsError("Twitch archives unavailable")
        return sorted(items, key=lambda item: -item["start"])

    async def past(self, key: str) -> dict[str, Any]:
        """{game, name, items, errors}: what the game's official channels broadcast these weeks, the newest first."""
        game = self.catalog.get(key)
        if game is None:
            raise EsportsError(f"unknown game {key!r}")
        async with self._locks.setdefault(f"past:{key}", asyncio.Lock()):
            kept = self._cache.get(f"past:{key}")
            if kept and kept[0] > time.monotonic():
                return kept[1]
            jobs: list[Any] = [
                self._youtube_past(handle, channel, uploads=True)
                if game.uploads
                else self._youtube_past(handle, channel)
                for handle, channel in game.archives
            ]
            if self.twitch and game.broadcasters:
                jobs.append(self._twitch_past(game.broadcasters))
            jobs.append(self._event_videos(key, game, live=False))
            results = await asyncio.gather(*jobs, return_exceptions=True)
            items: list[dict[str, Any]] = []
            errors = []
            for place, result in enumerate(results):
                if isinstance(result, BaseException):
                    log.info("esports %s, past broadcasts: %s", key, result)
                    errors.append("provider_unavailable")
                    # What that channel had the last time it answered is still there to watch.
                    items.extend(self._aired.get((key, place), []))
                else:
                    kept_items = [item for item in result if game.about_it(item["title"])][:PAST_PER_CHANNEL]
                    self._aired[(key, place)] = kept_items
                    items.extend(kept_items)
            # What is on now is not past yet: the live list has it.
            on_now = {item["url"] for item in (self._cache.get(key) or (0, {}))[1].get("items") or [] if item["live"]}
            since = time.time() - PAST_DAYS * 86400
            items = list(
                {
                    item["id"]: item
                    for item in items
                    if since <= item["start"] <= time.time() and item["url"] not in on_now
                }.values()
            )
            items.sort(key=lambda item: -item["start"])
            answer = {"game": key, "name": game.name, "items": items[:MAX_PAST], "errors": errors}
            # A look that failed is tried again soon, not in half an hour: at once when it brought nothing.
            keep = PAST_SECONDS if not errors else PAST_AGAIN_SECONDS if items else CACHE_SECONDS
            self._cache[f"past:{key}"] = (time.monotonic() + keep, answer)
            return answer

    async def pick(self, key: str, match: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """The stream to put on for a game when nobody chooses: the broadcast of `match` (the one being played,
        as the day's briefing knows it), else the first one live. {name, url, match}, or None with nothing live."""
        found = await self.live(key)
        live = [item for item in found.get("items") or [] if item.get("live")]
        if match and match.get("channel"):
            versus = f"{match['a']} contra {match['b']}" if match.get("a") and match.get("b") else match.get("title")
            channels = [match["channel"], *(s["url"] for s in match.get("streams", []))]
            wanted_channels = dict.fromkeys(channel_of(url) for url in channels)
            same = next(
                (
                    item
                    for wanted in wanted_channels
                    for item in live
                    if wanted and wanted in (channel_of(item.get("url")), str(item.get("channel") or "").casefold())
                ),
                None,
            )
            return {
                "name": versus or match.get("event"),
                "url": (same or {}).get("url") or match["channel"],
                "match": True,
            }
        if not live:
            return None
        return {"name": live[0].get("name") or live[0].get("channel"), "url": live[0]["url"], "match": False}

    async def thumb(self, url: str) -> tuple[bytes, str]:
        """A stream's thumbnail, from Twitch's or YouTube's image host only, kept a few minutes."""
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in THUMB_HOSTS:
            raise EsportsError("not a thumbnail")
        kept = self._thumbs.get(url)
        if kept and kept[0] > time.monotonic():
            self._thumbs.move_to_end(url)
            return kept[1], kept[2]
        body, kind = await self._fetch_thumb(url)
        if body is None and urlsplit(url).hostname == "i.ytimg.com" and YOUTUBE_BEST in url:
            body, kind = await self._fetch_thumb(url.replace(YOUTUBE_BEST, YOUTUBE_ALWAYS))
        if body is None:
            raise EsportsError("no thumbnail")
        if len(body) > MAX_THUMB:
            raise EsportsError("thumbnail too big")
        self._keep_thumb(url, body, kind)
        return body, kind

    async def _fetch_thumb(self, url: str) -> tuple[bytes | None, str]:
        async with self.session().get(url) as response:
            kind = response.headers.get("Content-Type", "").split(";")[0]
            if response.status != 200 or not kind.startswith("image/"):
                return None, kind
            return await read_image(response), kind

    def _keep_thumb(self, url: str, body: bytes, kind: str) -> None:
        self._thumbs[url] = (time.monotonic() + THUMB_SECONDS, body, kind)
        self._thumbs.move_to_end(url)
        while len(self._thumbs) > THUMBS_KEPT:
            self._thumbs.popitem(last=False)


class DemoEsports(Esports):
    """Invented streams for the demo house: nothing is asked of Twitch or YouTube."""

    _LIVE: dict[str, tuple[tuple[str, str, str, str, int], ...]] = {
        "valorant": (("twitch", "valorant", "VALORANT", "VCT · Playoffs", 32100),),
        "cs2": (("twitch", "eslcs", "ESL Counter-Strike", "ESL · Semifinal", 27100),),
        "dota2": (("twitch", "dota2ti", "Dota 2", "The International", 59000),),
        "rl": (("twitch", "rocketleague", "Rocket League", "RLCS · Final", 23000),),
        "lol": (
            ("twitch", "lvpes", "LVP", "Superliga · Movistar KOI vs Team Heretics · Final", 48210),
            ("twitch", "caedrel", "Caedrel", "Costream de la final de la Superliga", 31400),
            ("youtube", "@lolesports", "LoL Esports", "KeSPA Cup · T1 vs Gen.G", 126500),
        ),
        "chess": (
            ("youtube", "@chess", "Chess.com", "Mundial de Rápidas · Ronda 9 · Carlsen vs Nakamura", 88430),
            ("twitch", "gothamchess", "GothamChess", "Comentando el Mundial de Rápidas", 21750),
        ),
        "sc2": (("twitch", "esl_sc2", "ESL SC2", "ESL Winter Championship · Serral vs Clem", 17890),),
    }

    _PAST: dict[str, tuple[tuple[str, str, str, str, float, float], ...]] = {
        "lol": (
            ("twitch", "lvpes", "LVP", "Superliga · Semifinales · Movistar KOI vs GIANTX Pride", 1, 4.5),
            ("youtube", "@lolesports", "LoL Esports", "KeSPA Cup · Cuartos de final · Día 2", 2, 6.0),
            ("youtube", "@lolesports", "LoL Esports", "KeSPA Cup · Cuartos de final · Día 1", 3, 5.5),
        ),
        "chess": (
            ("youtube", "@chess", "Chess.com", "Mundial de Rápidas · Día 2 · Rondas 5 a 9", 1, 5.0),
            ("youtube", "@chess", "Chess.com", "Mundial de Rápidas · Día 1 · Rondas 1 a 4", 2, 4.0),
        ),
        "sc2": (
            ("twitch", "esl_sc2", "ESL SC2", "ESL Winter Championship · Semifinales", 1, 5.0),
            ("youtube", "@WardiTV", "WardiTV", "Copa de Naciones · Clasificatorio europeo", 2, 6.5),
        ),
        "bertso": (
            ("youtube", "@Tartalorentxokoa", "Tartalo", "Bilboko BERTSO ONENAK (Finalaurrekoa, EHBT 2026)", 6, 0.5),
            ("youtube", "@EitbEus", "eitb", "HITZETIK HORTZERA: Euskal Herriko Bertsolari Txapelketa", 7, 1.0),
        ),
    }

    async def youtube_archive(self, query: str, handle: str = "") -> list[dict[str, Any]]:
        return []  # the demo never asks the sites

    async def twitch_archive(self, logins: list[str], since: float, until: float) -> list[dict[str, Any]]:
        return []

    def _past_items(self, key: str) -> list[dict[str, Any]]:
        now = time.time()
        return [
            {
                "id": f"demo:{key}:{n}",
                "platform": platform,
                "channel": channel,
                "name": name,
                "title": title,
                "start": int(now - days * 86400 - 3 * 3600),
                "seconds": int(hours * 3600),
                "views": 40000 * (n + 1),
                "thumb": "",
                "url": f"https://www.{platform}.{'tv' if platform == 'twitch' else 'com'}/{channel}",
            }
            for n, (platform, channel, name, title, days, hours) in enumerate(self._PAST.get(key, ()))
        ]

    async def past(self, key: str) -> dict[str, Any]:
        game = self.catalog.get(key)
        if game is None:
            raise EsportsError(f"unknown game {key!r}")
        answer = {"game": key, "name": game.name, "items": self._past_items(key), "errors": []}
        self._cache[f"past:{key}"] = (time.monotonic() + PAST_SECONDS, answer)
        return answer

    async def live(self, key: str) -> dict[str, Any]:
        game = self.catalog.get(key)
        if game is None:
            raise EsportsError(f"unknown game {key!r}")
        items = [
            {
                "id": f"{platform[:2]}:{channel}",
                "platform": platform,
                "channel": channel,
                "name": name,
                "title": title,
                "viewers": viewers,
                "thumb": "",
                "url": f"https://www.{platform}.{'tv' if platform == 'twitch' else 'com'}/{channel}",
                "live": True,
                "featured": True,
            }
            for platform, channel, name, title, viewers in self._LIVE.get(key, ())
        ]
        answer = {"game": key, "name": game.name, "items": arrange(items), "twitch": True, "errors": []}
        self._cache[key] = (time.monotonic() + CACHE_SECONDS, answer)
        return answer
