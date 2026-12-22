"""The channels each person follows: what is checked, who sees what, sharing, what they have on, the AI and alerts."""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from atalaya_server import creators as creators_mod
from atalaya_server.app import create_app
from atalaya_server.creators import (
    Channel,
    Creators,
    CreatorsError,
    DemoCreators,
    channel_key,
    checked,
    sources,
    upcoming_start,
)
from atalaya_server.demo import DemoHub
from atalaya_server.esports import (
    DemoEsports,
    Esports,
    count_of,
    parse_youtube_streams,
    read_youtube_streams,
    youtube_data,
    youtube_upcoming,
)
from atalaya_server.hub import Hub
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer, channels_seen
from test_assistant import WEB, origin
from test_esports import MADRID, NOW, Clock, FakeBudget

LOFI = "UCSJ4gkVC6NrvII8umztf0Ow"
KURZ = "UCsXVk37bltHxD1rDPwtNM8Q"
ANA, LEO = "person.ana", "person.leo"


def lockup(video, title, badge, text, *more, label=None):
    """One video card of a channel's streams tab, as YouTube draws it."""
    shown = {"badgeStyle": badge, **({"text": label} if label else {})}
    overlay = {"thumbnailBottomOverlayViewModel": {"badges": [{"thumbnailBadgeViewModel": shown}]}}
    rows = [{"metadataParts": [{"text": {"content": part}} for part in (text, *more)]}]
    return {
        "richItemRenderer": {
            "content": {
                "lockupViewModel": {
                    "contentId": video,
                    "contentImage": {"thumbnailViewModel": {"overlays": [overlay]}},
                    "metadata": {
                        "lockupMetadataViewModel": {
                            "title": {"content": title},
                            "metadata": {"contentMetadataViewModel": {"metadataRows": rows}},
                        }
                    },
                }
            }
        }
    }


def streams_page(*cards, name="Lofi Girl", uid=LOFI, handle="@LofiGirl"):
    data = {
        "metadata": {
            "channelMetadataRenderer": {
                "title": name,
                "externalId": uid,
                "vanityChannelUrl": f"http://www.youtube.com/{handle}",
                "avatar": {"thumbnails": [{"url": "https://yt3.googleusercontent.com/abc=s900"}]},
                "description": "Beats   to relax",
            }
        },
        "contents": {"tabs": [{"grid": {"items": list(cards)}}]},
    }
    return f"<html><script>var ytInitialData = {json.dumps(data)};</script></html>"


LIVE = "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"
ENDED = "THUMBNAIL_OVERLAY_BADGE_STYLE_DEFAULT"


# -- what a typed channel names ---------------------------------------------------------------------


def test_a_typed_channel_names_an_id_to_check_never_an_address():
    assert sources("@LofiGirl") == [("youtube", "@LofiGirl")]
    assert sources("https://www.youtube.com/@LofiGirl/streams") == [("youtube", "@LofiGirl")]
    assert sources(f"youtube.com/channel/{LOFI}") == [("youtube_id", LOFI)]
    assert sources("https://www.youtube.com/watch?v=rFZHOHl-L8A&t=4") == [("video", "rFZHOHl-L8A")]
    assert sources("https://youtu.be/rFZHOHl-L8A") == [("video", "rFZHOHl-L8A")]
    assert sources("youtube.com/live/rFZHOHl-L8A") == [("video", "rFZHOHl-L8A")]
    assert sources("https://m.twitch.tv/GothamChess/videos") == [("twitch", "gothamchess")]
    assert sources("ibai") == [("youtube", "@ibai"), ("twitch", "ibai"), ("kick", "ibai")]  # any site's


@pytest.mark.parametrize(
    "value",
    [
        "",
        "x",
        42,
        "https://evil.example/@LofiGirl",
        "https://twitch.tv@evil.example/me",
        "https://youtube.com:8080/@a1b",
        "twitch.tv/videos/123",
        "javascript:alert(1)",
        "youtube.com/watch?v=short",
        "a b c",
    ],
)
def test_anything_else_is_refused(value):
    with pytest.raises(CreatorsError, match="invalid_channel"):
        sources(value)


def test_a_record_is_checked_again_whoever_wrote_it():
    record = checked(
        {
            "platform": "youtube",
            "channel_id": LOFI,
            "handle": "@LofiGirl",
            "name": " Lofi  Girl ",
            "avatar": "https://evil.example/a.png",
        }
    )
    assert record["name"] == "Lofi Girl" and record["avatar"] is None  # only YouTube's and Twitch's pictures
    for bad in (
        {"platform": "youtube", "channel_id": "UC1"},
        {"platform": "twitch", "handle": "../etc"},
        {"platform": "vimeo", "handle": "x"},
        "nonsense",
    ):
        with pytest.raises(CreatorsError):
            checked(bad)


# -- YouTube's streams tab --------------------------------------------------------------------------


def test_every_live_video_of_a_channel_is_read_from_its_streams_tab():
    page = streams_page(
        lockup("rFZHOHl-L8A", "lofi hip hop radio", LIVE, "7.8K watching"),
        lockup("4t4AQ15yj1M", "christmas lofi", LIVE, "12K watching"),
        lockup("aaaaaaaaaaa", "last week's stream", ENDED, "927K views"),
        lockup("rFZHOHl-L8A", "the same again", LIVE, "1 watching"),
    )
    lives, channel = parse_youtube_streams(page, "@LofiGirl")
    assert [(one["title"], one["viewers"]) for one in lives] == [
        ("christmas lofi", 12000),
        ("lofi hip hop radio", 7800),
    ]
    assert lives[1]["url"] == "https://www.youtube.com/watch?v=rFZHOHl-L8A" and lives[1]["name"] == "Lofi Girl"
    assert channel == {
        "name": "Lofi Girl",
        "channel_id": LOFI,
        "handle": "@LofiGirl",
        "avatar": "https://yt3.googleusercontent.com/abc=s900",
        "about": "Beats to relax",
    }
    assert parse_youtube_streams("<html>consent</html>", "@x") is None  # not a channel's page: /live is asked
    assert (count_of("1,234 watching"), count_of("5.7K"), count_of("2M views"), count_of("")) == (
        1234,
        5700,
        2000000,
        None,
    )


