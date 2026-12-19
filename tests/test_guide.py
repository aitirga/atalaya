"""What to watch: the catalog's facts, the model's picks, and an episode's title leading to its series."""

import gzip
import json

import pytest
from atalaya_server import assistant_routes, tv
from atalaya_server.appliances import find_appliances
from atalaya_server.catalog import IMDB_RATINGS, TVMAZE, Catalog, CatalogError, alike, fold
from atalaya_server.demo import DemoHub
from atalaya_server.guide import Guide, app_named, channel_app
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from atalaya_server.watching import WATCH_SECONDS, Show, Watching, demo_watching, playing_now, show_key
from test_assistant import make_client, origin

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)
BOX = "media_player.apple_tv_salon"
APPS = ["Crunchyroll", "Disney+", "HBO Max", "Netflix", "Prime Video", "Search", "TV"]


def show(title_id, name, year, channel=None, imdb=None, web=True):
    return {
        "id": title_id,
        "name": name,
        "premiered": f"{year}-02-18",
        "ended": None,
        "status": "Running",
        "genres": ["Drama", "Science-Fiction"],
        "summary": f"<p><b>{name}</b> is about &amp; so on.</p>",
        "language": "English",
        "averageRuntime": 50,
        "webChannel" if web else "network": {"name": channel} if channel else None,
        "externals": {"imdb": imdb},
        "image": {"medium": f"https://static.tvmaze.com/uploads/{title_id}.jpg"},
        "rating": {"average": 8.2},
    }


SEVERANCE = show(44933, "Severance", 2022, "Apple TV", "tt11280740")
FRIEREN = show(69956, "Frieren: Beyond Journey's End", 2023, "NTV", "tt22248376", web=False)
OFFICE_UK = show(2, "The Office", 2001, "BBC Two", "tt0290978", web=False)
OFFICE_US = show(526, "The Office", 2005, "NBC", "tt0386676", web=False)
RATINGS = b"tconst\taverageRating\tnumVotes\ntt0386676\t9.0\t750000\ntt11280740\t8.7\t381000\ntt22248376\t8.9\t92000\n"


class Web:
    """The catalog's sources, answered from here, counting what was asked."""

    def __init__(self):
        self.asked = []
        self.pages = {
            f"{TVMAZE}/search/shows?q=Severance": [{"show": SEVERANCE}],
            f"{TVMAZE}/search/shows?q=Separaci%C3%B3n": [],
            f"{TVMAZE}/search/shows?q=The%20Office": [{"show": OFFICE_UK}, {"show": OFFICE_US}],
            f"{TVMAZE}/search/shows?q=Frieren": [{"show": FRIEREN}],
            f"{TVMAZE}/search/shows?q=Frieren%3A%20Beyond%20Journey%27s%20End": [{"show": FRIEREN}],
            f"{TVMAZE}/search/shows?q=One%20Piece": [],
            f"{TVMAZE}/shows/69956": FRIEREN,
            f"{TVMAZE}/shows/44933": SEVERANCE,
            f"{TVMAZE}/shows/69956/episodes": [
                {"season": 1, "number": 11, "name": "Winter in the Northern Lands"},
                {"season": 1, "number": 12, "name": "A Real Hero"},
            ],
            f"{TVMAZE}/shows/44933/episodes": [
                {"season": 1, "number": 1, "name": "Good News About Hell"},
                {"season": 2, "number": 1, "name": "Hello, Ms. Cobel"},
            ],
        }

    async def __call__(self, url):
        self.asked.append(url)
        if url == IMDB_RATINGS:
            return gzip.compress(RATINGS)
        if url.startswith("https://static.tvmaze.com/"):
            return b"\xff\xd8poster"
        if url not in self.pages:
            raise CatalogError(f"nothing at {url}")
        return json.dumps(self.pages[url]).encode()


class Model:
    """The assistant's model: answers each job with what the test hands it."""

    enabled = True
    model = "main"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    async def structured(self, instructions, text, schema, *, model=None, effort="none", web=False, card=False):
        self.asked.append({"text": text, "model": model, "effort": effort, "web": web})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def pick(title, original, year, app=None, kind="series"):
    return {
        "title": title,
        "original_title": original,
        "year": year,
        "kind": kind,
        "app": app,
        "reason": f"Porque sí: {title}",
        "synopsis": f"De qué va {title}.",
    }


