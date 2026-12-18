import asyncio
import shutil
import struct

import pytest
from atalaya_server import announce, assistant_routes, audio
from atalaya_server.ai import Assistant
from atalaya_server.announce import AnnounceError, Announcer
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import HubError
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import MCP, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import TOKEN, WEB, origin

TTS = "media-source://tts/tts.demo_voz?message="
SOUNDS = "media-source://media_source/local/avisos/"
VOICE = f"{SOUNDS}voz/"


def wav(seconds=1.0, rate=24000):
    """A quiet mono 16-bit WAV file of this length, as the page records them."""
    data = b"\x00\x00" * int(seconds * rate)
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data))
    return header + data


def said(hub, media):
    """What a speech file played by a speaker holds."""
    assert media.startswith(VOICE), media
    return hub.saved_speech[media]


@pytest.fixture
def hub():
    return DemoHub()


@pytest.fixture
def announcer(hub):
    return Announcer(hub)


async def finished(announcer):
    while announcer._running:  # an event starts the announcement it plans
        await asyncio.gather(*announcer._running)
        # gather can return synchronously for completed tasks. Let their discard callbacks run.
        await asyncio.sleep(0)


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
        "recorded": False,
        "volume": 0.6,
    }
    await finished(announcer)
    for speaker in ("media_player.homepod_salon", "media_player.homepod_estudio"):
        sound, words = [media for who, media in hub.played if who == speaker]
        assert sound == f"{SOUNDS}aviso.mp3" and said(hub, words) == f"{TTS}Hola"
    assert len(hub.saved_speech) == 1  # said once, played in both rooms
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
    [(speaker, words)] = hub.played
    assert speaker == "media_player.homepod_estudio" and said(hub, words) == f"{TTS}A%20cenar"
    with pytest.raises(ToolError, match="no speaker in 'garaje'"):
        await box.run("announce", {"rooms": ["garaje"], "message": "x", "sound": None, "volume": None}, context)


async def test_the_same_words_are_kept_once_and_reused(hub, announcer):
    for _ in range(2):
        announcer.start(await announcer.plan(["estudio"], "La cena está lista"), "test")
        await finished(announcer)
    assert len(hub.saved_speech) == 1
    fresh = Announcer(hub)  # after a restart, the file in the folder is found again
    fresh.start(await fresh.plan(["salon"], "La cena está lista"), "test")
    await finished(fresh)
    assert len(hub.saved_speech) == 1 and len({media for _, media in hub.played}) == 1


async def test_speech_plays_live_when_it_cannot_be_kept(hub, announcer, monkeypatch):
    async def refuse(*_args):
        raise HubError("no REST API")

    monkeypatch.setattr(hub, "save_speech", refuse)
    announcer.start(await announcer.plan(["estudio"], "Hola"), "test")
    await finished(announcer)
    assert hub.played == [("media_player.homepod_estudio", f"{TTS}Hola")]


async def test_home_assistant_announces_with_an_event(hub, announcer):
    hub._put("media_player.homepod_salon_2", "off", "HomePod Salón (2)", "salon", supported_features=448439)
    hub.on_announce({"speakers": ["media_player.homepod_salon_2"], "sound": "timbre", "volume": 0.3})
    await finished(announcer)
    assert hub.played == [("media_player.homepod_salon", f"{SOUNDS}timbre.mp3")]  # the room's speaker
    hub.played.clear()
    hub.on_announce({"rooms": ["garaje"], "message": "Hola"})  # logged, nothing plays
    await finished(announcer)
    assert hub.played == []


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


async def test_a_recorded_message_plays_after_the_sound(client, hub):
    kept = await client.post(
        "/api/announce/recording", data=wav(2.5), headers={**origin(client), "Content-Type": "audio/wav"}
    )
    assert kept.status == 200
    recording = await kept.json()
    assert recording["seconds"] == 2.5 and recording["recording"].startswith("grabacion-")
    answer = await client.post(
        "/api/announce",
        json={"rooms": ["salon"], "sound": "aviso", "recording": recording["recording"]},
        headers=origin(client),
    )
    assert answer.status == 200 and (await answer.json())["recorded"] is True
    await finished(client.announcer)
    assert hub.played == [
        ("media_player.homepod_salon", f"{SOUNDS}aviso.mp3"),
        ("media_player.homepod_salon", f"{VOICE}{recording['recording']}"),
    ]
    gone = await client.post(
        "/api/announce", json={"rooms": ["salon"], "recording": "grabacion-x.wav"}, headers=origin(client)
    )
    assert gone.status == 400 and "record it again" in (await gone.json())["error"]


