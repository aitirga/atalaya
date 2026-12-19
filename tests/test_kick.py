"""Kick's channels in «Canales»: «La Casa de los Gemelos» live, the nights before, following it, and the AI's news."""

from datetime import UTC, datetime

import pytest
from atalaya_server import kick
from atalaya_server.creators import Creators, CreatorsError, checked, sources
from atalaya_server.demo import DemoHub
from atalaya_server.esports import Esports, stream_link
from atalaya_server.pc import video_mark
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_creators import ANA, LEO, FakeAssistant, own
from test_esports import Clock

SLUG = "zonagemelosoficial"
GOOD = "01a26c2c-0168-708c-be28-e96bbeacce2c"  # a broadcast Kick still keeps
GONE = "1530bdd5-f9b3-4bb3-85b8-aab07a2bd5e6"  # one its list names and its page answers 404 for
SHORT = "01a2718b-3818-7f50-bbd9-b0ed68583570"  # one that lasted a second

CHANNEL = {
    "id": 16573352,
    "slug": SLUG,
    "is_banned": False,
    "user": {
        "username": "ZonaGemelosOficial",
        "bio": "Streamers, por decir algo. Lunes a jueves y domingos a las 23:30",
        "profile_pic": "https://files.kick.com/images/user/17356336/profile_image/x.webp",
    },
    "livestream": None,
}
LIVE = {
    "id": 143800000,
    "is_live": True,
    "session_title": "LA CASA DE LOS GEMELOS VIP | DÍA 3",
    "start_time": "2026-12-16 21:30:00",
    "viewer_count": 41000,
    "language": "Spanish",
    "categories": [{"name": "Just Chatting"}],
    "thumbnail": {"url": "https://images.kick.com/video_thumbnails/abc/fullsize.webp"},
}


def video(uuid, start, minutes, title="CIERRE DE CASTING I LA CASA DE LOS GEMELOS", stream=1):
    return {
        "id": stream,
        "is_live": False,
        "session_title": title,
        "start_time": start,
        "duration": minutes * 60_000,
        "views": 96132,
        "thumbnail": {"src": "https://web.kick.com/api/v1/channels/16573352/thumbnail.jpeg?height=720"},
        "video": {"uuid": uuid, "is_private": False, "deleted_at": None},
    }


VIDEOS = [
    video(SHORT, "2026-12-13 22:34:39", 0, stream=3),
    video(GOOD, "2026-12-12 21:32:33", 114, stream=2),
    video(GONE, "2026-12-09 21:30:20", 107, title="CONFIRMADOS LA CASA DE LOS GEMELOS", stream=1),
]


class Answer:
    def __init__(self, status, body=None):
        self.status, self._body = status, body

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


class KickSite:
    """kick.com as aiohttp gives it: the channel, its videos and each video's page."""

    closed = False

    def __init__(self, live=None):
        self.live = live
        self.asked = []

    def get(self, url, **_options):
        self.asked.append(("GET", url))
        if url == f"https://kick.com/api/v2/channels/{SLUG}":
            return Answer(200, {**CHANNEL, "livestream": self.live})
        if url == f"https://kick.com/api/v2/channels/{SLUG}/videos":
            return Answer(200, VIDEOS)
        return Answer(404, {"message": ""})

    def head(self, url, **_options):
        self.asked.append(("HEAD", url))
        return Answer(404 if GONE in url else 200)


@pytest.fixture(autouse=True)
def forget():
    kick._kept.clear()  # noqa: SLF001


def test_a_kick_channel_or_its_videos_name_its_slug_and_nothing_else():
    assert sources("https://kick.com/ZonaGemelosOficial") == [("kick", SLUG)]
    assert sources(f"kick.com/{SLUG}/videos/{GOOD}") == [("kick", SLUG)]
    assert sources("gemelos-castro") == [("kick", "gemelos-castro")]  # only Kick's slugs have a dash
    assert ("kick", SLUG) in sources(SLUG)
    for value in ("kick.com/browse", "https://kick.com.evil.example/zonagemelos", "https://kick.com:444/a1b"):
        with pytest.raises(CreatorsError):
            sources(value)
    record = checked({"platform": "kick", "handle": SLUG, "channel_id": "16573352", "name": "ZonaGemelosOficial"})
    assert record["handle"] == SLUG
    with pytest.raises(CreatorsError):
        checked({"platform": "kick", "handle": "../etc", "name": "x"})
    assert kick.slug_of(f"https://player.kick.com/{SLUG}") == SLUG
    assert kick.video_of(f"https://kick.com/{SLUG}/videos/{GOOD}") == GOOD
    assert video_mark(f"https://kick.com/{SLUG}/videos/{GOOD}") == f"kv:{GOOD}"
    assert stream_link(f"https://kick.com/{SLUG}") == f"https://kick.com/{SLUG}"  # the TV's PC may open it


