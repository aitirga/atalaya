"""Announcements on the house's speakers: a sound, a few spoken words, or both, in the rooms chosen.

A speaker is a media player that sits in an area, can play media and is not a
television (HomePods, Sonos, Google speakers...). Each room uses one of them, the
first by entity id, so the second half of a stereo pair is not sent the same sound.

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

The page posts to /api/announce (same origin, like the shopping list); the chat,
the voice assistant and MCP clients use the `announce` tool; Home Assistant's
automations and scripts fire the event `atalaya_announce` with the same fields
(rooms, or speakers by entity id; message; sound; volume).
"""

from __future__ import annotations

import asyncio
import hashlib
import struct
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

from aiohttp import web

from .hub import Hub, HubError, log

SOUNDS_FOLDER = "media-source://media_source/local/avisos"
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
WHOLE_HOUSE = frozenset({"all", "todas", "todo", "toda_la_casa", "casa", "home", "house", "everywhere"})


class AnnounceError(ValueError):
    """The announcement cannot be made as asked; the message says why."""


@dataclass(frozen=True)
class Plan:
    speakers: dict[str, str]  # area id -> media player
    sound: str | None  # media content id
    sound_name: str | None
    message: str | None
    volume: float
    recording: str | None = None  # media content id of a recorded message


class Announcer:
    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self._turn = asyncio.Lock()
        self._running: set[asyncio.Task[None]] = set()
        self._sounds: dict[str, str] = {}
        self._sounds_at = 0.0
        self._said: dict[str, str] = {}  # speech already kept in a file: its name -> media id
        self._recordings: OrderedDict[str, str] = OrderedDict()  # recorded messages, oldest first: name -> media id
        self._swept = False  # recordings left by an earlier run are deleted with the first new one
        hub.on_announce = self.from_event

    # -- what there is --------------------------------------------------------

    def speakers(self) -> dict[str, str]:
        """One speaker per area that has any: area id -> media player."""
        found: dict[str, str] = {}
        for entity_id in sorted(self.hub.states):
            if not entity_id.startswith("media_player."):
                continue
            entry = self.hub.entities.get(entity_id) or {}
            attributes = self.hub.states[entity_id]["a"]
            area = entry.get("area")
            if not area or entry.get("hidden") or attributes.get("device_class") == "tv":
                continue
            if not int(attributes.get("supported_features") or 0) & PLAY_MEDIA:
                continue
            found.setdefault(area, entity_id)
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
        return {
            "rooms": [
                {"area": area, "name": self.area_name(area), "speaker": entity_id}
                for area, entity_id in self.speakers().items()
            ],
            "sounds": list(self._sounds),
            "speaks": self.voice() is not None,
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
        await self._forget_old_recordings()
        log.info("a recorded message of %.1f s kept as %s", seconds, name)
        return {"recording": name, "seconds": round(seconds, 1)}

    async def _forget_old_recordings(self) -> None:
        old = []
        while len(self._recordings) > KEEP_RECORDINGS:
            old.append(self._recordings.popitem(last=False)[1])
        if not self._swept:
            self._swept = True
            kept = set(self._recordings.values())
            for child in await self.hub.browse_media(SPEECH_FOLDER):
                title = str(child.get("title") or "")
                if title.startswith(RECORDING_PREFIX) and child.get("id") and child["id"] not in kept:
                    old.append(str(child["id"]))
        for media in old:
            try:
                await self.hub.remove_media(media)
            except HubError as error:
                log.warning("could not delete the old recording %s: %s", media, error)

    async def plan(
        self, rooms: Any, message: Any = None, sound: Any = None, volume: Any = None, recording: Any = None
    ) -> Plan:
        """Check what was asked and turn it into what each speaker will do."""
        speakers = self.speakers()
        if not speakers:
            raise AnnounceError("there is no speaker in any room (a media player with an area that can play media)")
        wanted = [rooms] if isinstance(rooms, str) else rooms
        if not isinstance(wanted, list) or not wanted or not all(isinstance(room, str) for room in wanted):
            raise AnnounceError("rooms is a list of area ids, or ['all']")
        by_name = {self.area_name(area).casefold(): area for area in speakers}
        chosen: dict[str, str] = {}
        for room in wanted:
            key = room.strip()
            if key.casefold().replace(" ", "_") in WHOLE_HOUSE:
                chosen.update(speakers)
            elif key in speakers or key.casefold() in by_name:
                area = key if key in speakers else by_name[key.casefold()]
                chosen[area] = speakers[area]
            elif (self.hub.entities.get(key) or {}).get("area") in speakers and key.startswith("media_player."):
                area = self.hub.entities[key]["area"]  # a speaker by its entity id: its room's speaker
                chosen[area] = speakers[area]
            else:
                known = ", ".join(f"{area} ({self.area_name(area)})" for area in speakers)
                raise AnnounceError(f"no speaker in {room!r}; the rooms with one are: {known}, or 'all'")

        text = message.strip() if isinstance(message, str) else None
        if text and len(text) > MAX_MESSAGE:
            raise AnnounceError(f"the message is longer than {MAX_MESSAGE} characters")
        if text and self.voice() is None:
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
        recorded = None
        if recording not in (None, ""):
            if not isinstance(recording, str) or recording not in self._recordings:
                raise AnnounceError("that recording is no longer kept: record it again")
            recorded = self._recordings[recording]
        if not text and not sound_id and not recorded:
            raise AnnounceError("say something or choose a sound")

        try:
            level = DEFAULT_VOLUME if volume is None else float(volume)
        except (TypeError, ValueError):
            raise AnnounceError("volume is a number from 0.1 to 1") from None
        level = round(min(MAX_VOLUME, max(MIN_VOLUME, level)), 2)
        return Plan(chosen, sound_id, name if sound_id else None, text or None, level, recorded)

    def start(self, plan: Plan, actor: str) -> dict[str, Any]:
        """Play it in the background (after any announcement still playing) and say where it goes."""
        task = asyncio.create_task(self.play(plan))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        rooms = [self.area_name(area) for area in plan.speakers]
        spoken = len(plan.message or "")
        log.info(
            "%s announces in %s: sound=%s, %d characters, recording=%s",
            actor,
            ", ".join(rooms),
            plan.sound_name,
            spoken,
            plan.recording is not None,
        )
        return {
            "rooms": rooms,
            "speakers": list(plan.speakers.values()),
            "sound": plan.sound_name,
            "spoken": plan.message is not None,
            "recorded": plan.recording is not None,
            "volume": plan.volume,
        }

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
            speech = await self._speech_file(plan.message) if plan.message else None
            await asyncio.gather(*(self._on(speaker, plan, speech) for speaker in plan.speakers.values()))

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

    async def _on(self, speaker: str, plan: Plan, speech: str | None) -> None:
        before = (self.hub.states.get(speaker) or {}).get("a", {}).get("volume_level")
        target = {"entity_id": [speaker]}
        try:
            await self.hub.call_service("media_player", "volume_set", target, {"volume_level": plan.volume})
            # Each play_media returns when the speaker has played it, so the words follow the sound.
            for content in (plan.sound, speech, plan.recording):
                if content:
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