# An announced stream on NASASpaceflight's streams tab (2026-12-13, hl=en), trimmed: «Upcoming» on its picture
# in the same style as a finished one's length, and «Scheduled for» an hour in YouTube's own zone (Pacific).
UPCOMING = lockup(
    "xLMwPl33QMU",
    "SpaceX Launches Falcon 9 with USSF-321",
    ENDED,
    "17 waiting",
    "Scheduled for 12/13/26, 5:11\u202fPM",
    label="Upcoming",
)
# The player data of that video's own page, trimmed: the hour as an instant and as epoch seconds.
WATCH_UPCOMING = (
    "<script>var ytInitialPlayerResponse = "
    + json.dumps(
        {
            "playabilityStatus": {
                "status": "LIVE_STREAM_OFFLINE",
                "liveStreamability": {
                    "liveStreamabilityRenderer": {
                        "videoId": "xLMwPl33QMU",
                        "offlineSlate": {
                            "liveStreamOfflineSlateRenderer": {
                                "scheduledStartTime": "1797210660",
                                "subtitleText": {"simpleText": "December 13 at 8:11\u202fPM GMT-5"},
                            }
                        },
                    }
                },
            },
            "videoDetails": {"videoId": "xLMwPl33QMU", "isUpcoming": True, "isLiveContent": True, "lengthSeconds": "0"},
            "microformat": {
                "playerMicroformatRenderer": {
                    "liveBroadcastDetails": {"isLiveNow": False, "startTimestamp": "2026-12-14T01:11:00+00:00"}
                }
            },
        }
    )
    + ";var meta = {};</script>"
)


def test_the_streams_a_channel_announces_are_read_from_its_tab_and_their_hour_from_their_page():
    page = streams_page(
        lockup("rFZHOHl-L8A", "lofi hip hop radio", LIVE, "7.8K watching", label="LIVE"),
        UPCOMING,
        lockup("aaaaaaaaaaa", "last week's stream", ENDED, "927K views", "Streamed 4 days ago", label="2:01:33"),
    )
    data = youtube_data(page)
    assert youtube_upcoming(data) == [{"id": "yt:xLMwPl33QMU", "title": "SpaceX Launches Falcon 9 with USSF-321"}]
    assert [one["id"] for one in read_youtube_streams(data, "@x")[0]] == ["yt:rFZHOHl-L8A"]  # still only lives
    assert upcoming_start(WATCH_UPCOMING, "xLMwPl33QMU") == 1797210660  # 2026-12-14 01:11 UTC, not 5:11 PM
    assert upcoming_start(WATCH_UPCOMING, "someoneelse") is None  # the page of another video
    began = WATCH_UPCOMING.replace('"isUpcoming": true', '"isUpcoming": false')
    assert upcoming_start(began, "xLMwPl33QMU") is None and upcoming_start("<html></html>", "x") is None
    only_slate = WATCH_UPCOMING.replace('"startTimestamp": "2026-12-14T01:11:00+00:00"', '"x": 1')
    assert upcoming_start(only_slate, "xLMwPl33QMU") == 1797210660


async def test_a_game_shows_every_live_video_of_its_youtube_channels(monkeypatch):
    esports = Esports()

    async def streams(handle):
        assert handle == "@lolesports"
        return parse_youtube_streams(
            streams_page(
                lockup("lckLckLck01", "LCK", LIVE, "50K watching"), lockup("lplLplLpl01", "LPL", LIVE, "20K watching")
            ),
            handle,
        )

    async def preview(login):
        return {
            "id": f"tw:{login}",
            "platform": "twitch",
            "live": False,
            "featured": True,
            "viewers": None,
            "url": login,
        }

    monkeypatch.setattr(esports, "youtube_streams", streams)
    monkeypatch.setattr(esports, "_twitch_preview", preview)
    found = await esports.live("lol")
    assert [item["title"] for item in found["items"] if item["platform"] == "youtube"] == ["LCK", "LPL"]
    await esports.close()


# -- who sees what ------------------------------------------------------------------------------------


def described():
    return {
        "channels": [
            {"id": "yt:house", "house": True, "people": []},
            {"id": "yt:ana", "house": False, "people": [ANA]},
            {"id": "tw:leo", "house": False, "people": [LEO]},
            {"id": "tw:both", "house": False, "people": [ANA, LEO]},
        ]
    }


def test_each_person_is_sent_the_houses_channels_and_their_own_only():
    ids = lambda viewer: [c["id"] for c in channels_seen(described(), viewer)["channels"]]  # noqa: E731
    assert ids(Viewer(person=ANA)) == ["yt:house", "yt:ana", "tw:both"]
    assert ids(Viewer(person=LEO, everyone=True)) == ["yt:house", "tw:leo", "tw:both"]  # the owner too
    assert ids(Viewer()) == ["yt:house"]  # a device nobody is recognised on
    message = {"type": "creators", "creators": described()}
    assert [c["id"] for c in Hub.view(message, Viewer(person=LEO))["creators"]["channels"]] == [
        "yt:house",
        "tw:leo",
        "tw:both",
    ]
    assert Hub.view(message, Viewer(person=LEO))["creators"]["me"] == LEO


# -- following, sharing ------------------------------------------------------------------------------


class FakeAssistant:
    enabled = True
    model = "fake"

    def __init__(self, answer=None):
        self.budget = FakeBudget()
        self.asked = []
        self.answer = answer
        self.plan, self.planned = {}, []  # the first move of a search: {} leaves it all to the web

    async def structured(self, instructions, text, schema, **options):
        if "creator" in schema["properties"]:
            self.planned.append((instructions, json.loads(text), options))
            if isinstance(self.plan, Exception):
                raise self.plan
            return self.plan
        self.asked.append((instructions, json.loads(text), options))
        return self.answer