async def test_the_show_is_followed_on_kick_with_its_live_stream_and_the_nights_it_still_keeps():
    esports = Esports()
    esports._session = site = KickSite(live=LIVE)  # noqa: SLF001
    creators = Creators(None, esports, clock=Clock())
    found = (await creators.check(f"kick.com/{SLUG}", ANA))["proposals"]
    assert [(one["platform"], one["handle"], one["live"]) for one in found] == [("kick", SLUG, 1)]
    assert found[0]["url"] == f"https://kick.com/{SLUG}"
    assert found[0]["avatar"].startswith("api/esports/thumb?u=https%3A%2F%2Ffiles.kick.com")
    item = creators.follow(ANA, proposal=found[0]["proposal"])
    assert item.id == f"kk:{SLUG}" and item.name == "ZonaGemelosOficial"
    feed = await creators.feed(ANA)
    live = feed["live"][0]
    assert (live["title"], live["viewers"], live["category"], live["url"]) == (
        "LA CASA DE LOS GEMELOS VIP | DÍA 3",
        41000,
        "Just Chatting",
        f"https://kick.com/{SLUG}",
    )
    assert live["started"] == int(datetime(2026, 12, 16, 21, 30, tzinfo=UTC).timestamp())
    assert live["thumb"].startswith("api/esports/thumb?u=https%3A%2F%2Fimages")
    # The nights before: the one that lasted a second and the one Kick no longer keeps are left out.
    assert [(one["id"], one["seconds"]) for one in feed["videos"]] == [(f"kv:{GOOD}", 6840)]
    assert feed["videos"][0]["url"] == f"https://kick.com/{SLUG}/videos/{GOOD}"
    assert feed["channels"][item.id]["next"] is None and feed["failed"] == []
    heads = [url for method, url in site.asked if method == "HEAD"]
    assert sorted(heads) == sorted(f"https://kick.com/{SLUG}/videos/{u}" for u in (GOOD, GONE))
    creators._videos.clear()  # noqa: SLF001
    await creators.feed(ANA)
    assert len([1 for method, _ in site.asked if method == "HEAD"]) == 2  # what each page said is kept
    older = await creators.episodes(item.id, ANA)
    assert [one["id"] for one in older["items"]] == [f"kv:{GOOD}"] and older["more"] is False
    assert creators.search("casa gemelos", ANA)["items"][0]["source"] == item.id
    with pytest.raises(CreatorsError, match="not_found"):
        await creators.episodes(item.id, LEO)


async def test_a_live_broadcast_is_told_once_and_kick_failing_keeps_what_was_known():
    esports = Esports()
    still = {**LIVE, "id": 2}  # the broadcast of the newest video, still on
    esports._session = KickSite(live=still)  # noqa: SLF001
    creators = Creators(None, esports, clock=Clock())
    own(creators, "kick", SLUG, name="ZonaGemelosOficial")
    feed = await creators.feed(ANA)
    assert [one["id"] for one in feed["live"]] == [f"kk:{SLUG}"]
    assert feed["videos"] == []  # the night still on is only live
    gone = Creators(None, Esports(), clock=Clock())
    gone.esports._session = KickSite()  # noqa: SLF001
    other = own(gone, "kick", "nadie", name="Nadie")
    assert (await gone.feed(ANA))["failed"] == [other.id]  # a channel Kick no longer has


async def test_the_assistant_follows_the_show_and_searches_the_web_about_it_only_when_asked():
    hub = DemoHub()
    box = Toolbox(hub)
    esports = Esports()
    esports._session = KickSite()  # noqa: SLF001
    answer = {
        "answer": "Anoche expulsaron a Marrash tras la pelea con José Nogales.",
        "sources": [{"title": "El Periódico", "url": "https://example.org/marrash"}, {"title": "x", "url": "ftp://x"}],
    }
    assistant = FakeAssistant(answer)
    box.creators = creators = Creators(None, esports, assistant=assistant, clock=Clock())
    leo = Context(hub, Viewer(person=LEO), CHAT, "test")
    with pytest.raises(ToolError, match="not among the channels"):
        await box.run("creators_news", {"channel": "La Casa de los Gemelos", "question": "¿qué pasó?"}, leo)
    assert assistant.asked == []  # nothing was searched for a channel nobody follows
    ask = {"channel": f"kick.com/{SLUG}", "platform": None, "follow": True, "for_house": False}
    done = await box.run("creators_follow", ask, leo)
    assert done["followed"] == "ZonaGemelosOficial" and done["url"] == f"https://kick.com/{SLUG}"
    feed = await box.run("creators_feed", {}, leo)
    assert feed["following"][0]["platform"] == "kick"
    assert feed["new_videos"][0]["url"] == f"https://kick.com/{SLUG}/videos/{GOOD}"
    creators._live.clear(), creators._videos.clear()  # noqa: SLF001
    # The show is named by its broadcasts' titles, not the channel's name.
    news = await box.run("creators_news", {"channel": "La Casa de los Gemelos", "question": "¿Qué pasó anoche?"}, leo)
    assert news["channel"] == "ZonaGemelosOficial" and news["answer"].startswith("Anoche expulsaron")
    assert news["sources"] == [{"title": "El Periódico", "url": "https://example.org/marrash"}]
    instructions, said, options = assistant.asked[-1]
    assert options["web"] == "required" and "¿Qué pasó anoche?" in instructions
    assert said["channel"]["url"] == f"https://kick.com/{SLUG}"
    assert said["recent_broadcasts"][0]["title"] == "CIERRE DE CASTING I LA CASA DE LOS GEMELOS"
    assert assistant.budget.taken  # one request of the assistant's budget
