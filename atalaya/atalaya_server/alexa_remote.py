"""«Alexa, pausa»: what is said to an Echo about playing, done on what plays in its room.

Alexa takes «pausa», «sigue», «siguiente» for the Echo's own music. With the Echo silent and the
Apple TV playing a series, nothing happens (2026-12-07: «Pausa.», and Crunchyroll went on). Home
Assistant's Alexa Devices integration reports each thing said to an Echo as its voice event
(`event.<echo>_voice_event`): `voice_command` is Alexa's kind of request («Control de
Reproducción») and `voice_reply` what was said («Pausa.»). Atalaya reads those, and when the
words are only a playing command and the Echo itself was not playing, does it on the player that
plays in the Echo's room: the Apple TV first, then the TV, then any other (a HomePod).

«siguiente capítulo» and «capítulo anterior» go to the episode (tv.change_episode); a bare
«siguiente» or «anterior» too when what plays is a series on the Apple TV. Volume goes to the TV
the box is on. «sigue» resumes what is paused. Nothing is said back: the TV shows it. An episode
Atalaya changed a moment ago (an Alexa scene with the same words) is not changed twice.

Orders naming music stay with the Echo. A recent video pause on the room's active HDMI input
owns a matching resume request. If that request also started music on that Echo, pause just
that new music once the video is playing. A repeated history item alone proves nothing.

What it does not understand goes to Atalaya's assistant (ai.py, the same as the page's chat, with
its tools) only when the words name the TV, a series, an episode, an app... («quita esto y pon el
capítulo que viene», «¿cuánto le queda al capítulo?»). A playing command it does not know stays
Alexa's, whatever kind Alexa filed it as: in doubt, silence (2026-12-07: «para la reproducción» went
to the assistant, which stopped the Echo and the TV). There, the Echos' own players are never
touched (tools.without_alexa_players). Its answer is said on that Echo. The same words from the same
Echo within CONVERSATION_SECONDS of the last time are one record of Amazon's history, which keeps a whole
conversation under its first words and reports them again at each later thing said: done once.
Everything else said to Alexa
(the weather, timers, music) stays Alexa's. What the Echo itself says (Atalaya's answers, the
notices) comes back as a voice event with no kind, and is never taken as somebody speaking.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from aiohttp import web

from . import tv as tv_mod
from .alexa_model import CHECK_SERIES, FREE, INTENTS, SERIES, SHORT
from .appliances import Appliance, find_appliances, is_streamer_input
from .hub import HubError, log
from .viewer import Viewer
from .volume import VOLUME_SET, percent

CHECK_SECONDS = 1.0
STARTUP_FRESH_SECONDS = 30.0  # said this recently when Atalaya starts (a restart under the words): done
FRESH_SECONDS = 90.0  # an older event (a reconnect, a restart) is not acted on
ECHO_BUSY_SECONDS = 20.0  # the Echo played, or stopped playing, this recently: the command was its own
PAUSE_SECONDS = 20 * 60  # a recent pause, including when the physical remote paused the video
ECHO_START_SECONDS = 3.0
ALEXA = frozenset({"alexa_devices", "alexa_media"})
PLAYING = frozenset({"playing", "buffering"})
SKIP_SECONDS = 30
VOLUME_STEPS = 3  # «sube el volumen» on a TV that takes steps of 1 %
ABOUT_TV = re.compile(
    r"\b(?:tele|television|tv|apple tv|serie|series|capitulo|capitulos|episodio|episodios|temporada|pelicula|peli|"
    r"crunchyroll|netflix|disney|prime video|hbo|max|youtube|twitch|movistar|modo cine|subtitulos|"
    r"lo que (?:estoy|estamos) viendo)\b"
)
# Both «di a» and «di le a» occur in the Spanish simulator. Match only at
# the start: a song, announcement or question mentioning Atalaya isn't a call.
_TELL = r"(?:di|pide)(?: ?le)? a"
_ASK = r"pregunta(?: ?le)? a"
_OPEN = r"(?:abre|abrir|inicia|lanza|empieza|comienza|usa|pon|habla con)"
_NAME = r"(?:(?:la )?skill (?:de )?)?atalaya\b"
FOR_THE_SKILL = re.compile(rf"(?:por favor )?(?:(?:{_OPEN}|{_TELL}|{_ASK}) )?{_NAME}")
# «Pregúntale a Atalaya qué …» keeps its question word after accent folding.
ORDER_PREFIX = re.compile(rf"^(?:{_TELL} {_NAME} (?:que )?|{_ASK} {_NAME} |{_OPEN} {_NAME} (?:para que|para|y) )")
SKILL_INTENTS = frozenset({*INTENTS, *SHORT, FREE, SERIES, CHECK_SERIES})
ASK_COOLDOWN_SECONDS = 5.0  # one question to the assistant at a time per Echo
_TELL_ORDER = rf"(?:por favor )?{_TELL} {_NAME} que (?:me |nos )?"
VIDEO_INVOCATION = re.compile(_TELL_ORDER + r"(?:pongas?|pon|reproduzcas?|reproduce|(?:siga|continue) con) (.+)")
RESUME_INVOCATION = re.compile(
    _TELL_ORDER + r"(?:continue|reanude|siga|retome)(?: la reproduccion| la serie| el video)?"
)
MISSING_TITLE = re.compile(r"(?:(?:la )?serie )?en (?:la (?:tele|television|tv)|el apple tv)")
ASK_SECONDS = 45.0
# Amazon's history gives one record for a whole «conversation» with an Echo (2026-12-08: 53 minutes of talking
# under «Control de Reproducción · Para la reproducción.»): its first words, with a new time at each thing said
# after them, and those later words are not in it. So the same words from the same Echo, again within
# this long of the last time, are the same record and never somebody saying them again: done once. Somebody
# who does say «pausa» twice in a row is not heard the second time; «pausa la tele» goes by Home Assistant.
CONVERSATION_SECONDS = 30 * 60.0
OTHER_KINDS = re.compile(
    r"\b(?:hogar|casa inteligente|smart ?home|escena|scene|rutina|routine|lista|list|temporizador|timer|"
    r"alarma?|musica y audio|music and audio|anuncio|announcement)\b"
)

# What a playing command can name: the TV and what it plays, or only «the playing» («para la reproducción», «para
# esto»), which Alexa files as «Control de Reproducción» when the Echo itself plays (2026-12-07).
_TARGET = (
    r"(?: (?:la |el |lo |los |las )?(?:tele|television|tv|apple tv|serie|pelicula|video|capitulo|episodio|reproduccion|"
    r"musica|cancion|audio|sonido|esto|eso|todo))?"
)
_STOP_WHAT = r"(?:la )?(?:musica|reproduccion|cancion|esto|eso)"
_SMALL = [
    "cero",
    "uno",
    "dos",
    "tres",
    "cuatro",
    "cinco",
    "seis",
    "siete",
    "ocho",
    "nueve",
    "diez",
    "once",
    "doce",
    "trece",
    "catorce",
    "quince",
    "dieciseis",
    "diecisiete",
    "dieciocho",
    "diecinueve",
    "veinte",
]
_TENS = ["treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
_NUMBERS = {name: n for n, name in enumerate(_SMALL)}
_NUMBERS.update(un=1, una=1, cien=100, veintiun=21)
_NUMBERS.update({"veinti" + _SMALL[i]: 20 + i for i in range(1, 10)})
for _i, _ten in enumerate(_TENS, start=3):
    _NUMBERS[_ten] = _i * 10
    _NUMBERS.update({f"{_ten} y {_SMALL[i]}": _i * 10 + i for i in range(1, 10)})
_AMOUNT = r"(?: (?P<n>\d{1,4}|[a-z]+(?: y [a-z]+)?) (?P<unit>segundos?|minutos?))?"
_EPISODE = r"(?:(?:pon|ponme|reproduce) |(?:ve|pasa|salta|vuelve) (?:a |al ))?(?:el )?"
COMMANDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "next_episode",
        re.compile(
            _EPISODE + r"(?:(?:siguiente|proximo) (?:capitulo|episodio)|"
            r"(?:capitulo|episodio) (?:siguiente|que viene))|next episode"
        ),
    ),
    (
        "previous_episode",
        re.compile(
            _EPISODE + r"(?:anterior (?:capitulo|episodio)|"
            r"(?:capitulo|episodio) anterior)|previous episode"
        ),
    ),
    ("pause", re.compile(r"pon(?:me)? en pausa" + _TARGET + r"|pon" + _TARGET + r" en pausa")),
    ("pause", re.compile(r"(?:pon (?:la )?)?pausa" + _TARGET + r"|pausa(?:r|lo|la)?" + _TARGET)),
    ("pause", re.compile(r"(?:para|parar|paralo|parala|detente|deten|detener|detenlo|detenla|stop|pause)" + _TARGET)),
    ("pause", re.compile(r"(?:quita|apaga|corta) " + _STOP_WHAT + r"|(?:para|deja) de (?:sonar|reproducir|tocar)")),
    (
        "play",
        re.compile(r"(?:continua|continuar|sigue|reanuda|reanudar|retoma|play|resume|dale|quita la pausa)" + _TARGET),
    ),
    ("play", re.compile(r"(?:sigue|continua) (?:viendo|reproduciendo)")),
    (
        "play",
        re.compile(
            r"(?:sigue|continua|retoma|reanuda) (?:con )?"
            r"(?:lo que (?:estaba|estabamos) viendo|la reproduccion|la serie|el video|lo de la tele)"
        ),
    ),
    ("next", re.compile(r"siguiente|salta|next|skip")),
    ("previous", re.compile(r"anterior|previous|atras")),
    ("forward", re.compile(r"(?:adelanta|avanza)" + _AMOUNT)),
    ("back", re.compile(r"(?:retrocede|atrasa|rebobina|vuelve atras)" + _AMOUNT)),
    (
        "volume_up",
        re.compile(r"sube(?: el)? volumen(?: de la (?:tele|television|tv))?(?: un poco)?|mas (?:alto|volumen)"),
    ),
    (
        "volume_down",
        re.compile(r"baja(?: el)? volumen(?: de la (?:tele|television|tv))?(?: un poco)?|mas bajo|menos volumen"),
    ),
)


def fold(text: Any) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", " ", plain.lower()).split()
    if words and words[0] in ("alexa", "echo", "amazon"):
        words = words[1:]
    return " ".join(words)


def number(words: str) -> int | None:
    return int(words) if re.fullmatch(r"\d{1,4}", words) else _NUMBERS.get(words)


def command_of(said: Any) -> tuple[str, int | None] | None:
    """The playing command these words are and nothing more («pausa», «adelanta 30 segundos»), or None."""
    words = fold(said).removeprefix("por favor ").removesuffix(" por favor")
    words = re.sub(r" en (?:atalaya|la tele|la television|la tv|el apple tv)$", "", words)
    for command, pattern in COMMANDS:
        if match := pattern.fullmatch(words):
            seconds = None
            if command in ("forward", "back"):
                amount = match.group("n")
                n = 0.5 if amount == "medio" else number(amount) if amount else SKIP_SECONDS
                if n is None:
                    return None
                minutes = (match.group("unit") or "").startswith("minuto")
                seconds = int(n * 60 if minutes else n)
                if not 0 < seconds <= 3600:
                    return None
            return command, seconds
    return None


async def tv_volume_step(hub: Any, media: str, step: str) -> None:
    """One absolute call where supported. Soundbars need ordered relative steps on the same output."""
    state = hub.states.get(media) or {}
    attrs = state.get("a") or {}
    target = {"entity_id": [media]}
    level = percent(state)
    if level is not None and (attrs.get("supported_features") or 0) & VOLUME_SET:
        wanted = max(0, min(100, level + (VOLUME_STEPS if step == "volume_up" else -VOLUME_STEPS)))
        if wanted != level:
            await hub.call_service("media_player", "volume_set", target, {"volume_level": wanted / 100})
        return
    output = attrs.get("sound_output")
    for _ in range(VOLUME_STEPS):
        current = hub.states.get(media) or {}
        if current.get("s") not in tv_mod.TV_ON_STATES or (current.get("a") or {}).get("sound_output") != output:
            raise tv_mod.TvError("the TV or its sound output changed")
        await hub.call_service("media_player", step, target, {})


def _when(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def visible_box(hub: Any, tv: Appliance) -> bool:
    """Only a live screen on the player's HDMI input can own an implicit playback order."""
    screen = hub.states.get(tv.roles.get("media")) or {}
    source = (screen.get("a") or {}).get("source")
    return screen.get("s") in tv_mod.TV_ON_STATES and is_streamer_input(source)