def test_names_are_compared_without_accents_or_case():
    assert fold("Separación: T2") == "separacion t2"
    assert alike("Séparation", "separation") == 1.0 and alike("", "x") == 0.0
    assert app_named("netflix", APPS) == "Netflix" and app_named("Filmin", APPS) is None
    assert channel_app("Apple TV", APPS) == "TV" and channel_app("HBO", APPS) == "HBO Max"
    assert channel_app("NTV", APPS) is None


async def test_a_series_filed_under_another_name_is_found_by_the_names_tvmaze_keeps(tmp_path):
    web = Web()
    grimgar = show(10763, "Hai to Gensou no Grimgar", 2016, "Tokyo MX", "tt5291230", web=False)
    stranger = show(7, "Quite Another Thing", 2016)
    web.pages[f"{TVMAZE}/search/shows?q=Grimgar%20of%20Fantasy%20and%20Ash"] = [{"show": grimgar}]
    web.pages[f"{TVMAZE}/shows/10763/akas"] = [{"name": "Grimgar of Fantasy and Ash", "country": None}]
    web.pages[f"{TVMAZE}/search/shows?q=Fantasy"] = [{"show": stranger}]
    web.pages[f"{TVMAZE}/shows/7/akas"] = [{"name": "Algo muy distinto", "country": None}]
    catalog = Catalog(tmp_path, web)
    assert (await catalog.best("Grimgar of Fantasy and Ash", 2016)).id == 10763
    assert (await catalog.best("Grimgar of Fantasy and Ash")).id == 10763
    assert web.asked.count(f"{TVMAZE}/shows/10763/akas") == 1  # asked once, then remembered
    assert await catalog.best("Fantasy", 2016) is None  # its other names say nothing of the kind


async def test_the_catalog_picks_by_year_reads_imdb_once_and_keeps_posters(tmp_path):
    web = Web()
    catalog = Catalog(tmp_path, web)
    assert (await catalog.best("The Office", 2005)).id == 526  # the year tells the two apart
    assert (await catalog.best("The Office")).id == 2  # without it, the first of that name
    assert await catalog.best("Separación") is None
    title = await catalog.best("Severance")
    assert (title.year, title.channel, title.summary) == (2022, "Apple TV", "Severance is about & so on.")

    assert await catalog.rated(["tt11280740", "tt0000000", "not an id"]) == {"tt11280740": (8.7, 381000)}
    assert await catalog.rated(["tt11280740", "tt0000000"]) == {"tt11280740": (8.7, 381000)}
    assert web.asked.count(IMDB_RATINGS) == 1  # the file is kept a week, and so is what was read in it

    assert await catalog.poster(44933) == (b"\xff\xd8poster", "image/jpeg")
    before = len(web.asked)
    assert (await catalog.poster(44933))[0] == b"\xff\xd8poster" and len(web.asked) == before
    again = Catalog(tmp_path, web)  # after a restart
    assert again.titles[44933].name == "Severance" and again.ratings["tt11280740"][:2] == (8.7, 381000)
    described = again.describe(again.titles[44933], (8.7, 381000))
    assert described["poster"] == "api/tv/poster/44933"
    assert described["imdb"] == {
        "id": "tt11280740",
        "url": "https://www.imdb.com/title/tt11280740/",
        "rating": 8.7,
        "votes": 381000,
    }


async def test_a_poster_only_comes_from_the_catalog_s_own_host(tmp_path):
    web = Web()
    web.pages[f"{TVMAZE}/shows/7"] = {**SEVERANCE, "id": 7, "image": {"medium": "http://192.168.1.1/admin.jpg"}}
    assert await Catalog(tmp_path, web).poster(7) is None
    assert not any("192.168" in url for url in web.asked)