async def test_only_wav_recordings_from_the_page_are_kept(client, hub):
    headers = {**origin(client), "Content-Type": "audio/wav"}
    not_wav = await client.post("/api/announce/recording", data=b"OggS" + b"\x00" * 60, headers=headers)
    assert not_wav.status == 400 and "not a WAV" in (await not_wav.json())["error"]
    too_long = await client.post("/api/announce/recording", data=wav(62, rate=8000), headers=headers)
    assert too_long.status == 400 and "longer than 60 seconds" in (await too_long.json())["error"]
    webm = await client.post(
        "/api/announce/recording", data=wav(), headers={**origin(client), "Content-Type": "audio/webm"}
    )
    assert webm.status == 415
    elsewhere = await client.post(
        "/api/announce/recording", data=wav(), headers={"Origin": "https://evil.example", "Content-Type": "audio/wav"}
    )
    assert elsewhere.status == 403
    assert hub.saved_audio == {}


async def test_only_the_last_recordings_are_kept(hub, announcer):
    hub.saved_audio[f"{VOICE}grabacion-left-by-an-earlier-run.wav"] = b""
    names = [(await announcer.keep_recording(wav(0.1 + i / 100)))["recording"] for i in range(7)]
    assert sorted(hub.saved_audio) == sorted(f"{VOICE}{name}" for name in names[-announce.KEEP_RECORDINGS :])
    with pytest.raises(AnnounceError, match="no longer kept"):
        await announcer.plan(["salon"], recording=names[0])


@pytest.fixture
def joining(hub, announcer, tmp_path, monkeypatch):
    """The sounds in a media folder of their own, speech from Home Assistant, and a joiner that records what it joined."""
    (tmp_path / "avisos").mkdir()
    for name in ("aviso", "timbre", "alarma", "lavadora"):
        (tmp_path / "avisos" / f"{name}.mp3").write_bytes(f"<{name}>".encode())
    announcer.media_dir = tmp_path
    joined = []

    async def fetch_media(content_id):
        return f"<{content_id}>".encode()

    async def join_audio(parts):
        joined.append(parts)
        return b"|".join(parts)

    monkeypatch.setattr(hub, "fetch_media", fetch_media)
    monkeypatch.setattr(audio, "join_audio", join_audio)
    return joined


async def test_the_parts_of_an_announcement_play_as_one_file(hub, announcer, joining):
    kept = await announcer.keep_recording(wav(0.5))
    plan = await announcer.plan(["salon", "estudio"], "Bajad", "aviso", 0.5, kept["recording"])
    for _ in range(2):
        announcer.start(plan, "test")
        await finished(announcer)
    [parts] = joining  # joined once, played twice
    assert parts == [b"<aviso>", f"<{TTS}Bajad>".encode(), wav(0.5)]
    [clip] = [media for media in hub.saved_audio if "/mensaje-" in media]
    assert hub.saved_audio[clip] == b"|".join(parts)
    assert hub.played == [("media_player.homepod_salon", clip), ("media_player.homepod_estudio", clip)] * 2


async def test_parts_that_cannot_be_joined_play_one_after_another(hub, announcer, joining, monkeypatch):
    async def broken(_parts):
        raise audio.AudioError("ffmpeg is not installed")

    monkeypatch.setattr(audio, "join_audio", broken)
    announcer.start(await announcer.plan(["estudio"], "Hola", "timbre"), "test")
    await finished(announcer)
    sound, words = [media for _, media in hub.played]
    assert sound == f"{SOUNDS}timbre.mp3" and said(hub, words) == f"{TTS}Hola"


async def test_one_part_alone_is_not_joined(hub, announcer, joining):
    announcer.start(await announcer.plan(["estudio"], None, "alarma"), "test")
    await finished(announcer)
    assert joining == [] and hub.played == [("media_player.homepod_estudio", f"{SOUNDS}alarma.mp3")]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
async def test_ffmpeg_joins_the_parts_with_a_pause_between_them():
    joined = await audio.join_audio([wav(0.5, rate=44100), wav(1.0)])
    seconds = announce.wav_seconds(joined)
    expected = 0.5 + audio.GAP_SECONDS + 1.0 + audio.LEAD_SECONDS
    assert abs(seconds - expected) < 0.05 and struct.unpack_from("<I", joined, 24)[0] == audio.RATE
    with pytest.raises(audio.AudioError, match="could not join"):
        await audio.join_audio([b"not audio at all"])