def paused_video(hub: Any, appliances: list[Appliance], now: float, area: str | None = None) -> Appliance | None:
    """Reconstruct focus from HA's actual pause time, even after restarting Atalaya.

    The last show watched is not necessarily on the screen. Require a unique
    active screen, a recent pause and a video, never a paused music queue.
    """
    candidates = []
    for tv in appliances:
        if tv.kind != "tv" or not (box := tv.roles.get("streamer")) or not visible_box(hub, tv):
            continue
        screen = tv.roles["media"]
        room = (hub.entities.get(screen) or {}).get("area") or (hub.entities.get(box) or {}).get("area")
        if area and room != area:
            continue
        state = hub.states.get(box) or {}
        since = _when(state.get("lc"))
        if state.get("s") != "paused" or since is None or not 0 <= now - since <= PAUSE_SECONDS:
            continue
        display = hub.states[screen]
        if display.get("s") == "on" and (_when(display.get("lc")) or 0) > since:
            continue  # the screen was switched on after this pause
        attrs = state.get("a") or {}
        content = attrs.get("media_content_type")
        if content in {"music", "podcast", "audiobook", "audio"}:
            continue
        if (
            content in {"video", "movie", "tvshow", "episode"}
            or attrs.get("media_series_title")
            or (attrs.get("media_title") and attrs.get("media_duration") and not attrs.get("media_artist"))
        ):
            candidates.append(tv)
    return candidates[0] if len(candidates) == 1 else None


