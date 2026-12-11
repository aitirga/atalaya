"""Announcements on the house's speakers: a sound, a few spoken words, or both, in the rooms chosen.

A speaker is a media player that sits in an area, can play media and is not a
television (HomePods, Sonos, Google speakers...). Each room uses one of them, the
first by entity id, so the second half of a stereo pair is not sent the same sound.

A speaker that Home Assistant cannot reach (unknown, unavailable) does not count. An Echo
is used in a room without a speaker; for what the house itself says (`echo_first`: the
voice notices) it goes first. Alexa does not play what it is sent (its play_media searches
its music for the words), so an Echo says the message with Alexa's own voice (its
`notify.<echo>_speak`), in SSML after one of Amazon's sounds like the one chosen
(`<audio src="soundbank://...">`, tried on an Echo Dot on 2026-12-11). A recorded message
only plays on a speaker: a room with only an Echo is left out of it (an error when no
room chosen can play it).

The sounds are the audio files in Home Assistant's media folder `avisos`
(/media/avisos). The words are spoken by Home Assistant's own text-to-speech, with
the most natural voice installed: any engine before Google Translate. The speech
is kept as a file in /media/avisos/voz before it plays (and reused when the same
words come again): AirPlay speakers decode a URL as it arrives and cannot start on
speech a cloud voice is still generating. Each speaker turns to the volume asked,
plays the sound, then the words, and goes back to the volume it had when Home
Assistant knows it. The rooms play at the same time, and an announcement waits for
the one before it to end.

A message can also be recorded on the page (the intercom): the browser sends it as a
WAV file to /api/announce/recording, which keeps it in /media/avisos/voz as
grabacion-<when>.wav (WAV, because AirPlay speakers decode MP3, WAV, FLAC and Ogg,
not what browsers record to) and answers with its name; the announcement then names
it as `recording` and plays it after the sound and the words. Only the last few
recordings are kept.

An announcement of more than one part plays as one file: the sound, the speech and
the recording are joined (audio.py) into /media/avisos/voz/mensaje-<hash>.wav, made
before any speaker starts and reused when the same announcement comes again. Each
play_media on an AirPlay speaker sets up a session of its own, so parts played one
after another had seconds of silence between them. The sounds are read from the
media folder itself (mapped into the app at /media) or else fetched from Home
Assistant. When the parts cannot be joined they play one after another, as before.

The page posts to /api/announce (same origin, like the shopping list); the chat,
the voice assistant and MCP clients use the `announce` tool; Home Assistant's
automations and scripts fire the event `atalaya_announce` with the same fields
(rooms, or speakers by entity id; message; sound; volume).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import struct
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from aiohttp import web

from . import audio
from .appliances import is_streamer
from .hub import Hub, HubError, log

LOCAL_MEDIA = "media-source://media_source/local/"
SOUNDS_FOLDER = f"{LOCAL_MEDIA}avisos"
SPEECH_FOLDER = f"{SOUNDS_FOLDER}/voz"
SOUND_SUFFIXES = (".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac")
SOUNDS_FRESH_SECONDS = 300
MAX_MESSAGE = 300
MIN_VOLUME, MAX_VOLUME, DEFAULT_VOLUME = 0.1, 1.0, 0.5
PLAY_MEDIA = 512  # MediaPlayerEntityFeature.PLAY_MEDIA
BASIC_VOICES = frozenset({"google_translate"})  # robotic: used only when there is nothing better
RECORDING_PREFIX = "grabacion-"
MAX_RECORDING_BYTES = 4 * 1024 * 1024
MAX_RECORDING_SECONDS = 61
KEEP_RECORDINGS = 5
CLIP_PREFIX = "mensaje-"
KEEP_CLIPS = 12
WHOLE_HOUSE = frozenset({"all", "todas", "todo", "toda_la_casa", "casa", "home", "house", "everywhere"})
ALEXA = frozenset({"alexa_devices", "alexa_media"})
UNREACHABLE = frozenset({"unknown", "unavailable"})
# Amazon's sounds an Echo plays in place of the house's own (/media/avisos), by the name of that sound.
SOUNDBANK = "soundbank://soundlibrary/"
ECHO_SOUNDS = {
    "timbre": "home/amzn_sfx_doorbell_chime_01",
    "puerta": "home/amzn_sfx_doorbell_01",
    "alarma": "scifi/amzn_sfx_scifi_alarm_01",
}
ECHO_SOUND = "home/amzn_sfx_doorbell_chime_01"  # any other sound
# Alexa speaks a while after it is told to: the volume goes back once it has surely finished.
ECHO_SOUND_SECONDS, ECHO_SPEECH_SECONDS, ECHO_CHARACTERS_PER_SECOND = 3.0, 4.0, 12.0


class AnnounceError(ValueError):
    """The announcement cannot be made as asked; the message says why."""


@dataclass(frozen=True)
class Echo:
    """An Echo in a room: its media player (for the volume) and the notify entity that speaks on it."""

    player: str
    voice: str


@dataclass(frozen=True)
class Plan:
    speakers: dict[str, str]  # area id -> media player
    sound: str | None  # media content id
    sound_name: str | None
    message: str | None
    volume: float
    recording: str | None = None  # media content id of a recorded message
    echos: dict[str, Echo] = field(default_factory=dict)  # area id -> the Echo that says it there
    left_out: tuple[str, ...] = ()  # area ids that cannot play the recording (an Echo alone)

    def echo_says(self) -> str:
        """What an Echo is sent: the words, in SSML after Amazon's sound when there is one."""
        if not self.sound_name:
            return self.message or ""
        audio = f'<audio src="{SOUNDBANK}{ECHO_SOUNDS.get(self.sound_name, ECHO_SOUND)}"/>'
        return f"<speak>{audio}{xml_escape(self.message or '')}</speak>"