class Sites(Creators):
    """Creators whose sites are a dict: what each id resolves to, and what it has on."""

    known = {
        ("youtube", "@LofiGirl"): {
            "platform": "youtube",
            "handle": "@LofiGirl",
            "channel_id": LOFI,
            "name": "Lofi Girl",
        },
        ("youtube", "@kurzgesagt"): {
            "platform": "youtube",
            "handle": "@kurzgesagt",
            "channel_id": KURZ,
            "name": "Kurzgesagt",
        },
        ("twitch", "gothamchess"): {"platform": "twitch", "handle": "gothamchess", "name": "GothamChess"},
    }

    def __init__(self, path=None, **options):
        super().__init__(path, Esports(), games=lambda: {"chess": "Ajedrez", "lol": "League of Legends"}, **options)
        self.on_air: dict[str, list[dict]] = {}
        self.uploads: dict[str, list[dict]] = {}
        self.down: set[str] = set()
        self.looks = 0

    async def resolve(self, kind, value):
        found = self.known.get((kind, value))
        return (checked(found), []) if found else None

    async def _look_live(self, item):
        self.looks += 1
        if item.id in self.down:
            raise TimeoutError("the site did not answer")
        return [dict(one) for one in self.on_air.get(item.id, [])]

    async def _look_videos(self, item):
        return [dict(one) for one in self.uploads.get(item.id, [])]


async def proposal(creators, raw, person=ANA):
    return (await creators.check(raw, person))["proposals"][0]["proposal"]


async def test_following_names_the_checked_proposal_and_belongs_to_whoever_asked(tmp_path):
    creators = Sites(tmp_path / "channels.json", clock=Clock())
    found = (await creators.check("@LofiGirl", ANA))["proposals"]
    assert [(p["name"], p["following"]) for p in found] == [("Lofi Girl", False)]
    assert not creators.channels  # nothing changes until it is confirmed
    item = creators.follow(ANA, proposal=found[0]["proposal"])
    assert (item.id, item.people, item.house, item.by) == (f"yt:{LOFI}", [ANA], False, ANA)
    with pytest.raises(CreatorsError, match="expired"):
        creators.follow(ANA, proposal=found[0]["proposal"])  # a proposal is used once
    with pytest.raises(CreatorsError, match="expired"):
        creators.follow(ANA, proposal="made-up")
    assert (await creators.check("@LofiGirl", ANA))["proposals"][0]["following"]
    assert not (await creators.check("@LofiGirl", LEO))["proposals"][0]["following"]  # Leo does not know of Ana's
    # A device nobody is recognised on follows for the house.
    house = creators.follow(None, proposal=await proposal(creators, "twitch.tv/gothamchess", None))
    assert house.house and house.people == []
    assert [c.id for c in creators.visible(LEO)] == ["tw:gothamchess"]
    assert [c.id for c in creators.visible(ANA)] == [f"yt:{LOFI}", "tw:gothamchess"]  # hers first
    assert (await creators.check("@nobody", ANA)) == {"proposals": []}


async def test_sharing_with_the_house_or_somebody_and_leaving(tmp_path):
    creators = Sites(tmp_path / "channels.json")
    item = creators.follow(ANA, proposal=await proposal(creators, "@kurzgesagt"))
    with pytest.raises(CreatorsError, match="not_found"):
        creators.share(item.id, LEO, "house", {ANA, LEO})  # Leo cannot see it to share it
    creators.share(item.id, ANA, LEO, {ANA, LEO})
    assert item.people == [ANA, LEO]
    with pytest.raises(CreatorsError, match="no_person"):
        creators.share(item.id, ANA, "person.stranger", {ANA, LEO})
    creators.change(item.id, LEO, {"alert": True, "topic": "  Ciencia  ", "game": "tetris"})
    assert (item.alerts, item.topic, item.game) == ([LEO], "Ciencia", None)  # only the games there are
    creators.unfollow(item.id, LEO)
    assert item.people == [ANA] and item.alerts == []  # leaving takes the alert away too
    creators.share(item.id, ANA, "house", {ANA, LEO})
    creators.unfollow(item.id, ANA)
    assert item.id in creators.channels and creators.visible(LEO) == [item]  # still the house's
    creators.unfollow(item.id, LEO, house=True)
    assert item.id not in creators.channels  # nobody follows it: forgotten
    alone = creators.follow(None, proposal=await proposal(creators, "@kurzgesagt", None))
    with pytest.raises(CreatorsError, match="no_person"):
        creators.change(alone.id, None, {"alert": True})  # an alert goes to somebody's phone


async def test_a_person_follows_at_most_so_many(tmp_path, monkeypatch):
    monkeypatch.setattr(creators_mod, "MAX_FOLLOWED", 1)
    creators = Sites(tmp_path / "channels.json")
    creators.follow(ANA, proposal=await proposal(creators, "@kurzgesagt"))
    with pytest.raises(CreatorsError, match="too_many"):
        creators.follow(ANA, proposal=await proposal(creators, "@LofiGirl"))
    creators.follow(LEO, proposal=await proposal(creators, "@LofiGirl", LEO))  # Leo has room of his own


async def test_what_is_kept_is_read_back_and_checked_again(tmp_path):
    path = tmp_path / "channels.json"
    creators = Sites(path)
    item = creators.follow(ANA, proposal=await proposal(creators, "@LofiGirl"), topic="Música", game="chess")
    creators.change(item.id, ANA, {"alert": True})
    rows = json.loads(path.read_text())
    rows.append({**rows[0], "channel_id": "UC-not-an-id"})  # tampered: dropped
    rows.append({**rows[0], "platform": "twitch", "handle": "gothamchess", "channel_id": None, "people": "person.ana"})
    path.write_text(json.dumps(rows))
    again = Sites(path)
    assert list(again.channels) == [f"yt:{LOFI}"]
    kept = again.channels[f"yt:{LOFI}"]
    assert (kept.people, kept.alerts, kept.topic, kept.game) == ([ANA], [ANA], "Música", "chess")


# -- what they have on -------------------------------------------------------------------------------