async def test_the_model_picks_and_the_catalog_brings_the_facts(tmp_path):
    model = Model(
        {
            "titles": [
                pick("Separación", "Severance", 2022, "Netflix"),  # first aired on Apple TV: the catalog knows better
                pick("The Office", "The Office", 2005, "netflix"),
                pick("Frieren", "Frieren", 2023, "Filmin"),  # not an app of theirs
                pick("Dune", "Dune", 2021, "HBO Max", kind="film"),
            ]
        }
    )
    guide = Guide(Catalog(tmp_path, Web()), model)
    seen = Show(id="crunchyroll--frieren", app="Crunchyroll", name="Frieren", catalog=69956)
    found = await guide.find("  algo   como Separación ", apps=APPS, watched=[seen], lang="es")
    asked = json.loads(model.asked[0]["text"])
    assert asked == {
        "asked": "algo como Separación",
        "their_apps": APPS,
        "watched_lately": [{"name": "Frieren", "app": "Crunchyroll", "season": None}],
    }
    assert model.asked[0]["model"] == "main" and model.asked[0]["effort"] == "low"
    assert found["by"] == "ai"
    severance, office, frieren, dune = found["results"]
    assert (severance["title"], severance["name"], severance["catalog"]) == ("Separación", "Severance", 44933)
    assert (severance["app"], severance["app_source"]) == ("TV", "channel")
    assert severance["imdb"]["rating"] == 8.7 and severance["poster"] == "api/tv/poster/44933"
    assert severance["reason"] == "Porque sí: Separación" and severance["synopsis"] == "De qué va Separación."
    assert (office["catalog"], office["app"], office["app_source"], office["imdb"]["rating"]) == (
        526,
        "Netflix",
        "ai",
        9.0,
    )
    assert (frieren["app"], frieren["app_source"], frieren["watched"]) == ("Crunchyroll", "watched", seen.id)
    assert dune["kind"] == "film" and "catalog" not in dune and dune["app"] == "HBO Max" and dune["year"] == 2021


async def test_without_the_model_the_words_are_a_title(tmp_path):
    for assistant in (
        None,
        Model(RuntimeError("could not reach OpenAI")),
        Model(TimeoutError()),
        Model({"titles": []}),
    ):
        guide = Guide(Catalog(tmp_path, Web()), assistant)
        found = await guide.find("Severance", apps=APPS, watched=[], lang="es")
        assert found["by"] == "catalog" and [r["name"] for r in found["results"]] == ["Severance"]
        assert found["results"][0]["synopsis"] == "Severance is about & so on."
    assert (await Guide(Catalog(None, Web())).find("   ", apps=APPS, watched=[], lang="es"))["results"] == []


async def test_a_series_card_has_its_seasons_and_a_summary_in_spanish(tmp_path):
    model = Model({"original_title": "Severance", "year": 2022}, {"text": "Va de una oficina muy rara."})
    catalog = Catalog(tmp_path, Web())
    guide = Guide(catalog, model)
    info = await guide.info(name="Separación", apps=APPS, watched=[], lang="es")  # the model knows its original title
    assert (info["title"], info["name"], info["seasons"], info["episodes"]) == ("Separación", "Severance", 2, 2)
    assert info["synopsis"] == "Va de una oficina muy rara." and info["imdb"]["votes"] == 381000
    again = await guide.info(catalog_id=44933, apps=APPS, watched=[], lang="es")
    assert again["synopsis"] == "Va de una oficina muy rara." and len(model.asked) == 2  # translated once
    assert (await guide.info(catalog_id=44933, apps=APPS, watched=[], lang="en"))["synopsis"].startswith("Severance")
    assert await Guide(catalog).info(name="One Piece", apps=APPS, watched=[], lang="es") is None


async def test_an_episode_title_leads_to_its_series_only_when_the_catalog_agrees(tmp_path):
    model = Model({"series": ["Severance", "Frieren"]}, {"series": ["Severance"]})
    guide = Guide(Catalog(tmp_path, Web()), model)
    assert await guide.identify("Crunchyroll", "A Real Hero", []) == {
        "series": "Frieren: Beyond Journey's End",
        "catalog": 69956,
        "season": 1,
        "episode": 12,
    }
    assert model.asked[0]["web"] and model.asked[0]["model"] is None  # the quick model, looking it up
    assert await guide.identify("Crunchyroll", "A Made Up Episode", []) is None  # the model's guess has no such episode
    # A series already seen in that app is looked at first: the model is not asked.
    hit = await guide.identify("Crunchyroll", "Winter in the northern lands", [69956])
    assert hit["episode"] == 11 and len(model.asked) == 2
    assert await Guide(Catalog(tmp_path, Web())).identify("Crunchyroll", "A Real Hero", []) is None


def play(hub, **attributes):
    state = hub.states[BOX]
    state["s"] = "playing"
    state["a"] = {k: v for k, v in state["a"].items() if not k.startswith("media_") and k != "picture"}
    state["a"].update(attributes)