class Announcer:
    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self._turn = asyncio.Lock()
        self._running: set[asyncio.Task[None]] = set()
        self._sounds: dict[str, str] = {}
        self._sounds_at = 0.0
        self._said: dict[str, str] = {}  # speech already kept in a file: its name -> media id
        self._recordings: OrderedDict[str, str] = OrderedDict()  # recorded messages, oldest first: name -> media id
        self._recorded: dict[str, bytes] = {}  # media id -> the recording itself, to join it without fetching it
        self._clips: OrderedDict[str, str] = OrderedDict()  # joined announcements, oldest first: name -> media id
        self._sounds_audio: dict[str, bytes] = {}  # media id -> a sound's file
        self._swept: set[str] = set()  # the prefixes whose files left by an earlier run are deleted
        self.media_dir = Path(os.environ.get("ATALAYA_MEDIA_DIR", "/media"))
        self.pause = asyncio.sleep  # waits on an Echo (tests do not wait)
        hub.on_announce = self.from_event

    # -- what there is --------------------------------------------------------

    def speakers(self) -> dict[str, str]:
        """One speaker per area that has any: area id -> media player (never an Echo, see echos)."""
        found: dict[str, str] = {}
        for entity_id in sorted(self.hub.states):
            if not entity_id.startswith("media_player."):
                continue
            entry = self.hub.entities.get(entity_id) or {}
            attributes = self.hub.states[entity_id]["a"]
            area = entry.get("area")
            if not area or entry.get("hidden") or attributes.get("device_class") == "tv":
                continue
            if self.hub.states[entity_id].get("s") in UNREACHABLE:  # gone (2026-12: a HomePod taken away)
                continue
            if is_streamer(entry):  # an Apple TV speaks through the TV, which may well be off
                continue
            if entry.get("platform") in ALEXA:  # its play_media searches Alexa's music: it cannot play a file
                continue
            if not int(attributes.get("supported_features") or 0) & PLAY_MEDIA:
                continue
            found.setdefault(area, entity_id)
        return found

    def echos(self) -> dict[str, Echo]:
        """One Echo per area that has any and can speak: area id -> Echo."""
        entities = self.hub.entities
        found: dict[str, Echo] = {}
        for entity_id in sorted(self.hub.states):
            entry = entities.get(entity_id) or {}
            area, device = entry.get("area"), entry.get("device")
            if not entity_id.startswith("media_player.") or entry.get("platform") not in ALEXA:
                continue
            if not area or not device or entry.get("hidden") or area in found:
                continue
            voice = next(
                (
                    other
                    for other, its in sorted(entities.items())
                    if other.startswith("notify.")
                    and other.endswith("_speak")
                    and its.get("platform") in ALEXA
                    and its.get("device") == device
                    and other in self.hub.states
                ),
                None,
            )
            if voice:
                found[area] = Echo(entity_id, voice)
        return found

    def voice(self) -> str | None:
        """The text-to-speech engine: the first that is not a basic one, else a basic one."""
        engines = sorted(e for e in self.hub.states if e.startswith("tts."))
        better = [e for e in engines if (self.hub.entities.get(e) or {}).get("platform") not in BASIC_VOICES]
        return (better or engines or [None])[0]

    async def sounds(self, fresh: bool = False) -> dict[str, str]:
        """The sounds in the media folder: name -> media content id (cached for a few minutes)."""
        if fresh or time.monotonic() - self._sounds_at > SOUNDS_FRESH_SECONDS:
            try:
                children = await self.hub.browse_media(SOUNDS_FOLDER)
            except HubError:
                children = []
            sounds = {}
            for child in children:
                path = PurePosixPath(str(child.get("title") or ""))
                if not child.get("folder") and child.get("id") and path.suffix.lower() in SOUND_SUFFIXES:
                    sounds[path.stem] = str(child["id"])
            self._sounds, self._sounds_at = dict(sorted(sounds.items())), time.monotonic()
        return self._sounds

    def area_name(self, area_id: str) -> str:
        return next((area["name"] for area in self.hub.areas if area["id"] == area_id), area_id)

    def describe(self) -> dict[str, Any]:
        """For the page: where it can be heard, which sounds there are and whether it can speak."""
        speakers, echos = self.speakers(), self.echos()
        return {
            "rooms": [
                {
                    "area": area,
                    "name": self.area_name(area),
                    "speaker": speakers[area] if area in speakers else echos[area].player,  # what the intercom uses
                    "echo": area in echos,
                    "records": area in speakers,  # a recorded message plays there
                }
                for area in sorted({*speakers, *echos})
            ],
            "sounds": list(self._sounds),
            "speaks": self.voice() is not None or bool(echos),
        }

    # -- an announcement ------------------------------------------------------

    async def keep_recording(self, audio: bytes) -> dict[str, Any]:
        """Keep a recorded message (a WAV file) where the speakers can play it: its name and length."""
        seconds = wav_seconds(audio)
        if seconds > MAX_RECORDING_SECONDS:
            raise AnnounceError(f"the recording is longer than {MAX_RECORDING_SECONDS - 1} seconds")
        name = f"{RECORDING_PREFIX}{time.strftime('%Y%m%d-%H%M%S')}-{hashlib.sha256(audio).hexdigest()[:8]}.wav"
        try:
            media = await self.hub.save_audio(audio, SPEECH_FOLDER, name, "audio/wav")
        except HubError as error:
            raise AnnounceError(f"could not keep the recording in /media/avisos/voz: {error}") from None
        self._recordings[name] = media
        self._recorded[media] = audio
        for old in await self._forget(self._recordings, RECORDING_PREFIX, KEEP_RECORDINGS):
            self._recorded.pop(old, None)
        log.info("a recorded message of %.1f s kept as %s", seconds, name)
        return {"recording": name, "seconds": round(seconds, 1)}

    async def _forget(self, files: OrderedDict[str, str], prefix: str, keep: int) -> list[str]:
        """Delete the oldest of these files beyond `keep` (and, the first time, those an earlier run left)."""
        old = []
        while len(files) > keep:
            old.append(files.popitem(last=False)[1])
        if prefix not in self._swept:
            self._swept.add(prefix)
            kept = set(files.values())
            for child in await self.hub.browse_media(SPEECH_FOLDER):
                title = str(child.get("title") or "")
                if title.startswith(prefix) and child.get("id") and child["id"] not in kept:
                    old.append(str(child["id"]))
        for media in old:
            try:
                await self.hub.remove_media(media)
            except HubError as error:
                log.warning("could not delete the old file %s: %s", media, error)
        return old

    async def plan(
        self,
        rooms: Any,
        message: Any = None,
        sound: Any = None,
        volume: Any = None,
        recording: Any = None,
        *,
        echo_first: bool = False,
    ) -> Plan:
        """Check what was asked and turn it into what each speaker will do.

        A room's speaker plays it, its Echo when it has none; with `echo_first` (what the house
        itself says) its Echo, unless there is a recording."""
        speakers, echos = self.speakers(), self.echos()
        rooms_heard = sorted({*speakers, *echos})
        if not rooms_heard:
            raise AnnounceError("there is no speaker in any room (a media player with an area that can play media)")
        wanted = [rooms] if isinstance(rooms, str) else rooms
        if not isinstance(wanted, list) or not wanted or not all(isinstance(room, str) for room in wanted):
            raise AnnounceError("rooms is a list of area ids, or ['all']")
        by_name = {self.area_name(area).casefold(): area for area in rooms_heard}
        chosen: list[str] = []
        for room in wanted:
            key = room.strip()
            if key.casefold().replace(" ", "_") in WHOLE_HOUSE:
                chosen += rooms_heard
            elif key in rooms_heard or key.casefold() in by_name:
                chosen.append(key if key in rooms_heard else by_name[key.casefold()])
            elif (self.hub.entities.get(key) or {}).get("area") in rooms_heard and key.startswith("media_player."):
                chosen.append(self.hub.entities[key]["area"])  # a speaker by its entity id: its room's speaker
            else:
                known = ", ".join(f"{area} ({self.area_name(area)})" for area in rooms_heard)
                raise AnnounceError(f"no speaker in {room!r}; the rooms with one are: {known}, or 'all'")
        chosen = list(dict.fromkeys(chosen))

        recorded = None
        if recording not in (None, ""):
            if not isinstance(recording, str) or recording not in self._recordings:
                raise AnnounceError("that recording is no longer kept: record it again")
            recorded = self._recordings[recording]
        # A recording only on a speaker, so a room with only an Echo is left out of it.
        on_echos = {
            area: echos[area]
            for area in chosen
            if area in echos and not recorded and (echo_first or area not in speakers)
        }
        on_speakers = {area: speakers[area] for area in chosen if area in speakers and area not in on_echos}
        left_out = tuple(area for area in chosen if area not in on_speakers and area not in on_echos)
        if not on_speakers and not on_echos:
            names = ", ".join(self.area_name(area) for area in left_out)
            raise AnnounceError(f"a recorded message cannot play in {names}: an Echo only says written words")

        text = message.strip() if isinstance(message, str) else None
        if text and len(text) > MAX_MESSAGE:
            raise AnnounceError(f"the message is longer than {MAX_MESSAGE} characters")
        if text and on_speakers and self.voice() is None:
            raise AnnounceError("Home Assistant has no text-to-speech engine to say it")

        sound_id = None
        name = sound.strip() if isinstance(sound, str) and sound.strip() else None
        if name:
            sounds = await self.sounds()
            if name not in sounds:
                sounds = await self.sounds(fresh=True)
            if name not in sounds:
                known = ", ".join(sounds) or "none (put audio files in /media/avisos)"
                raise AnnounceError(f"no sound {name!r}; the sounds are: {known}")
            sound_id = sounds[name]
        if not text and not sound_id and not recorded:
            raise AnnounceError("say something or choose a sound")

        try:
            level = DEFAULT_VOLUME if volume is None else float(volume)
        except (TypeError, ValueError):
            raise AnnounceError("volume is a number from 0.1 to 1") from None
        level = round(min(MAX_VOLUME, max(MIN_VOLUME, level)), 2)
        return Plan(
            on_speakers, sound_id, name if sound_id else None, text or None, level, recorded, on_echos, left_out
        )

    def start(self, plan: Plan, actor: str) -> dict[str, Any]:
        """Play it in the background (after any announcement still playing) and say where it goes."""
        task = asyncio.create_task(self.play(plan))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        rooms = [self.area_name(area) for area in [*plan.speakers, *plan.echos]]
        spoken = len(plan.message or "")
        log.info(
            "%s announces in %s: sound=%s, %d characters, recording=%s%s",
            actor,
            ", ".join(rooms),
            plan.sound_name,
            spoken,
            plan.recording is not None,
            f" (not in {', '.join(plan.left_out)}: an Echo alone)" if plan.left_out else "",
        )
        told: dict[str, Any] = {
            "rooms": rooms,
            "speakers": [*plan.speakers.values(), *(echo.player for echo in plan.echos.values())],
            "sound": plan.sound_name,
            "spoken": plan.message is not None,
            "recorded": plan.recording is not None,
            "volume": plan.volume,
        }
        if plan.left_out:
            told["left_out"] = [self.area_name(area) for area in plan.left_out]
        return told

    def from_event(self, data: dict[str, Any]) -> None:
        """An `atalaya_announce` event fired by an automation or a script in Home Assistant."""

        async def announce() -> None:
            rooms = data.get("rooms") or data.get("speakers") or ["all"]
            try:
                plan = await self.plan(rooms, data.get("message"), data.get("sound"), data.get("volume"))
            except AnnounceError as error:
                log.warning("Home Assistant asked for an announcement that cannot be made: %s", error)
                return
            self.start(plan, "home assistant")

        task = asyncio.create_task(announce())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def play(self, plan: Plan) -> None:
        async with self._turn:
            contents: list[str] = []
            if plan.speakers:
                parts = [p for p in (plan.sound, plan.message and self._speech(plan.message), plan.recording) if p]
                clip = await self._clip(parts) if len(parts) > 1 else None
                if clip:
                    contents = [clip]
                else:
                    speech = await self._speech_file(plan.message) if plan.message else None
                    contents = [content for content in (plan.sound, speech, plan.recording) if content]
            await asyncio.gather(
                *(self._on(speaker, plan.volume, contents) for speaker in plan.speakers.values()),
                *(self._on_echo(echo, plan) for echo in plan.echos.values()),
            )

    async def _clip(self, parts: list[str]) -> str | None:
        """The parts joined into one file, made once per announcement; None when they cannot be joined."""
        key = hashlib.sha256("\n".join(parts).encode()).hexdigest()[:20]
        name = f"{CLIP_PREFIX}{key}.wav"
        if name in self._clips:
            self._clips.move_to_end(name)
            return self._clips[name]
        try:
            kept = {
                str(child.get("title")): str(child["id"])
                for child in await self.hub.browse_media(SPEECH_FOLDER)
                if not child.get("folder") and child.get("id")
            }
            media = kept.get(name)
            if media is None:
                started = time.monotonic()
                files = await asyncio.gather(*(self._audio(part) for part in parts))
                joined = await audio.join_audio(list(files))
                media = await self.hub.save_audio(joined, SPEECH_FOLDER, name, "audio/wav")
                log.info("announcement joined into %s in %.1f s", name, time.monotonic() - started)
        except (HubError, audio.AudioError, OSError) as error:
            log.warning("could not join the announcement into one file, playing its parts one by one: %s", error)
            return None
        self._clips[name] = media
        await self._forget(self._clips, CLIP_PREFIX, KEEP_CLIPS)
        return media

    async def _audio(self, content: str) -> bytes:
        """What a media id plays: a recording kept here, a sound from the media folder, else Home Assistant's."""
        if content in self._recorded:
            return self._recorded[content]
        if content in self._sounds_audio:
            return self._sounds_audio[content]
        if content.startswith(LOCAL_MEDIA):
            local = (self.media_dir / content.removeprefix(LOCAL_MEDIA)).resolve()
            if local.is_relative_to(self.media_dir.resolve()) and local.is_file():
                data = await asyncio.to_thread(local.read_bytes)
            else:
                data = await self.hub.fetch_media(content)
            if content.startswith(f"{SOUNDS_FOLDER}/") and not content.startswith(f"{SPEECH_FOLDER}/"):
                self._sounds_audio[content] = data
            return data
        return await self.hub.fetch_media(content)

    async def _speech_file(self, message: str) -> str:
        """The words as a file in the media folder, made once per voice and text; the live speech if that fails."""
        content = self._speech(message)
        stem = hashlib.sha256(content.encode()).hexdigest()[:20]
        if stem in self._said:
            return self._said[stem]
        try:
            kept = {
                PurePosixPath(str(child.get("title"))).stem: str(child["id"])
                for child in await self.hub.browse_media(SPEECH_FOLDER)
                if not child.get("folder") and child.get("id")
            }
            media = kept.get(stem) or await self.hub.save_speech(content, SPEECH_FOLDER, stem)
        except HubError as error:
            log.warning("could not keep the speech in a file, playing it live: %s", error)
            return content
        self._said[stem] = media
        return media

    def _speech(self, message: str) -> str:
        voice = self.voice()
        content = f"media-source://tts/{voice}?message={quote(message, safe='')}"
        language = self.hub.home.get("language")
        if language and (self.hub.entities.get(voice or "") or {}).get("platform") in BASIC_VOICES:
            content += f"&language={quote(str(language), safe='')}"  # it would read in English
        return content

    async def _on(self, speaker: str, volume: float, contents: list[str]) -> None:
        before = (self.hub.states.get(speaker) or {}).get("a", {}).get("volume_level")
        target = {"entity_id": [speaker]}
        try:
            await self.hub.call_service("media_player", "volume_set", target, {"volume_level": volume})
            # Each play_media returns when the speaker has played it, so the parts (when they
            # could not be joined) play in order.
            for content in contents:
                media = {"media_content_id": content, "media_content_type": "music"}
                await self.hub.call_service("media_player", "play_media", target, media)
        except HubError as error:
            log.warning("announcement on %s failed: %s", speaker, error)
        finally:
            if isinstance(before, (int, float)) and not isinstance(before, bool):
                try:
                    await self.hub.call_service("media_player", "volume_set", target, {"volume_level": before})
                except HubError as error:
                    log.warning("could not put the volume of %s back: %s", speaker, error)

    async def _on_echo(self, echo: Echo, plan: Plan) -> None:
        """Amazon's sound like the one chosen and the words in Alexa's voice, at the volume asked."""
        before = (self.hub.states.get(echo.player) or {}).get("a", {}).get("volume_level")
        target = {"entity_id": [echo.player]}
        try:
            await self.hub.call_service("media_player", "volume_set", target, {"volume_level": plan.volume})
            await self.hub.call_service(
                "notify", "send_message", {"entity_id": [echo.voice]}, {"message": plan.echo_says()}
            )
            seconds = ECHO_SPEECH_SECONDS + len(plan.message or "") / ECHO_CHARACTERS_PER_SECOND
            await self.pause(seconds + (ECHO_SOUND_SECONDS if plan.sound_name else 0))
        except HubError as error:
            log.warning("announcement on %s failed: %s", echo.player, error)
        finally:
            if isinstance(before, (int, float)) and not isinstance(before, bool):
                try:
                    await self.hub.call_service("media_player", "volume_set", target, {"volume_level": before})
                except HubError as error:
                    log.warning("could not put the volume of %s back: %s", echo.player, error)