async def test_the_feed_puts_ones_own_first_and_keeps_what_it_knew_when_a_site_fails(tmp_path):
    creators = Sites(tmp_path / "channels.json", clock=Clock())
    lofi = creators.follow(None, proposal=await proposal(creators, "@LofiGirl", None))
    chess = creators.follow(ANA, proposal=await proposal(creators, "twitch.tv/gothamchess"))
    url = "https://www.youtube.com/watch?v=livelivel01"
    creators.on_air = {
        lofi.id: [{"id": "yt:livelivel01", "title": "radio", "viewers": 9000, "url": url}],
        chess.id: [{"id": "tw:gothamchess", "title": "Blitz", "viewers": 100, "url": chess.url}],
    }
    creators.uploads = {
        lofi.id: [
            {"id": "yt:new", "title": "new", "start": NOW - 3600, "url": "https://www.youtube.com/watch?v=newnewnew01"},
            {
                "id": "yt:old",
                "title": "old",
                "start": NOW - 30 * 86400,
                "url": "https://www.youtube.com/watch?v=oldoldold01",
            },
            {"id": "yt:livelivel01", "title": "radio", "start": NOW - 60, "url": url},  # on now: in the live row
        ]
    }
    feed = await creators.feed(ANA)
    assert [one["title"] for one in feed["live"]] == ["Blitz", "radio"]  # hers before the house's
    assert feed["live"][0]["name"] == "GothamChess" and feed["live"][0]["source"] == chess.id
    assert [one["title"] for one in feed["videos"]] == ["new"]
    assert feed["on"] == {chess.id: 1, lofi.id: 1} and feed["failed"] == []
    assert [one["title"] for one in (await creators.feed(LEO))["live"]] == ["radio"]  # Leo only sees the house's
    looks = creators.looks
    await creators.feed(ANA)
    assert creators.looks == looks  # kept a couple of minutes for everybody
    creators._live.clear()  # noqa: SLF001
    creators._live[chess.id] = (0, [{"id": "kept", "url": "x", "source": chess.id, "viewers": 1}], False)  # noqa: SLF001
    creators.down = {chess.id}
    feed = await creators.feed(ANA)
    assert chess.id in feed["failed"] and [one["id"] for one in feed["live"]][0] == "kept"
    found = creators.search("blitz", ANA)
    assert found["channels"] == [] and creators.search("goth", ANA)["channels"][0]["id"] == chess.id
    assert creators.search("goth", LEO)["channels"] == []  # what Leo does not see is not found either


def own(creators, platform, handle, uid=None, name="X", people=(ANA,)):
    """A channel followed straight away, as if checked."""
    record = {"platform": platform, "handle": handle, "channel_id": uid, "name": name}
    item = Channel(id=channel_key(record), **record, people=list(people), added=NOW)
    creators.channels[item.id] = item
    return item


def watch(video):
    return f"https://www.youtube.com/watch?v={video}"


def feed_entry(video, title, hours_ago):
    return {"id": f"yt:{video}", "title": title, "start": int(NOW - hours_ago * 3600), "url": watch(video)}


def scored(person, items, channels):
    """episodes.py's rank, as a fake: Ana loves chess and has seen one stream; the rest scores by age."""
    for one in items:
        one["score"] = 90 if "chess" in str(one.get("title")).lower() else 40 + (10 if one.get("live") else 0)
        one["seen"] = one["id"] == "yt:seenseen01"
        one["rating"] = -1 if "boring" in str(one.get("title")) else 0
        assert one["source"] in channels and person == ANA
    return items


async def test_youtube_past_streams_and_videos_come_once_and_never_while_on(monkeypatch):
    creators = Creators(None, Esports(), clock=Clock(), rank=scored)
    lofi = own(creators, "youtube", "@LofiGirl", LOFI, "Lofi Girl")
    lives = [{"id": "yt:livelivel01", "url": watch("livelivel01"), "title": "radio", "viewers": 9, "live": True}]
    meta = {
        "name": "Lofi Girl",
        "lives": ["yt:livelivel01", "yt:alsoonair1"],  # more on than shown
        "upcoming": [{"id": "yt:xLMwPl33QMU", "title": "Christmas live"}],
    }

    async def streams(path):
        assert path == f"channel/{LOFI}"
        return lives, meta

    asked = []

    async def feed(item, playlist):
        asked.append(playlist)
        if playlist.startswith("UULV"):
            return [
                feed_entry("livelivel01", "radio", 2000),  # on now: only live
                feed_entry("alsoonair1", "another radio", 3000),  # on now too, beyond the ones shown
                feed_entry("chesschess1", "Chess night stream", 30),
                feed_entry("premiere001", "Premiere", 50),
                *(feed_entry(f"oldstream{n:02d}", f"old stream {n}", 60 + n) for n in range(5)),
                feed_entry("ancient0001", "ancient stream", 24 * 40),
            ]
        return [
            feed_entry("premiere001", "Premiere", 50),  # a premiere is both: told once, as a stream
            feed_entry("seenseen01", "seen video", 3),
            feed_entry("boring00001", "boring video", 4),
            *(feed_entry(f"video{n:06d}", f"video {n}", 5 + n) for n in range(5)),
        ]

    async def start(video):
        assert video == "xLMwPl33QMU"
        return int(NOW + 7200)

    monkeypatch.setattr(creators.esports, "youtube_streams", streams)
    monkeypatch.setattr(creators, "_youtube_feed", feed)
    monkeypatch.setattr(creators, "_youtube_start", start)
    found = await creators.feed(ANA)
    assert sorted(asked) == ["UULF" + LOFI[2:], "UULV" + LOFI[2:]]  # both feeds, in the one look
    assert [(one["id"], one["kind"]) for one in found["live"]] == [("yt:livelivel01", "live")]
    kinds = [(one["title"], one["kind"]) for one in found["videos"]]
    assert kinds[:3] == [("seen video", "video"), ("boring video", "video"), ("video 0", "video")]
    assert [title for title, kind in kinds if kind == "stream"] == [
        "Chess night stream",
        "Premiere",
        "old stream 0",
        "old stream 1",
    ]  # four streams and four videos of a channel, newest first, nothing on now
    assert len([kind for _, kind in kinds if kind == "video"]) == 4
    row = found["channels"][lofi.id]
    assert row["live"] == 1 and row["last"]["title"] == "Chess night stream" and row["last"]["score"] == 90
    assert row["new"] == 14  # out in the last two weeks, beyond the ones shown
    assert row["next"] == {
        "id": "yt:xLMwPl33QMU",
        "start": int(NOW + 7200),
        "title": "Christmas live",
        "url": watch("xLMwPl33QMU"),
    }
    assert [one["title"] for one in found["for_you"]][:2] == ["Chess night stream", "radio"]
    assert len(found["for_you"]) == 7 and not {"seen video", "boring video"} & {o["title"] for o in found["for_you"]}
    assert "score" not in creators._videos[lofi.id][1][2]  # noqa: SLF001 - one person's scores stay theirs
    older = await creators.episodes(lofi.id, ANA, before=int(NOW - 55 * 3600))
    assert [one["title"] for one in older["items"]][:3] == ["old stream 0", "old stream 1", "old stream 2"]
    assert (
        older["more"] is False and older["cursor"] is None and "ancient stream" in {o["title"] for o in older["items"]}
    )
    with pytest.raises(CreatorsError, match="not_found"):
        await creators.episodes(lofi.id, LEO)  # Leo does not see Ana's own channel