class AlexaRemote:
    """Watches the Echos' voice events and plays the commands on the room's player."""

    def __init__(self, hub: Any, appliances: Callable[[], list[Appliance]], *, clock: Callable[[], float] = time.time):
        self.hub = hub
        self.appliances = appliances
        self.clock = clock
        self._seen: dict[str, tuple[str, bool, bool, bool]] = {}
        self.done: list[dict[str, Any]] = []  # the last few commands, for /api/alexa-remote
        self._asked: dict[str, float] = {}  # voice event -> when its Echo last asked the assistant
        self._heard: dict[str, tuple[str, float]] = {}  # Amazon can change the category on repeated records
        self.recent: deque[dict[str, Any]] = deque(maxlen=20)
        self._pending: dict[str, deque[dict[str, Any]]] = {}
        self._workers: dict[str, asyncio.Task[None]] = {}
        self.skill_ready: Callable[[], bool] | None = None
        self.skill_handled: Callable[[str, float, str], bool] | None = None
        self.series_request: Callable[[str, str | None], Awaitable[str | None]] | None = None
        self.missing_title: Callable[[str, float], None] | None = None
        self._echo_starts: dict[str, tuple[float, str, str]] = {}

    # -- the house ---------------------------------------------------------------------------------

    def voice_events(self) -> list[str]:
        return sorted(
            entity_id
            for entity_id, entry in self.hub.entities.items()
            if entity_id.startswith("event.") and entity_id.endswith("_voice_event") and entry.get("platform") in ALEXA
        )

    def echo_player(self, event_id: str) -> str | None:
        """The media player of the Echo that has this voice event."""
        device = (self.hub.entities.get(event_id) or {}).get("device")
        return next(
            (
                entity_id
                for entity_id, entry in sorted(self.hub.entities.items())
                if entity_id.startswith("media_player.")
                and entry.get("platform") in ALEXA
                and device
                and entry.get("device") == device
            ),
            None,
        )

    def players(self) -> list[str]:
        return sorted(
            entity_id
            for entity_id, entry in self.hub.entities.items()
            if entity_id.startswith("media_player.")
            and entry.get("platform") not in ALEXA
            and entity_id in self.hub.states
        )

    def tv_of_box(self, entity_id: str) -> Appliance | None:
        return next((tv for tv in self.appliances() if tv.kind == "tv" and tv.roles.get("streamer") == entity_id), None)

    def tv_of_media(self, entity_id: str) -> Appliance | None:
        return next((tv for tv in self.appliances() if tv.kind == "tv" and tv.roles.get("media") == entity_id), None)

    def target(self, command: str, area: str | None, *, tv_only: bool = False) -> str | None:
        """The player the command is for: what plays (or, for «sigue», what is paused) in the room first."""
        wanted = {"paused"} if command == "play" else PLAYING
        states = self.hub.states
        # One snapshot of the house for both filtering and ranking, even with many players.
        appliances = self.appliances()
        screens = {
            tv.roles["media"]: tv.roles.get("streamer")
            for tv in appliances
            if tv.kind == "tv" and tv.roles.get("media")
        }
        boxes = set(screens.values()) - {None}
        if tv_only and command in {"volume_up", "volume_down"}:
            # Explicit TV volume also works on the PC input or with a paused episode.
            found = [p for p in screens if (states.get(p) or {}).get("s") in tv_mod.TV_ON_STATES]
        else:
            found = [p for p in self.players() if (states.get(p) or {}).get("s") in wanted]
            if command == "play":
                # The caller already checked recent video focus. Never fall back
                # to a stale box or its mirrored AirPlay queue on a bare «sigue».
                active = {
                    tv.roles.get("streamer") for tv in appliances if tv.kind == "tv" and visible_box(self.hub, tv)
                }
                found = [p for p in found if p not in boxes or p in active]
                if not tv_only:
                    found = [
                        p
                        for p in found
                        if area
                        and (self.hub.entities.get(p) or {}).get("area") == area
                        and 0 <= self.clock() - (_when(states[p].get("lc")) or 0) <= PAUSE_SECONDS
                        and (p not in boxes and (states[p].get("a") or {}).get("media_content_type") != "music")
                    ]
                    if len(found) != 1:
                        return None
            if tv_only or command.endswith("_episode"):
                found = [p for p in found if p in boxes or p in screens]
            found = [p for p in found if screens.get(p) not in found]
        if not found:
            return None

        def rank(entity_id: str) -> tuple[int, int, float]:
            entry = self.hub.entities.get(entity_id) or {}
            kind = 0 if entity_id in boxes else 1 if entity_id in screens else 2
            changed = _when((states.get(entity_id) or {}).get("lc")) or 0.0
            return (0 if area and entry.get("area") == area else 1, kind, -changed)

        found.sort(key=rank)
        best = found[0]
        in_room = area and (self.hub.entities.get(best) or {}).get("area") == area
        return best if in_room or len(found) == 1 else None

    # -- the check ----------------------------------------------------------------------------------

    def _new(self, event_id: str, state: dict[str, Any]) -> bool:
        # Alexa Devices can fill in the category or subtitle without changing the event time.
        attrs = state.get("a") or {}
        marker = (
            str(state.get("s") or ""),
            bool(attrs.get("voice_command")),
            bool(attrs.get("voice_reply")),
            attrs.get("intent") in {"ResumeIntent", "AMAZON.ResumeIntent"},
        )
        if self._seen.get(event_id) == marker:
            return False
        self._seen[event_id] = marker
        return True

    def changed(self, event_id: str, state: dict[str, Any]) -> None:
        """Capture the event before the next state overwrites it, even while the assistant is busy."""
        if (self.hub.entities.get(event_id) or {}).get("platform") not in ALEXA or not self.hub.connected:
            return
        if not self._new(event_id, state):
            return
        self._pending.setdefault(event_id, deque(maxlen=12)).append(state)
        if event_id not in self._workers:
            self._workers[event_id] = asyncio.create_task(self._drain(event_id))

    async def _drain(self, event_id: str) -> None:
        try:
            while self._pending[event_id]:
                state = self._pending[event_id].popleft()
                try:
                    await self.heard(event_id, state)
                except Exception:  # noqa: BLE001 - keep draining after a bad event
                    log.exception("Alexa voice event failed")
        finally:
            self._workers.pop(event_id, None)

    async def check(self) -> None:
        if not getattr(self.hub, "connected", True):
            self._echo_starts.clear()
            return
        for event_id in self.voice_events():
            state = self.hub.states.get(event_id) or {}
            first = event_id not in self._seen
            if not self._new(event_id, state):
                continue
            when = _when(state.get("s"))
            if first and (when is None or self.clock() - when > STARTUP_FRESH_SECONDS):
                continue  # what was there when Atalaya started is old (said just before a restart: still done)
            await self.heard(event_id, state)
        for event_id in list(self._echo_starts):
            await self._check_echo_start(event_id)

    async def _check_echo_start(self, event_id: str) -> None:
        """Amazon can start music just before or just after the playback event reaches HA."""
        pending = self._echo_starts.get(event_id)
        if pending is None:
            return
        when, echo, player = pending
        state = self.hub.states.get(echo) or {}
        if self.clock() - when > ECHO_START_SECONDS + CHECK_SECONDS or self.echo_player(event_id) != echo:
            self._echo_starts.pop(event_id, None)
            return
        if state.get("s") not in PLAYING:
            return
        changed = _when(state.get("lc"))
        tv = self.tv_of_box(player)
        if (
            not changed
            or not -1 <= changed - when <= ECHO_START_SECONDS
            or (state.get("a") or {}).get("media_content_type") != "music"
            or not tv
            or not visible_box(self.hub, tv)
            or (self.hub.states.get(player) or {}).get("s") != "playing"
        ):
            return
        self._echo_starts.pop(event_id, None)
        try:
            await self.hub.call_service("media_player", "media_pause", {"entity_id": [echo]}, {})
        except HubError:
            log.warning("Could not pause music started alongside the video")
            return
        self.recent.append({"at": self.clock(), "status": "echo_corrected"})

    async def heard(self, event_id: str, state: dict[str, Any]) -> dict[str, Any] | None:
        now = self.clock()
        attributes = state.get("a") or {}
        when = _when(state.get("s"))
        if when is None or not -5 <= now - when <= FRESH_SECONDS:
            return None
        kind = str(attributes.get("voice_command") or "").strip()
        if not kind:
            return None  # the Echo speaking
        self._echo_starts.pop(event_id, None)
        # A skill intent in Alexa Devices is an echo of the authenticated
        # request. Its subtitle may even be a command from a previous turn.
        if str(attributes.get("intent") or "") in SKILL_INTENTS and self.skill_ready and self.skill_ready():
            return None
        # Alexa Devices exposes title and subtitle. Some intents put the *order* in the title,
        # others put a category in it. Never take the Echo's answer for a new order.
        title = fold(kind)
        said = attributes.get("voice_reply")
        playback = command_of(said)
        music_resume = title in {"musica y audio", "music and audio"} and bool(
            re.fullmatch(r"(?:continua|sigue|reanuda|retoma) la reproduccion", fold(said))
        )
        if OTHER_KINDS.search(title) and not music_resume:
            if re.search(r"\batalaya\b", fold(said)):
                self.recent.append({"at": now, "status": "other_service"})
            return None  # announcements, Alexa music, smart home and routines belong to Amazon
        if re.match(r"(?:no|nunca|ni|tampoco|cancelar|cancela)\b", title):
            return None  # a reply such as «Pausa» must not override a negative user command
        if FOR_THE_SKILL.match(title) or command_of(kind) or (ABOUT_TV.search(title) and not playback):
            said = kind
        words = fold(said)
        # A new explicit resume intent can arrive with the previous video
        # caption. Never infer it from the Echo starting music by itself.
        if (
            attributes.get("intent") in {"ResumeIntent", "AMAZON.ResumeIntent"}
            and title in {"video", "control de reproduccion", "playback control"}
            and not FOR_THE_SKILL.match(words)
            and not re.search(r"\b(?:no|musica|cancion|audio|sonido)\b", words)
            and (not words or words == self._heard.get(event_id, ("", 0))[0])
        ):
            words = said = "continua la reproduccion"
        if not words:
            return None
        # "para" as a StopIntent with no playback context may just stop a timer.
        if title == "para" and attributes.get("intent") in {"StopIntent", "AMAZON.StopIntent"}:
            return None
        heard_before = self._heard.get(event_id)
        self._heard[event_id] = (words, when)
        if heard_before and heard_before[0] == words and when - heard_before[1] < CONVERSATION_SECONDS:
            if command_of(words) or ABOUT_TV.search(words) or FOR_THE_SKILL.match(words):
                self.recent.append({"at": now, "status": "repeat"})
            return None
        # Amazon sometimes routes «Di le a Atalaya que ponga …» to Video instead
        # of invoking the skill. Only recover explicit playback, never run chat.
        request = words.removesuffix(" por favor")
        video = VIDEO_INVOCATION.fullmatch(request) if title == "video" else None
        resume = title in {"video", "control de reproduccion", "playback control"} and bool(
            RESUME_INVOCATION.fullmatch(request)
        )
        for_skill = FOR_THE_SKILL.match(words)
        if (video or resume) and self.skill_ready and self.skill_ready():
            order = "pon " + video[1] if video else "continua la reproduccion"
            if self.skill_handled and self.skill_handled(order, when, event_id):
                return None
            if video and (video[1] in {"la serie", "serie"} or MISSING_TITLE.fullmatch(video[1])):
                if self.missing_title:
                    self.missing_title(event_id, when)
                self.recent.append({"at": now, "status": "missing_title"})
                return None
            # Give a concurrent authenticated skill request precedence.
            await asyncio.sleep(1)
            if self._pending.get(event_id) or not self.hub.connected or self._heard.get(event_id) != (words, when):
                return None
            if self.skill_handled and self.skill_handled(order, when, event_id):
                return None
            if video:
                if not self.series_request:
                    return None
                area = (self.hub.entities.get(event_id) or {}).get("area")
                result = await self.series_request(order, area)
                self.recent.append({"at": now, "status": result or "title_unclear"})
                return None
            said = order
        elif for_skill and self.skill_ready and self.skill_ready():
            self.recent.append({"at": now, "status": "invocation"})
            return None
        elif self.skill_handled and self.skill_handled(words, when, event_id):
            return None
        found = command_of(said)
        area = (self.hub.entities.get(event_id) or {}).get("area")
        if found is None:
            if not for_skill and re.search(r"\batalaya\b", words):
                self.recent.append({"at": now, "status": "other_service"})
                return None
            if not for_skill and self.series_request and ABOUT_TV.search(words):
                result = await self.series_request(words, area)
                if result:
                    self.recent.append({"at": now, "status": result})
                    return None
            if for_skill or ABOUT_TV.search(words):
                return await self.ask(event_id, str(said or ""), attributes, now)
            return None
        command, seconds = found
        if re.search(r"\b(?:musica|cancion|audio|sonido)\b", words):
            return None
        echo = self.echo_player(event_id)
        echo_state = self.hub.states.get(echo or "") or {}
        echo_changed = _when(echo_state.get("lc"))
        tv_only = bool(re.search(r"\b(?:tele|television|tv|capitulo|episodio|serie|pelicula|video)\b", words))
        focus = paused_video(self.hub, self.appliances(), when, area) if command == "play" and area else None
        if (music_resume or resume) and not focus:
            return None
        collision = bool(
            focus
            and echo_changed
            and -1 <= echo_changed - when <= ECHO_START_SECONDS
            and echo_state.get("s") in PLAYING
            and (echo_state.get("a") or {}).get("media_content_type") == "music"
        )
        busy = echo_state.get("s") in PLAYING or (echo_changed and when - echo_changed < ECHO_BUSY_SECONDS)
        if busy and not (collision or tv_only):
            self.recent.append({"at": now, "status": "echo_busy"})
            return None
        player = focus.roles["streamer"] if focus else self.target(command, area, tv_only=tv_only)
        if player is None:
            self.recent.append({"at": now, "status": "no_player"})
            return None
        try:
            how = await self.do(command, seconds, player)
        except (HubError, tv_mod.TvError) as error:
            log.warning("Alexa playback failed (%s)", type(error).__name__)
            how = f"failed: {error}"
        record = {"at": now, "said": said, "command": command, "player": player, "how": how}
        self.done = [*self.done, record][-10:]
        failed = (how or "").startswith("failed:") or how in ("no position", "did not change")
        self.recent.append({"at": now, "status": "error" if failed else "video_resume" if focus else "player"})
        if not failed and focus and echo and (not busy or collision) and self._heard.get(event_id) == (words, when):
            self._echo_starts[event_id] = (when, echo, player)
            await self._check_echo_start(event_id)
        return record

    async def ask(self, event_id: str, said: str, attributes: dict[str, Any], now: float) -> dict[str, Any] | None:
        """Words about the TV that are not a plain command: to the assistant, its answer said on the Echo."""
        assistant = getattr(self, "assistant", None)
        if assistant is None or not getattr(assistant, "enabled", False) or not fold(said):
            return None
        if now - self._asked.get(event_id, 0.0) < ASK_COOLDOWN_SECONDS:
            return None
        self._asked[event_id] = now
        speaker = self.echo_voice(event_id)
        area = (self.hub.entities.get(event_id) or {}).get("area")
        room = next((a.get("name") for a in getattr(self.hub, "areas", []) if a.get("id") == area), area)
        person = self.person_named(attributes.get("person_first_name"))
        question = (
            f"[Dicho a Alexa en el Echo de {room or 'casa'}; Alexa no lo ha hecho. Hazlo con tus herramientas si "
            "es una orden, y contesta en una o dos frases cortas para decir en voz alta, sin listas ni enlaces.] "
            f"{said}"
        )
        reply = ""
        trace: dict[str, Any] = {"at": now, "status": "working", "route": "assistant"}
        self.recent.append(trace)
        try:
            assistant.budget.take("chat", "alexa")
            async with asyncio.timeout(ASK_SECONDS):
                async for event in assistant.chat(
                    [{"role": "user", "content": question}],
                    mode="chat",
                    viewer=Viewer(address="alexa", person=person),
                    actor="Alexa",
                    lang="es",
                    hurry=True,
                ):
                    if event.get("type") == "reply":
                        reply = str(event.get("text") or "")
            trace["status"] = "answered" if reply else "uncertain"
        except Exception as error:  # noqa: BLE001 - said, rather than left in silence
            trace["status"] = "error"
            log.warning("Alexa assistant failed (%s)", type(error).__name__)
            reply = "No he podido hacerlo: el asistente de Atalaya no responde."
        trace["ms"] = round((self.clock() - now) * 1000)
        if reply and speaker:
            try:
                await self.hub.call_service("notify", "send_message", {"entity_id": [speaker]}, {"message": reply})
                trace["delivery"] = "notify"
            except Exception as error:  # noqa: BLE001
                trace["delivery"] = "failed"
                log.warning("could not answer on an Echo (%s)", type(error).__name__)
        elif reply:
            trace["delivery"] = "failed"
        record = {"at": now, "said": said, "command": "assistant", "player": speaker, "how": reply}
        self.done = [*self.done, record][-10:]
        return record

    def echo_voice(self, event_id: str) -> str | None:
        """The notify entity that speaks on the Echo that has this voice event."""
        device = (self.hub.entities.get(event_id) or {}).get("device")
        return next(
            (
                entity_id
                for entity_id, entry in sorted(self.hub.entities.items())
                if entity_id.startswith("notify.")
                and entity_id.endswith("_speak")
                and entry.get("platform") in ALEXA
                and device
                and entry.get("device") == device
            ),
            None,
        )

    def person_named(self, first_name: Any) -> str | None:
        """The person entity of whom Alexa recognised by voice (its first name), when there is one."""
        wanted = fold(first_name)
        if not wanted:
            return None
        return next(
            (
                entity_id
                for entity_id, state in sorted(self.hub.states.items())
                if entity_id.startswith("person.")
                and fold((state.get("a") or {}).get("friendly_name")).split(" ")[:1] == [wanted]
            ),
            None,
        )

    async def do(self, command: str, seconds: int | None, player: str) -> str | None:
        hub, target = self.hub, {"entity_id": [player]}
        tv = self.tv_of_box(player)
        if command in ("next", "previous") and tv and self._series(player):
            command = f"{command}_episode"
        if command in ("next_episode", "previous_episode"):
            if tv is None:
                command = command.removesuffix("_episode")
            elif tv_mod.episode_changed_recently(tv):
                return "already changed"
            else:
                watching = getattr(self, "watching", None)
                direction = command.removesuffix("_episode")
                if watching is not None:
                    result = await watching.change_episode(tv, direction, "Alexa")
                else:
                    result = await tv_mod.change_episode(hub, tv, direction, "Alexa")
                return result.get("how") or "did not change"
        if command in ("pause", "play"):
            await hub.call_service("media_player", f"media_{command}", target, {})
        elif command in ("next", "previous"):
            await hub.call_service("media_player", f"media_{command}_track", target, {})
        elif command in ("forward", "back"):
            attributes = (hub.states.get(player) or {}).get("a") or {}
            at = tv_mod._position_now(hub.states.get(player))  # noqa: SLF001 - the same reading as the episode's
            if at is None:
                return "no position"
            duration = float(attributes.get("media_duration") or at + (seconds or 0) + 1)
            to = max(0.0, min(duration - 2, at + (seconds or 0) * (1 if command == "forward" else -1)))
            await hub.call_service("media_player", "media_seek", target, {"seek_position": round(to, 1)})
            return f"to {round(to)} s"
        elif command in ("volume_up", "volume_down"):
            speaker = tv.roles["media"] if tv else player
            if tv or self.tv_of_media(speaker):
                await tv_volume_step(hub, speaker, command)
            else:
                await hub.call_service("media_player", command, {"entity_id": [speaker]}, {})
            return speaker
        return None

    def _series(self, player: str) -> bool:
        attributes = (self.hub.states.get(player) or {}).get("a") or {}
        if attributes.get("media_series_title") or attributes.get("media_episode") is not None:
            return True
        watching = getattr(self, "watching", None)
        show = watching.playing_on(player) if watching is not None else None
        return bool(show and show.series)

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - the next look tries again
                log.exception("Alexa remote check failed")
            await asyncio.sleep(CHECK_SECONDS)

    def describe(self) -> dict[str, Any]:
        return {
            "echos": {event: self.echo_player(event) for event in self.voice_events()},
            "playing": [p for p in self.players() if (self.hub.states.get(p) or {}).get("s") in PLAYING],
            "done": self.done,
        }