def wav_seconds(audio: bytes) -> float:
    """How long a WAV file plays, after checking it is one (PCM or float, any rate)."""
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise AnnounceError("the recording is not a WAV file")
    offset, byte_rate, data = 12, 0, 0
    while offset + 8 <= len(audio):
        kind, size = audio[offset : offset + 4], struct.unpack_from("<I", audio, offset + 4)[0]
        if kind == b"fmt " and size >= 16:
            byte_rate = struct.unpack_from("<I", audio, offset + 16)[0]
        elif kind == b"data":
            data = min(size, len(audio) - offset - 8)
            break
        offset += 8 + size + (size & 1)
    if not byte_rate or not data:
        raise AnnounceError("the recording is not a WAV file")
    return data / byte_rate


# -- the page -------------------------------------------------------------------

ANNOUNCER = web.AppKey("announcer", Announcer)


def setup(app: web.Application, announcer: Announcer) -> None:
    app[ANNOUNCER] = announcer
    app.router.add_get("/api/announce", _options)
    app.router.add_post("/api/announce", _announce)
    app.router.add_post("/api/announce/recording", _recording)


async def _options(request: web.Request) -> web.Response:
    from .assistant_routes import _same_origin  # noqa: PLC0415 - avoids an import cycle

    _same_origin(request)
    announcer = request.app[ANNOUNCER]
    await announcer.sounds(fresh=True)
    return web.json_response(announcer.describe())


