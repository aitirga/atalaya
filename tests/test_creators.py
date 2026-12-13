"""The channels each person follows: what is checked, who sees what, sharing, what they have on, the AI and alerts."""

import asyncio
import json

import pytest
from atalaya_server import creators as creators_mod
from atalaya_server.app import create_app
from atalaya_server.creators import Channel, Creators, CreatorsError, DemoCreators, checked, sources
from atalaya_server.demo import DemoHub
from atalaya_server.esports import DemoEsports, Esports, count_of, parse_youtube_streams
from atalaya_server.hub import Hub
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer, channels_seen
from test_assistant import WEB, origin
from test_esports import NOW, Clock, FakeBudget

LOFI = "UCSJ4gkVC6NrvII8umztf0Ow"
KURZ = "UCsXVk37bltHxD1rDPwtNM8Q"
ANA, LEO = "person.ana", "person.leo"


def lockup(video, title, badge, text):
    """One video card of a channel's streams tab, as YouTube draws it."""
    overlay = {"thumbnailBottomOverlayViewModel": {"badges": [{"thumbnailBadgeViewModel": {"badgeStyle": badge}}]}}
    rows = [{"metadataParts": [{"text": {"content": text}}]}]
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
    assert sources("ibai") == [("youtube", "@ibai"), ("twitch", "ibai")]  # a bare name may be either site's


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

    async def structured(self, instructions, text, schema, **options):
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
    assert said == {
        "request": "música para estudiar y ajedrez",
        "esports_games": {"chess": "Ajedrez", "lol": "League of Legends"},
    }
    assert options["web"] and assistant.budget.taken == [("quick", "1.2.3.4")]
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
    assert said["live"] == [{"id": "tw:1", "channel": "GothamChess", "topic": None, "title": "Blitz", "viewers": None}]
    await creators.digest(ANA, "1.2.3.4")
    assert len(assistant.asked) == 1  # kept while the same things are on
    with_spoilers = Sites(assistant=FakeAssistant({"headline": "", "text": "", "picks": []}), spoilers=lambda: True)
    await with_spoilers.digest(LEO, "x")
    assert "never say, hint" not in with_spoilers.assistant.asked[0][0]


# -- the page, the assistant -------------------------------------------------------------------------


@pytest.fixture
async def world(aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    demo = DemoCreators(DemoEsports())
    creators_mod.setup(app, demo, hub)
    return await aiohttp_client(app), demo, hub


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
    hub_message = {"type": "creators", "creators": demo.describe()}
    assert "tw:caedrel" not in [c["id"] for c in hub.view(hub_message, Viewer(person=ANA))["creators"]["channels"]]


async def test_the_assistant_says_whats_on_and_follows_for_whoever_talks():
    hub = DemoHub()
    box = Toolbox(hub)
    box.creators = Sites()
    leo = Context(hub, Viewer(person=LEO), CHAT, "test")
    ask = {"channel": "ibai", "platform": None, "follow": True, "for_house": False}
    with pytest.raises(ToolError, match="no YouTube or Twitch channel"):
        await box.run("creators_follow", ask, leo)
    Sites.known[("twitch", "ibai")] = {"platform": "twitch", "handle": "ibai", "name": "Ibai"}
    Sites.known[("youtube", "@ibai")] = {
        "platform": "youtube",
        "handle": "@ibai",
        "channel_id": "UC" + "i" * 22,
        "name": "Lori",
    }
    try:
        with pytest.raises(ToolError, match="both sites"):
            await box.run("creators_follow", ask, leo)
        done = await box.run("creators_follow", {**ask, "platform": "twitch"}, leo)
    finally:
        del Sites.known[("twitch", "ibai")], Sites.known[("youtube", "@ibai")]
    assert done == {"ok": True, "followed": "Ibai", "url": "https://www.twitch.tv/ibai", "for": "them"}
    box.creators.on_air = {
        "tw:ibai": [{"id": "tw:ibai", "title": "Velada", "viewers": 3, "url": "https://www.twitch.tv/ibai"}]
    }
    feed = await box.run("creators_feed", {}, leo)
    assert feed["live"] == [{"channel": "Ibai", "title": "Velada", "viewers": 3, "url": "https://www.twitch.tv/ibai"}]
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
    assert isinstance(Channel(id="x", platform="twitch", name="x", handle="x").describe()["url"], str)
    await asyncio.sleep(0)