class Page:
    """What YouTube answers, as aiohttp gives it."""

    def __init__(self, text, status=200):
        self.status, self._text = status, text

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


def xml_feed(*entries):
    """A YouTube playlist feed (videos.xml), trimmed to what is read: (video, title, published, views)."""
    rows = "".join(
        f"<entry><yt:videoId>{video}</yt:videoId><title>{title}</title><published>{when}</published>"
        f'<media:group><media:statistics views="{views}"/></media:group></entry>'
        for video, title, when, views in entries
    )
    return f"<feed><author><name>Lofi Girl</name></author>{rows}</feed>"


class YouTube:
    closed = False

    def __init__(self):
        self.asked = []

    def get(self, url, params=None, **_options):
        self.asked.append((url, dict(params or {})))
        if url.endswith("/streams"):
            live = lockup("rFZHOHl-L8A", "lofi hip hop radio", LIVE, "7.8K watching", label="LIVE")
            return Page(streams_page(live, UPCOMING))
        if url.endswith("/watch"):
            return Page(WATCH_UPCOMING)
        playlist = params["playlist_id"]
        if playlist.startswith("UULV"):
            return Page(
                xml_feed(
                    ("rFZHOHl-L8A", "lofi hip hop radio", "2026-12-11T07:31:51+00:00", 31133912),  # still on
                    ("xLMwPl33QMU", "SpaceX Launches", "2026-12-11T01:14:37+00:00", 0),  # announced: not past
                    ("4t4AQ15yj1M", "christmas lofi radio", "2026-12-10T09:54:25+00:00", 4556084),
                )
            )
        return Page(xml_feed(("1rL3Fj80pCY", "TFT x Lofi Girl", "2026-12-07T16:00:12+00:00", 161933)))


async def test_a_youtube_channel_is_read_from_its_tab_its_two_feeds_and_its_announced_streams_page():
    esports = Esports()
    esports._session = web = YouTube()  # noqa: SLF001
    creators = Creators(None, esports, clock=Clock())
    lofi = own(creators, "youtube", "@LofiGirl", LOFI, "Lofi Girl")
    found = await creators.feed(ANA)
    assert [one["id"] for one in found["live"]] == ["yt:rFZHOHl-L8A"]
    assert [(one["id"], one["kind"]) for one in found["videos"]] == [
        ("yt:4t4AQ15yj1M", "stream"),
        ("yt:1rL3Fj80pCY", "video"),
    ]
    assert found["channels"][lofi.id]["next"]["start"] == 1797210660
    watched = [params for url, params in web.asked if url.endswith("/watch")]
    assert watched == [{"v": "xLMwPl33QMU", "hl": "en"}]
    await creators.feed(ANA)
    assert len([1 for url, _ in web.asked if url.endswith("/watch")]) == 1  # its hour is kept


class Helix:
    """Twitch's Helix as the house's app key would get it: a dict of what each endpoint answers."""

    def __init__(self):
        self.asked = []
        self.streams = [
            {
                "id": "315000000001",
                "user_login": "gothamchess",
                "user_name": "GothamChess",
                "title": "Blitz",
                "viewer_count": 2100,
                "started_at": "2026-12-12T08:30:00Z",
                "game_name": "Chess",
                "thumbnail_url": "https://static-cdn.jtvnw.net/previews-ttv/live_user_gothamchess-{width}x{height}.jpg",
            }
        ]

    def video(self, n, stream=None):
        return {
            "id": str(2300000000 + n),
            "stream_id": stream,
            "user_login": "gothamchess",
            "user_name": "GothamChess",
            "title": f"Stream {n}",
            "created_at": datetime.fromtimestamp(NOW - n * 86400, tz=UTC).isoformat().replace("+00:00", "Z"),
            "duration": "3h1m",
            "view_count": 100,
            "thumbnail_url": "",
        }

    async def helix(self, params, what="streams"):
        self.asked.append((what, params))
        if what == "users":
            return [{"id": "4242", "login": "gothamchess"}]
        if what == "streams":
            return self.streams
        if what == "videos":
            first = int(dict(params)["first"])
            return [self.video(0, "315000000001"), *(self.video(n) for n in range(1, first))]
        raise AssertionError(what)

    async def body(self, params, what):
        self.asked.append((what, params))
        asked = dict(params)
        if what == "schedule":
            assert asked["broadcaster_id"] == "4242"
            segment = {"start_time": "2026-12-12T19:00:00Z", "title": "Torneo", "category": {"name": "Chess"}}
            gone = {**segment, "start_time": "2026-12-12T12:00:00Z", "canceled_until": "2026-12-12T13:00:00Z"}
            return {"data": {"segments": [gone, segment], "vacation": None}}
        if what == "videos":
            start = int(asked.get("after") or 0)
            videos = [self.video(n, "315000000001" if n == 0 else None) for n in range(start, start + 20)]
            return {"data": videos, "pagination": {"cursor": "20"} if not start else {}}
        raise AssertionError(what)