def with_echo(hub, area, slug, volume=0.2):
    """An Echo in a room, as Home Assistant's Alexa Devices integration gives it."""
    common = {"_platform": "alexa_devices", "_device": f"Echo {slug}"}
    hub._put(
        f"media_player.echo_{slug}",
        "idle",
        f"Echo {slug}",
        area,
        volume_level=volume,
        supported_features=5644,
        **common,
    )
    hub._put(f"notify.echo_{slug}_speak", "unknown", f"Echo {slug} speak", area, **common)
    hub._put(f"notify.echo_{slug}_announce", "unknown", f"Echo {slug} announce", area, **common)


@pytest.fixture
def waits(announcer):
    """The waits on an Echo, not waited."""
    waited = []
    announcer.pause = lambda seconds: waited.append(seconds) or asyncio.sleep(0)
    return waited


async def test_a_room_with_a_speaker_keeps_it_and_one_without_uses_its_echo(hub, announcer, waits):
    with_echo(hub, "salon", "studio")
    with_echo(hub, "estudio", "dot")
    hub.states["media_player.homepod_estudio"]["s"] = "unknown"  # a HomePod taken away
    assert announcer.speakers() == {
        "dormitorio": "media_player.homepod_dormitorio",
        "salon": "media_player.homepod_salon",
    }  # never an Echo: it plays no files
    plan = await announcer.plan(["salon", "estudio"], "La cena & el postre", "timbre", 0.6)
    assert plan.speakers == {"salon": "media_player.homepod_salon"} and list(plan.echos) == ["estudio"]
    assert announcer.start(plan, "test")["speakers"] == ["media_player.homepod_salon", "media_player.echo_dot"]
    await finished(announcer)
    assert [who for who, _ in hub.played].count("media_player.homepod_salon") == 2  # the sound, the words
    assert (
        "notify.echo_dot_speak",
        "send_message:<speak>"
        '<audio src="soundbank://soundlibrary/home/amzn_sfx_doorbell_chime_01"/>La cena &amp; el postre'
        "</speak>",
    ) in hub.played
    assert not any("echo_studio" in who for who, _ in hub.played)
    assert waits == [pytest.approx(announce.ECHO_SOUND_SECONDS + announce.ECHO_SPEECH_SECONDS + 19 / 12)]
    assert hub.states["media_player.echo_dot"]["a"]["volume_level"] == 0.2  # back as it was

    hub.played.clear()
    announcer.start(await announcer.plan(["estudio"], "Hola"), "test")
    await finished(announcer)
    assert hub.played == [("notify.echo_dot_speak", "send_message:Hola")]  # no sound: plain words


async def test_what_the_house_says_goes_to_the_echo_first(hub, announcer, waits):
    with_echo(hub, "salon", "studio")
    plan = await announcer.plan(["salon", "estudio"], "La lavadora ha terminado", echo_first=True)
    assert list(plan.echos) == ["salon"] and plan.speakers == {"estudio": "media_player.homepod_estudio"}


async def test_a_recording_plays_on_the_speaker_and_skips_a_room_with_only_an_echo(hub, announcer, waits):
    with_echo(hub, "estudio", "dot")
    with_echo(hub, "cocina", "cocina")
    recording = (await announcer.keep_recording(wav()))["recording"]
    plan = await announcer.plan(["estudio", "cocina"], None, None, None, recording, echo_first=True)
    assert plan.speakers == {"estudio": "media_player.homepod_estudio"} and plan.echos == {}
    assert announcer.start(plan, "test")["left_out"] == ["Cocina"]
    await finished(announcer)
    assert [who for who, _ in hub.played] == ["media_player.homepod_estudio"]
    with pytest.raises(AnnounceError, match="cannot play in Cocina: an Echo only says written words"):
        await announcer.plan(["cocina"], None, None, None, recording)


async def test_the_page_sees_the_rooms_with_an_echo(hub, announcer):
    with_echo(hub, "estudio", "dot")
    with_echo(hub, "cocina", "cocina")
    rooms = {room["area"]: room for room in announcer.describe()["rooms"]}
    assert rooms["cocina"] == {
        "area": "cocina",
        "name": "Cocina",
        "speaker": "media_player.echo_cocina",
        "echo": True,
        "records": False,
    }
    assert rooms["estudio"]["records"] is True and rooms["salon"]["echo"] is False
    assert rooms["estudio"]["speaker"] == "media_player.homepod_estudio"  # its speaker first, as the intercom
    plan = await announcer.plan(["all"], "Hola")
    assert list(plan.echos) == ["cocina"] and set(plan.speakers) == {"salon", "dormitorio", "estudio"}