async def _announce(request: web.Request) -> web.Response:
    from .assistant_routes import _body  # noqa: PLC0415 - avoids an import cycle

    body = await _body(request)
    announcer = request.app[ANNOUNCER]
    try:
        plan = await announcer.plan(
            body.get("rooms"), body.get("message"), body.get("sound"), body.get("volume"), body.get("recording")
        )
    except AnnounceError as error:
        return web.json_response({"error": str(error)}, status=400)
    return web.json_response(announcer.start(plan, request.remote or "unknown"))


async def _recording(request: web.Request) -> web.Response:
    """A message recorded on the page, as a WAV file in the body."""
    from .assistant_routes import _same_origin  # noqa: PLC0415 - avoids an import cycle

    _same_origin(request)
    if request.content_type not in ("audio/wav", "audio/x-wav", "audio/wave"):
        return web.json_response({"error": "send the recording as audio/wav"}, status=415)
    if request.content_length is not None and request.content_length > MAX_RECORDING_BYTES:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_RECORDING_BYTES, actual_size=request.content_length)
    audio = bytearray()
    while chunk := await request.content.read(64 * 1024):
        audio += chunk
        if len(audio) > MAX_RECORDING_BYTES:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_RECORDING_BYTES, actual_size=len(audio))
    try:
        kept = await request.app[ANNOUNCER].keep_recording(bytes(audio))
    except AnnounceError as error:
        return web.json_response({"error": str(error)}, status=400)
    return web.json_response(kept)