async def test_twitch_with_the_houses_key_gives_category_uptime_archives_and_the_next_stream(monkeypatch):
    esports = Esports("id", "secret")
    helix = Helix()
    monkeypatch.setattr(esports, "_helix", helix.helix)
    monkeypatch.setattr(esports, "_helix_body", helix.body)
    creators = Creators(None, esports, clock=Clock())
    chess = own(creators, "twitch", "gothamchess", name="GothamChess")
    found = await creators.feed(ANA)
    live = found["live"][0]
    assert (live["kind"], live["category"], live["started"]) == ("live", "Chess", int(NOW - 1800))
    streams = [(one["id"], one["kind"], one["seconds"]) for one in found["videos"]]
    assert streams[0] == ("tv:2300000001", "stream", 10860) and len(streams) == 4  # the one still on is left out
    row = found["channels"][chess.id]
    assert row["next"] == {
        "start": int(NOW + 10 * 3600),  # 19:00 UTC, eight in the evening in Madrid
        "title": "Torneo",
        "category": "Chess",
        "url": "https://www.twitch.tv/gothamchess",
    }  # the cancelled one is skipped
    assert row["last"]["id"] == "tv:2300000001" and row["live"] == 1
    first = await creators.episodes(chess.id, ANA)
    assert len(first["items"]) == 19 and first["more"] and first["cursor"] == "20"  # the one on now is not past
    again = await creators.episodes(chess.id, ANA, cursor="20")
    assert again["items"][0]["id"] == "tv:2300000020" and not again["more"]
    asked = len(helix.asked)
    await creators.episodes(chess.id, ANA, cursor="20")
    await creators.feed(ANA)
    assert len(helix.asked) == asked  # pages kept half an hour, the schedule an hour
    with pytest.raises(CreatorsError, match="invalid_cursor"):
        await creators.episodes(chess.id, ANA, cursor="../../x?y")


async def test_twitch_without_a_key_quietly_has_no_next_stream_and_no_archives(monkeypatch):
    esports = Esports()

    async def never(*_args, **_kwargs):
        raise AssertionError("Helix asked without a key")

    async def preview(login):
        return {"id": f"tw:{login}", "platform": "twitch", "live": True, "url": f"https://www.twitch.tv/{login}"}

    monkeypatch.setattr(esports, "_helix", never)
    monkeypatch.setattr(esports, "_helix_body", never)
    monkeypatch.setattr(esports, "_twitch_preview", preview)
    creators = Creators(None, esports, clock=Clock())
    chess = own(creators, "twitch", "gothamchess", name="GothamChess")
    found = await creators.feed(ANA)
    assert found["channels"][chess.id] == {"live": 1, "last": None, "next": None, "new": 0}
    assert found["videos"] == [] and found["failed"] == [] and found["live"][0]["kind"] == "live"
    assert await creators.episodes(chess.id, ANA) == {"items": [], "more": False, "cursor": None}


async def test_who_asked_is_told_once_when_a_channel_goes_live():
    told = []

    async def tell(person, title, message):
        told.append((person, title, message))

    creators = Sites(tell=tell)
    item = creators.follow(ANA, proposal=await proposal(creators, "twitch.tv/gothamchess"))
    creators.change(item.id, ANA, {"alert": True})
    creators.on_air = {item.id: [{"id": "tw:1", "title": "Already on", "url": item.url}]}
    await creators.watch()
    assert told == [] and item.last_live == ["tw:1"]  # the first look only learns what is on
    creators._live.clear()  # noqa: SLF001
    creators.on_air = {item.id: [{"id": "tw:1", "url": item.url}, {"id": "tw:2", "title": "Blitz", "url": item.url}]}
    await creators.watch()
    assert told == [(ANA, "GothamChess está en directo", "Blitz")]
    creators._live.clear()  # noqa: SLF001
    creators.down = {item.id}
    await creators.watch()  # a look that failed is not the channel stopping
    creators._live.clear()  # noqa: SLF001
    creators.down = set()
    await creators.watch()
    assert len(told) == 1


# -- the AI ---------------------------------------------------------------------------------------------


async def test_the_ai_search_offers_only_channels_their_sites_confirm():
    assistant = FakeAssistant(
        {
            "channels": [
                {
                    "name": "Lofi Girl",
                    "platform": "youtube",
                    "handle": "LofiGirl",
                    "topic": "Música",
                    "why": "Radios.",
                    "game": None,
                },
                {
                    "name": "Invented",
                    "platform": "youtube",
                    "handle": "@madeup",
                    "topic": None,
                    "why": None,
                    "game": None,
                },
                {
                    "name": "Gotham",
                    "platform": "twitch",
                    "handle": "GothamChess",
                    "topic": "Ajedrez",
                    "why": "Clases.",
                    "game": "chess",
                },
                {
                    "name": "Bad",
                    "platform": "twitch",
                    "handle": "https://evil.example",
                    "topic": None,
                    "why": None,
                    "game": "x",
                },
                {
                    "name": "Again",
                    "platform": "youtube",
                    "handle": "@LofiGirl",
                    "topic": None,
                    "why": None,
                    "game": None,
                },
            ]
        }
    )
    creators = Sites(assistant=assistant)
    found = await creators.discover("música para estudiar y ajedrez", ANA, "1.2.3.4")
    assert [(p["name"], p["topic"], p["note"], p["game"]) for p in found["proposals"]] == [
        ("Lofi Girl", "Música", "Radios.", None),
        ("GothamChess", "Ajedrez", "Clases.", "chess"),  # the site's name, not the model's
    ]
    instructions, said, options = assistant.asked[0]
    assert said.pop("now") and said.pop("time_zone")  # the house's date, so «the final» is this year's
    assert said == {
        "request": "música para estudiar y ajedrez",
        "esports_games": {"chess": "Ajedrez", "lol": "League of Legends"},
    }
    assert options["web"] and assistant.budget.taken == [("quick", "1.2.3.4")] * 2  # the first move, and the web
    item = creators.follow(ANA, proposal=found["proposals"][1]["proposal"])
    assert (item.topic, item.game, item.note) == ("Ajedrez", "chess", "Clases.")
    with pytest.raises(CreatorsError, match="no_ai"):
        await Sites().discover("ajedrez", ANA, "x")
    with pytest.raises(CreatorsError, match="invalid_query"):
        await creators.discover("a", ANA, "x")