# -- wiring --------------------------------------------------------------------------------------

REMOTE: web.AppKey[AlexaRemote | None] = web.AppKey("alexa_remote")


def create(hub: Any, watching: Any = None, assistant: Any = None) -> AlexaRemote:
    remote = AlexaRemote(hub, lambda: find_appliances(hub.entities, hub.states))
    remote.watching = watching  # type: ignore[attr-defined]
    remote.assistant = assistant  # type: ignore[attr-defined]
    return remote


def setup(app: web.Application, remote: AlexaRemote | None) -> None:
    """Run it while the app runs, and let GET /api/alexa-remote say what it did."""
    app[REMOTE] = remote
    tasks: list[asyncio.Task[None]] = []

    async def describe(_request: web.Request) -> web.Response:
        if remote is None:
            return web.json_response({"enabled": False})
        return web.json_response({"enabled": True, **remote.describe()}, headers={"Cache-Control": "no-store"})

    async def start(_app: web.Application) -> None:
        if remote is not None:
            remote.hub.on_voice_event = remote.changed
            tasks.append(asyncio.create_task(remote.run()))

    async def stop(_app: web.Application) -> None:
        if remote is not None:
            remote.hub.on_voice_event = None
            tasks.extend(remote._workers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app.router.add_get("/api/alexa-remote", describe)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