def test_where_it_was_left_counts_the_time_played_since_the_last_report():
    state = {
        "s": "playing",
        "a": {
            "media_title": "Arcane",
            "media_position": 100,
            "media_duration": 1470,
            "media_position_updated_at": "2026-12-06T21:00:00+00:00",
        },
    }
    reported = 1796590800.0  # that instant
    assert playing_now(state, reported + 600)["position"] == 700.0
    assert playing_now(state, reported + 9000)["position"] == 1470.0  # never past the end
    state["a"].pop("media_position_updated_at")
    assert playing_now(state, reported + 600)["position"] == 100.0


async def test_crunchyroll_s_episodes_are_kept_under_their_series(tmp_path):
    import asyncio

    hub = DemoHub()
    watching = Watching(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    watching.identify = Guide(Catalog(tmp_path, Web()), Model({"series": ["Frieren"]})).identify
    play(hub, app_name="Crunchyroll", media_title="A Real Hero", media_content_id="EPISODE-910891")
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)  # asks which series it is; no card yet
    assert watching.shows == {}
    await asyncio.gather(*watching._tasks)
    await watching.tick(WATCH_SECONDS + 5)
    series = watching.shows[show_key("Crunchyroll", "Frieren: Beyond Journey's End")]
    assert (series.series, series.season, series.episode, series.episode_title) == (True, 1, 12, "A Real Hero")
    assert series.catalog == 69956 and series.describe()["poster"] == "api/tv/poster/69956"

    # The next episode is found among that app's series, and a title nobody can place keeps the app's card.
    play(hub, app_name="Crunchyroll", media_title="Winter in the Northern Lands")
    await watching.tick(1000)
    await watching.tick(1000 + WATCH_SECONDS)
    await asyncio.gather(*watching._tasks)
    await watching.tick(1000 + WATCH_SECONDS + 5)
    assert (series.episode, series.episodes) == (11, 2)
    play(hub, app_name="Crunchyroll", media_title="Tráiler de algo")
    await watching.tick(2000)
    await watching.tick(2000 + WATCH_SECONDS)
    await asyncio.gather(*watching._tasks)
    await watching.tick(2000 + WATCH_SECONDS + 5)
    assert watching.shows[show_key("Crunchyroll", None)].name == "Tráiler de algo"
    again = Watching(hub, lambda: [], tmp_path)  # after a restart, what was placed is remembered
    assert again._identified["Crunchyroll|A Real Hero"]["catalog"] == 69956