async def test_for_you_picks_only_what_is_there_and_keeps_results_hidden():
    assistant = FakeAssistant(
        {"headline": "GothamChess, en directo", "text": "Blitz ahora.", "picks": ["tw:1", "made-up", "tw:1"]}
    )
    creators = Sites(assistant=assistant, names=lambda person: "Ana")
    item = creators.follow(ANA, proposal=await proposal(creators, "twitch.tv/gothamchess"))
    creators.on_air = {item.id: [{"id": "tw:1", "title": "Blitz", "url": item.url}]}
    found = await creators.digest(ANA, "1.2.3.4")
    assert found["headline"] == "GothamChess, en directo" and [pick["id"] for pick in found["picks"]] == ["tw:1"]
    instructions, said, _ = assistant.asked[0]
    assert "Ana" in instructions and "never say, hint or guess a result" in instructions
    assert said["live"] == [
        {
            "id": "tw:1",
            "channel": "GothamChess",
            "topic": None,
            "title": "Blitz",
            "viewers": None,
            "category": None,
            "score": None,
        }
    ]
    assert "taste" not in said and "next" not in said  # nothing known of either
    await creators.digest(ANA, "1.2.3.4")
    assert len(assistant.asked) == 1  # kept while the same things are on
    with_spoilers = Sites(assistant=FakeAssistant({"headline": "", "text": "", "picks": []}), spoilers=lambda: True)
    await with_spoilers.digest(LEO, "x")
    assert "never say, hint" not in with_spoilers.assistant.asked[0][0]


async def test_for_you_reads_the_scores_the_taste_and_whats_announced():
    assistant = FakeAssistant({"headline": "Ajedrez ahora", "text": "Porque te gusta el ajedrez.", "picks": ["tw:1"]})
    taste = {
        "text": "Me gusta el ajedrez rápido; nada de cocina",
        "topics": [{"topic": "Ajedrez", "weight": 0.8}],
        "stars": {"tw:gothamchess": 5, "yt:unknown": 2},
        "liked": ["Blitz con suscriptores"],
        "disliked": [],
    }

    def rank(person, items, channels):
        for one in items:
            one["score"] = 88
        return items

    creators = Sites(
        assistant=assistant, clock=Clock(), zone=lambda: MADRID, taste=lambda person: dict(taste), rank=rank
    )
    item = creators.follow(ANA, proposal=await proposal(creators, "twitch.tv/gothamchess"))
    creators.on_air = {item.id: [{"id": "tw:1", "title": "Blitz", "url": item.url, "category": "Chess"}]}
    creators._next[item.id] = (float("inf"), {"start": int(NOW + 3600), "title": "Torneo", "url": item.url}, ())  # noqa: SLF001
    await creators.digest(ANA, "x")
    instructions, said, _ = assistant.asked[0]
    assert "score from 0 to 100" in instructions and "taste" in instructions
    assert said["live"][0]["score"] == 88 and said["live"][0]["category"] == "Chess"
    assert said["taste"] == {
        "text": "Me gusta el ajedrez rápido; nada de cocina",
        "topics": [{"topic": "Ajedrez", "weight": 0.8}],
        "stars": {"GothamChess": 5},  # by name, only the channels there are
        "liked": ["Blitz con suscriptores"],
    }
    assert said["next"] == [{"channel": "GothamChess", "title": "Torneo", "at": "2026-12-12 11:00"}]
    taste["text"] = "Ahora me gusta la cocina"
    await creators.digest(ANA, "x")
    assert len(assistant.asked) == 2  # a new taste is a new card


async def test_a_rank_that_fails_leaves_the_channels_unscored():
    def broken(person, items, channels):
        raise KeyError("episodes")

    creators = Sites(clock=Clock(), rank=broken)
    item = creators.follow(ANA, proposal=await proposal(creators, "twitch.tv/gothamchess"))
    creators.on_air = {item.id: [{"id": "tw:1", "title": "Blitz", "url": item.url}]}
    found = await creators.feed(ANA)
    assert [one["id"] for one in found["for_you"]] == ["tw:1"] and "score" not in found["live"][0]


# -- the page, the assistant -------------------------------------------------------------------------


