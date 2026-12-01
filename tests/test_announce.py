import asyncio

import pytest
from atalaya_server import announce, assistant_routes
from atalaya_server.ai import Assistant
from atalaya_server.announce import AnnounceError, Announcer
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import MCP, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import TOKEN, WEB, origin

TTS = "media-source://tts/tts.demo_voz?message="
SOUNDS = "media-source://media_source/local/avisos/"


@pytest.fixture
def hub():
    return DemoHub()


@pytest.fixture
def announcer(hub):
    return Announcer(hub)


async def finished(announcer):
    await asyncio.gather(*announcer._running)


def test_one_speaker_per_room_and_never_a_tv(hub, announcer):
    hub._put("media_player.homepod_salon_2", "off", "HomePod Salón (2)", "salon", supported_features=448439)
    hub._put("media_player.tv", "on", "Tele", "dormitorio", supported_features=448439, device_class="tv")
    hub._put("media_player.radio", "on", "Radio sin play_media", "terraza", supported_features=4)
    assert announcer.speakers() == {
        "dormitorio": "media_player.homepod_dormitorio",
        "estudio": "media_player.homepod_estudio",
        "salon": "media_player.homepod_salon",
    }


def test_the_voice_prefers_anything_to_google_translate(hub, announcer):
    hub._put("tts.google_translate_es_com", "unknown", "Google", _platform="google_translate")
    assert announcer.voice() == "tts.demo_voz"
    del hub.states["tts.demo_voz"]
    assert announcer.voice() == "tts.google_translate_es_com"
    assert announcer._speech("Hola, ¿qué tal?").endswith("?message=Hola%2C%20%C2%BFqu%C3%A9%20tal%3F&language=es")


async def test_a_plan_checks_rooms_sounds_text_and_volume(announcer):
    plan = await announcer.plan(["Salón", "estudio"], " La cena está lista ", "aviso", 0.05)
    assert plan.speakers == {"salon": "media_player.homepod_salon", "estudio": "media_player.homepod_estudio"}
    assert plan.message == "La cena está lista" and plan.sound == f"{SOUNDS}aviso.mp3" and plan.volume == 0.1
    assert len((await announcer.plan(["all"], None, "timbre")).speakers) == 3

    for rooms, message, sound, wrong in (
        (["cocina"], "hola", None, "no speaker in 'cocina'"),
        ([], "hola", None, "rooms is a list"),
        (["salon"], None, None, "say something or choose a sound"),
        (["salon"], "x" * 301, None, "longer than 300"),
        (["salon"], None, "sirena", "the sounds are: alarma, aviso, lavadora, timbre"),
    ):
        with pytest.raises(AnnounceError, match=wrong):
            await announcer.plan(rooms, message, sound)


async def test_each_speaker_plays_the_sound_then_the_words_and_gets_its_volume_back(hub, announcer):
    hub.states["media_player.homepod_salon"]["a"]["volume_level"] = 0.33
    del hub.states["media_player.homepod_estudio"]["a"]["volume_level"]  # a stereo pair reports none
    plan = await announcer.plan(["salon", "estudio"], "Hola", "aviso", 0.6)
    told = announcer.start(plan, "test")
    assert told == {
        "rooms": ["Salón", "Estudio"],
        "speakers": ["media_player.homepod_salon", "media_player.homepod_estudio"],
        "sound": "aviso",
        "spoken": True,
        "volume": 0.6,
    }
    await finished(announcer)
    for speaker in ("media_player.homepod_salon", "media_player.homepod_estudio"):
        assert [media for who, media in hub.played if who == speaker] == [f"{SOUNDS}aviso.mp3", f"{TTS}Hola"]
    assert hub.states["media_player.homepod_salon"]["a"]["volume_level"] == 0.33
    assert hub.states["media_player.homepod_estudio"]["a"]["volume_level"] == 0.6  # unknown before: left as played


async def test_models_announce_through_the_tool(hub):
    box = Toolbox(hub)
    context = Context(hub, Viewer(address="mcp", everyone=True), MCP, "mcp")
    options = await box.run("announce_options", {}, context)
    assert options["sounds"] == ["alarma", "aviso", "lavadora", "timbre"] and options["speaks"] is True
    assert [room["area"] for room in options["rooms"]] == ["dormitorio", "estudio", "salon"]
    done = await box.run(
        "announce", {"rooms": ["estudio"], "message": "A cenar", "sound": None, "volume": None}, context
    )
    assert done["rooms"] == ["Estudio"] and done["volume"] == 0.5
    await finished(box.announcer)
    assert hub.played == [("media_player.homepod_estudio", f"{TTS}A%20cenar")]
    with pytest.raises(ToolError, match="no speaker in 'garaje'"):
        await box.run("announce", {"rooms": ["garaje"], "message": "x", "sound": None, "volume": None}, context)


@pytest.fixture
async def client(aiohttp_client, hub):
    toolbox = Toolbox(hub)
    app = create_app(hub, static_dir=WEB, language="es")
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, TOKEN))
    announce.setup(app, toolbox.announcer)
    client = await aiohttp_client(app)
    client.announcer = toolbox.announcer
    return client


async def test_the_page_lists_the_options_and_announces(client, hub):
    options = await (await client.get("/api/announce")).json()
    assert options["sounds"] == ["alarma", "aviso", "lavadora", "timbre"]
    answer = await client.post(
        "/api/announce", json={"rooms": ["dormitorio"], "sound": "timbre"}, headers=origin(client)
    )
    assert answer.status == 200 and (await answer.json())["rooms"] == ["Dormitorio"]
    await finished(client.announcer)
    assert hub.played == [("media_player.homepod_dormitorio", f"{SOUNDS}timbre.mp3")]
    wrong = await client.post("/api/announce", json={"rooms": ["salon"]}, headers=origin(client))
    assert wrong.status == 400 and "say something" in (await wrong.json())["error"]


async def test_other_websites_cannot_announce(client):
    refused = await client.post(
        "/api/announce", json={"rooms": ["salon"], "sound": "alarma"}, headers={"Origin": "https://evil.example"}
    )
    assert refused.status == 403
    sneaky = await client.get("/api/announce", headers={"Sec-Fetch-Site": "cross-site"})
    assert sneaky.status == 403


async def test_mcp_clients_see_the_announce_tools(client):
    auth = {"Authorization": f"Bearer {TOKEN}"}
    tools = await (
        await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=auth)
    ).json()
    listed = {tool["name"]: tool for tool in tools["result"]["tools"]}
    assert listed["announce"]["annotations"]["readOnlyHint"] is False
    assert listed["announce_options"]["annotations"]["readOnlyHint"] is True