async def test_a_series_named_by_its_app_gets_its_poster_from_the_catalog(tmp_path):
    import asyncio

    hub = DemoHub()
    watching = Watching(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    model = Model({"original_title": "Severance", "year": 2022})
    watching.locate = Guide(Catalog(tmp_path, Web()), model).locate
    play(hub, app_name="TV", media_series_title="Separación", media_title="Hacia la luz")
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    await asyncio.gather(*watching._tasks)
    show = watching.shows[show_key("TV", "Separación")]
    assert show.catalog == 44933 and show.describe()["poster"] == "api/tv/poster/44933"
    await watching.tick(WATCH_SECONDS + 5)
    assert len(model.asked) == 1 and not watching._tasks  # looked up once


@pytest.fixture
def hub(monkeypatch):
    for name, seconds in (
        ("TV_WAKE_SECONDS", 0.3),
        ("BOX_WAKE_SECONDS", 0.3),
        ("BOX_SETTLE_SECONDS", 0.0),
        ("POLL_SECONDS", 0.01),
        ("SEARCH_SETTLE_SECONDS", 0.0),
        ("TYPE_RETRY_SECONDS", 0.0),
    ):
        monkeypatch.setattr(tv, name, seconds)
    return DemoHub()


async def test_the_page_searches_reads_a_card_and_starts_a_series(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    headers = origin(client)
    watching = client.server.app[assistant_routes.TOOLBOX].watching
    watching.shows = demo_watching(hub, lambda: []).shows
    found = await (await client.post("/api/tv/tv_salon/find", json={"query": "algo nuevo"}, headers=headers)).json()
    assert found["ok"] and [r["name"] for r in found["results"]][:2] == ["Silo", "Dark"]
    silo = found["results"][0]
    assert (silo["app"], silo["imdb"]["rating"], silo["poster"]) == ("TV", 8.1, "api/tv/poster/6")
    by_name = await (await client.post("/api/tv/tv_salon/find", json={"query": "arcane"}, headers=headers)).json()
    assert by_name["results"][0]["watched"] == show_key("Netflix", "Arcane")

    poster = await client.get("/api/tv/poster/6", headers=headers)
    assert poster.status == 200 and poster.content_type == "image/svg+xml"
    assert (await client.get("/api/tv/poster/999", headers=headers)).status == 404

    card = await (await client.post("/api/tv/tv_salon/info", json={"catalog": 6, "lang": "es"}, headers=headers)).json()
    assert card["info"]["name"] == "Silo" and card["info"]["seasons"] == 2
    frieren = show_key("Crunchyroll", "Frieren")
    watching.shows[frieren].catalog = None
    card = await (await client.post("/api/tv/tv_salon/info", json={"show": frieren}, headers=headers)).json()
    assert card["info"]["watched"] == frieren and watching.shows[frieren].catalog == 2  # its poster, from now on
    nothing = await (await client.post("/api/tv/tv_salon/info", json={"name": "No existe"}, headers=headers)).json()
    assert nothing == {"ok": True, "info": None}

    # Starting a new one: everything on, the Apple TV's Search open and the title typed in it.
    started = await client.post("/api/tv/tv_salon/start", json={"mode": "search", "name": "Silo"}, headers=headers)
    body = await started.json()
    assert body["ok"] and body["typed"] and body["app"] == "Search"
    assert hub.typed == [(BOX, "Silo")] and hub.states["media_player.tv_salon"]["a"]["source"] == "Apple OTT"
    typed = await client.post("/api/tv/tv_salon/text", json={"text": "Silo t2"}, headers=headers)
    assert (await typed.json())["ok"] and hub.typed[-1] == (BOX, "Silo t2")

    opened = await client.post("/api/tv/tv_salon/start", json={"mode": "app", "app": "Netflix"}, headers=headers)
    assert (await opened.json())["app"] == "Netflix"
    no_field = await client.post("/api/tv/tv_salon/text", json={"text": "x"}, headers=headers)
    assert no_field.status == 400  # Netflix's home has no text field
    resumed = await client.post("/api/tv/tv_salon/start", json={"show": frieren}, headers=headers)
    assert (await resumed.json())["app"] == "Crunchyroll"
    refused = await client.post(
        "/api/tv/tv_salon/find", json={"query": "x"}, headers={"Origin": "https://evil.example"}
    )
    assert refused.status == 403


async def test_the_assistant_reads_a_series_card_and_searches_on_the_tv(hub):
    toolbox = Toolbox(hub)
    context = Context(hub, OWNER, CHAT, "127.0.0.1")
    info = await toolbox.run("tv_show_info", {"name": "dark"}, context)
    assert info["name"] == "Dark" and info["imdb"]["rating"] == 8.7 and "poster" not in info
    with pytest.raises(ToolError, match="original title"):
        await toolbox.run("tv_show_info", {"name": "No existe"}, context)
    searched = await toolbox.run("tv_search_on_tv", {"appliance": "tv_salon", "text": "Dark"}, context)
    assert searched["typed"] and hub.typed == [(BOX, "Dark")]


async def test_more_is_asked_for_with_what_was_already_shown(tmp_path):
    model = Model(
        {
            "titles": [
                pick("Separación", "Severance", 2022, "TV"),  # the model repeats one: it is left out
                pick("The Office", "The Office", 2005, "Netflix"),
            ]
        }
    )
    guide = Guide(Catalog(tmp_path, Web()), model)
    found = await guide.find(
        "algo de oficinas", apps=APPS, watched=[], lang="es", skip=["Separación", "Severance", " "]
    )
    assert json.loads(model.asked[0]["text"])["already_shown"] == ["Separación", "Severance"]
    assert [result["title"] for result in found["results"]] == ["The Office"]
    plain = await Guide(Catalog(tmp_path, Web())).find(
        "Severance", apps=APPS, watched=[], lang="es", skip=["severance"]
    )
    assert plain == {"by": "catalog", "results": []}


async def test_the_page_asks_for_more_titles(aiohttp_client):
    from atalaya_server.demo import DemoHub
    from test_assistant import make_client, origin

    client = await make_client(aiohttp_client, DemoHub())
    first = await (await client.post("/api/tv/tv_salon/find", json={"query": "algo"}, headers=origin(client))).json()
    shown = [result["title"] for result in first["results"]]
    assert len(shown) > 2
    asked = {"query": "algo", "skip": shown[:2]}
    more = await (await client.post("/api/tv/tv_salon/find", json=asked, headers=origin(client))).json()
    assert [result["title"] for result in more["results"]] == shown[2:]