@pytest.fixture
async def world(aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    demo = DemoCreators(DemoEsports())
    creators_mod.setup(app, demo, hub)
    return await aiohttp_client(app), demo, hub


async def test_the_ai_search_reaches_the_page_in_parts_and_older_pages_whole(world, monkeypatch):
    client, demo, _hub = world

    async def discover(query, person, _address, tell=None):
        if query == "down":
            raise TimeoutError
        if query == "x":
            raise CreatorsError("invalid_query")
        assert person == ANA
        if tell:
            await tell({"answer": "Hoy", "items": [], "more": True})
        return {"answer": "Hoy", "items": [1]}

    monkeypatch.setattr(demo, "discover", discover)

    async def lines(query):
        body = {"query": query, "stream": True}
        answer = await client.post("/api/creators/discover", json=body, headers=origin(client))
        assert answer.status == 200 and answer.content_type == "application/x-ndjson"
        return [json.loads(line) for line in (await answer.text()).splitlines()]

    assert await lines("ajedrez") == [
        {"type": "part", "answer": "Hoy", "items": [], "more": True},
        {"type": "done", "answer": "Hoy", "items": [1]},
    ]
    assert await lines("x") == [{"type": "error", "error": "invalid_query"}]
    assert await lines("down") == [{"type": "error", "error": "unavailable"}]
    whole = await client.post("/api/creators/discover", json={"query": "ajedrez"}, headers=origin(client))
    assert await whole.json() == {"ok": True, "answer": "Hoy", "items": [1]}
    foreign = {"Origin": "http://evil.example"}
    asked = await client.post("/api/creators/discover", json={"query": "ajedrez", "stream": True}, headers=foreign)
    assert asked.status == 403


async def test_the_page_follows_shares_and_drops_through_its_routes(world):
    client, demo, hub = world
    assert (await client.get("/api/creators", headers={"Origin": "http://evil.example"})).status == 403
    got = await (await client.get("/api/creators", headers=origin(client))).json()
    assert got["me"] == ANA and "tw:caedrel" not in [c["id"] for c in got["channels"]]  # Leo's own
    found = await (
        await client.post("/api/creators/check", json={"channel": "@veritasium"}, headers=origin(client))
    ).json()
    token = found["proposals"][0]["proposal"]
    body = {"proposal": token, "house": True, "topic": "Ciencia"}
    saved = await (await client.post("/api/creators/follow", json=body, headers=origin(client))).json()
    item = demo.channels[saved["id"]]
    assert item.house and item.topic == "Ciencia" and item.people == []
    shared = await client.patch(f"/api/creators/{item.id}", json={"share": LEO, "alert": True}, headers=origin(client))
    assert shared.status == 200 and item.people == [LEO] and item.alerts == [ANA]
    missing = await client.patch("/api/creators/tw:caedrel", json={"topic": "x"}, headers=origin(client))
    assert missing.status == 404  # Ana does not see Leo's own channel
    gone = await client.delete(f"/api/creators/{item.id}?from=house", headers=origin(client))
    assert gone.status == 200 and not item.house
    feed = await (await client.get("/api/creators/feed", headers=origin(client))).json()
    assert feed["ok"] and feed["live"][0]["name"] in ("GothamChess", "Lofi Girl")
    assert feed["for_you"] and feed["channels"]["tw:gothamchess"]["last"]["kind"] == "stream"
    older = await (await client.get("/api/creators/tw:gothamchess/episodes", headers=origin(client))).json()
    assert older["ok"] and older["more"] and older["cursor"] == "20" and len(older["items"]) == 20
    rest = await client.get("/api/creators/tw:gothamchess/episodes?cursor=20", headers=origin(client))
    assert not (await rest.json())["more"]
    before = older["items"][2]["start"]
    some = await client.get(f"/api/creators/tw:gothamchess/episodes?before={before}", headers=origin(client))
    assert all(one["start"] < before for one in (await some.json())["items"])
    assert (await client.get("/api/creators/tw:caedrel/episodes", headers=origin(client))).status == 404  # Leo's
    assert (await client.get("/api/creators/tw:gothamchess/episodes?before=ayer", headers=origin(client))).status == 400
    bad = await client.get("/api/creators/tw:gothamchess/episodes?cursor=a%20b", headers=origin(client))
    assert bad.status == 400 and (await bad.json())["error"] == "invalid_cursor"
    youtube = await client.get(f"/api/creators/yt:{KURZ}/episodes", headers=origin(client))
    assert [one["kind"] for one in (await youtube.json())["items"]] == ["video", "video"]
    hub_message = {"type": "creators", "creators": demo.describe()}
    assert "tw:caedrel" not in [c["id"] for c in hub.view(hub_message, Viewer(person=ANA))["creators"]["channels"]]


async def test_the_assistant_says_whats_on_and_follows_for_whoever_talks():
    hub = DemoHub()
    box = Toolbox(hub)
    box.creators = Sites()
    leo = Context(hub, Viewer(person=LEO), CHAT, "test")
    ask = {"channel": "ibai", "platform": None, "follow": True, "for_house": False}
    with pytest.raises(ToolError, match="no YouTube, Twitch or Kick channel"):
        await box.run("creators_follow", ask, leo)
    Sites.known[("twitch", "ibai")] = {"platform": "twitch", "handle": "ibai", "name": "Ibai"}
    Sites.known[("youtube", "@ibai")] = {
        "platform": "youtube",
        "handle": "@ibai",
        "channel_id": "UC" + "i" * 22,
        "name": "Lori",
    }
    try:
        with pytest.raises(ToolError, match="several sites"):
            await box.run("creators_follow", ask, leo)
        done = await box.run("creators_follow", {**ask, "platform": "twitch"}, leo)
    finally:
        del Sites.known[("twitch", "ibai")], Sites.known[("youtube", "@ibai")]
    assert done == {"ok": True, "followed": "Ibai", "url": "https://www.twitch.tv/ibai", "for": "them"}
    box.creators.on_air = {
        "tw:ibai": [{"id": "tw:ibai", "title": "Velada", "viewers": 3, "url": "https://www.twitch.tv/ibai"}]
    }
    feed = await box.run("creators_feed", {}, leo)
    assert feed["live"] == [
        {
            "channel": "Ibai",
            "title": "Velada",
            "viewers": 3,
            "category": None,
            "since": None,
            "url": "https://www.twitch.tv/ibai",
        }
    ]
    assert feed["following"][0]["next_stream"] is None and feed["following"][0]["last_broadcast"] is None
    assert (
        feed["following"][0]["theirs"]
        and (await box.run("creators_feed", {}, Context(hub, Viewer(person=ANA), CHAT, "t")))["following"] == []
    )
    gone = await box.run(
        "creators_follow", {"channel": "@ibai", "platform": None, "follow": False, "for_house": False}, leo
    )
    assert gone == {"ok": True, "unfollowed": "Ibai"} and not box.creators.channels


async def test_the_demo_house_has_everyones_channels_and_says_whats_on():
    demo = DemoCreators(DemoEsports())
    assert [c.name for c in demo.visible(LEO)] == ["Caedrel", "Kurzgesagt", "Cocina Fácil", "Lofi Girl"]
    feed = await demo.feed(ANA)
    assert {one["name"] for one in feed["live"]} == {"GothamChess", "Lofi Girl"}
    digest = await demo.digest(ANA, "x")
    assert digest["picks"] and "en directo" in digest["text"]
    leo = await demo.feed(LEO)
    caedrel = leo["channels"]["tw:caedrel"]
    assert caedrel["next"]["title"] and datetime.fromtimestamp(caedrel["next"]["start"]).hour == 20
    assert caedrel["last"]["seconds"] and caedrel["live"] == 1 and caedrel["new"] == 2
    on = next(one for one in leo["live"] if one["source"] == "tw:caedrel")
    assert on["category"] == "League of Legends" and on["started"] < demo.clock()
    assert {one["kind"] for one in leo["videos"]} == {"stream", "video"}
    tasteful = DemoCreators(DemoEsports(), taste=lambda person: {"topics": [{"topic": "Ajedrez", "weight": 0.5}]})
    assert "Como te gusta ajedrez" in (await tasteful.digest(ANA, "x"))["text"]
    assert isinstance(Channel(id="x", platform="twitch", name="x", handle="x").describe()["url"], str)
    await asyncio.sleep(0)


async def test_platform_search_is_explicit_same_origin_and_scoped_to_viewer(world):
    client, demo, _hub = world
    path = "/api/creators/find"
    before = demo.describe()
    body = {"query": "Caedrel"}
    assert (await client.post(path, json=body, headers={"Origin": "https://other.invalid"})).status == 403
    assert (await client.post(path, json={"query": 123}, headers=origin(client))).status == 400
    result = await (await client.post(path, json=body, headers=origin(client))).json()
    assert result["ok"] and not result["items"] and not result["channels"]
    assert before == demo.describe()
