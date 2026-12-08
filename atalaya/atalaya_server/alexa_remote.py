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

«para», «para la reproducción», «para esto», «quita la música» are a pause like «pausa»: with the
Echo playing (or stopped a moment ago) it was Alexa's own sound and nothing is done or said.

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
from collections.abc import Callable
from datetime import datetime
from typing import Any

from aiohttp import web

from . import tv as tv_mod
from .appliances import Appliance, find_appliances
from .hub import HubError, log
from .viewer import Viewer

CHECK_SECONDS = 1.0
STARTUP_FRESH_SECONDS = 30.0  # said this recently when Atalaya starts (a restart under the words): done
FRESH_SECONDS = 90.0  # an older event (a reconnect, a restart) is not acted on
ECHO_BUSY_SECONDS = 20.0  # the Echo played, or stopped playing, this recently: the command was its own
ALEXA = frozenset({"alexa_devices", "alexa_media"})
PLAYING = frozenset({"playing", "buffering"})
SKIP_SECONDS = 30
VOLUME_STEPS = 3  # «sube el volumen» on a TV that takes steps of 1 %
ABOUT_TV = re.compile(
    r"\b(?:tele|television|tv|apple tv|serie|series|capitulo|capitulos|episodio|episodios|temporada|pelicula|peli|"
    r"crunchyroll|netflix|disney|prime video|hbo|max|youtube|twitch|movistar|modo cine|atalaya|subtitulos|"
    r"lo que (?:estoy|estamos) viendo)\b"
)
# Words for the house's own skill («Alexa, abre Atalaya», «dile a Atalaya que…»: alexa_skill.py), which answers
# them itself: with the skill set up they are never answered here too (2026-12-08: «Ya estoy aquí, Aitor»).
FOR_THE_SKILL = re.compile(
    r"(?:abre|abrir|inicia|lanza|pon|habla con|(?:dile|pide|pidele|pregunta|preguntale) a)"
    r"(?: la skill)?(?: de)? atalaya\b"
)
ASK_COOLDOWN_SECONDS = 5.0  # one question to the assistant at a time per Echo
# Amazon's history gives one record for a whole «conversation» with an Echo (2026-12-08: 53 minutes of talking
# under «Control de Reproducción · Para la reproducción.»): its first words, with a new time at each thing said
# after them, and those later words are not in it. So the same words and kind from the same Echo, again within
# this long of the last time, are the same record and never somebody saying them again: done once. Somebody
# who does say «pausa» twice in a row is not heard the second time; «pausa la tele» goes by Home Assistant.
CONVERSATION_SECONDS = 30 * 60.0
OTHER_KINDS = re.compile(r"hogar|smart ?home|escena|scene|rutina|routine|lista|list|temporizador|timer|alarm", re.I)

# What a playing command can name: the TV and what it plays, or only «the playing» («para la reproducción», «para
# esto»), which Alexa files as «Control de Reproducción» when the Echo itself plays (2026-12-07).
_TARGET = (
    r"(?: (?:la |el |lo |los |las )?(?:tele|television|apple tv|serie|pelicula|video|capitulo|episodio|reproduccion|"
    r"musica|cancion|audio|sonido|esto|eso|todo))?"
)
_STOP_WHAT = r"(?:la )?(?:musica|reproduccion|cancion|esto|eso)"
_AMOUNT = r"(?: (?P<n>\d+|un|una|medio) (?P<unit>segundos?|minutos?))?"
COMMANDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("next_episode", re.compile(r"(?:pon |reproduce |ve al? )?(?:el )?(?:siguiente|proximo) (?:capitulo|episodio)")),
    ("next_episode", re.compile(r"(?:pon |reproduce )?(?:el )?(?:capitulo|episodio) siguiente|next episode")),
    ("previous_episode", re.compile(r"(?:pon |reproduce |vuelve al? )?(?:el )?(?:capitulo|episodio) anterior")),
    ("previous_episode", re.compile(r"(?:el )?anterior (?:capitulo|episodio)|previous episode")),
    ("pause", re.compile(r"(?:pon (?:la )?)?pausa" + _TARGET + r"|pausa(?:r|lo|la)?" + _TARGET)),
    ("pause", re.compile(r"(?:para|parar|paralo|parala|detente|deten|detener|detenlo|detenla|stop|pause)" + _TARGET)),
    ("pause", re.compile(r"(?:quita|apaga|corta) " + _STOP_WHAT + r"|(?:para|deja) de (?:sonar|reproducir|tocar)")),
    ("play", re.compile(r"(?:continua|continuar|sigue|reanuda|reanudar|play|resume|dale|quita la pausa)" + _TARGET)),
    ("play", re.compile(r"(?:sigue|continua) (?:viendo|reproduciendo)")),
    ("next", re.compile(r"siguiente|salta|next|skip")),
    ("previous", re.compile(r"anterior|previous|atras")),
    ("forward", re.compile(r"(?:adelanta|avanza)" + _AMOUNT)),
    ("back", re.compile(r"(?:retrocede|atrasa|rebobina|vuelve atras)" + _AMOUNT)),
    ("volume_up", re.compile(r"sube(?: el)? volumen(?: de la tele)?(?: un poco)?|mas (?:alto|volumen)")),
    ("volume_down", re.compile(r"baja(?: el)? volumen(?: de la tele)?(?: un poco)?|mas bajo|menos volumen")),
)


def fold(text: Any) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", " ", plain.lower()).split()
    if words and words[0] in ("alexa", "echo", "amazon"):
        words = words[1:]
    return " ".join(words)


def command_of(said: Any) -> tuple[str, int | None] | None:
    """The playing command these words are and nothing more («pausa», «adelanta 30 segundos»), or None."""
    words = fold(said)
    for command, pattern in COMMANDS:
        if match := pattern.fullmatch(words):
            seconds = None
            if command in ("forward", "back"):
                amount = match.group("n")
                n = 0.5 if amount == "medio" else 1 if amount in ("un", "una") else int(amount) if amount else 0
                minutes = (match.group("unit") or "").startswith("minuto")
                seconds = int(n * 60) if minutes else int(n) or SKIP_SECONDS
            return command, seconds
    return None


def _when(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class AlexaRemote:
    """Watches the Echos' voice events and plays the commands on the room's player."""

    def __init__(self, hub: Any, appliances: Callable[[], list[Appliance]], *, clock: Callable[[], float] = time.time):
        self.hub = hub
        self.appliances = appliances
        self.clock = clock
        self._seen: dict[str, str] = {}  # voice event entity -> its state last looked at
        self.done: list[dict[str, Any]] = []  # the last few commands, for /api/alexa-remote
        self._asked: dict[str, float] = {}  # voice event -> when its Echo last asked the assistant
        self._heard: dict[str, tuple[str, str, float]] = {}  # voice event -> (words, kind, when) last heard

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

    def target(self, command: str, area: str | None) -> str | None:
        """The player the command is for: what plays (or, for «sigue», what is paused) in the room first."""
        wanted = {"paused"} if command == "play" else PLAYING
        states = self.hub.states
        found = [p for p in self.players() if (states.get(p) or {}).get("s") in wanted]
        # A TV that shows its Apple TV is the box's: the box is what plays.
        boxes = {tv.roles["media"]: tv.roles["streamer"] for tv in self.appliances() if tv.roles.get("streamer")}
        found = [p for p in found if not (p in boxes and boxes[p] in found)]
        if not found:
            return None

        def rank(entity_id: str) -> tuple[int, int, float]:
            entry = self.hub.entities.get(entity_id) or {}
            kind = 0 if self.tv_of_box(entity_id) else 1 if self.tv_of_media(entity_id) else 2
            changed = _when((states.get(entity_id) or {}).get("lc")) or 0.0
            return (0 if area and entry.get("area") == area else 1, kind, -changed)

        found.sort(key=rank)
        best = found[0]
        in_room = area and (self.hub.entities.get(best) or {}).get("area") == area
        return best if in_room or len(found) == 1 else None

    # -- the check ----------------------------------------------------------------------------------

    async def check(self) -> None:
        if not getattr(self.hub, "connected", True):
            return
        for event_id in self.voice_events():
            state = self.hub.states.get(event_id) or {}
            stamp = str(state.get("s") or "")
            first = event_id not in self._seen
            if self._seen.get(event_id) == stamp:
                continue
            self._seen[event_id] = stamp
            when = _when(stamp)
            if first and (when is None or self.clock() - when > STARTUP_FRESH_SECONDS):
                continue  # what was there when Atalaya started is old (said just before a restart: still done)
            await self.heard(event_id, state)

    async def heard(self, event_id: str, state: dict[str, Any]) -> dict[str, Any] | None:
        now = self.clock()
        attributes = state.get("a") or {}
        when = _when(state.get("s"))
        if when is None or now - when > FRESH_SECONDS:
            return None
        said = attributes.get("voice_reply")
        kind = str(attributes.get("voice_command") or "")
        if not kind.strip() or OTHER_KINDS.search(kind):
            return None  # the Echo saying something (no kind), or a scene, a list, a timer: not for here
        words = fold(said)
        heard_before = self._heard.get(event_id)
        self._heard[event_id] = (words, fold(kind), when)
        if heard_before and heard_before[:2] == (words, fold(kind)) and when - heard_before[2] < CONVERSATION_SECONDS:
            log.info("Alexa's %r again from the same Echo: the same record of its history, done once", said)
            return None
        skill_ready = getattr(self, "skill_ready", None)
        if FOR_THE_SKILL.match(words) and skill_ready is not None and skill_ready():
            return None
        found = command_of(said)
        if found is None:
            # Only free words about the TV may go to the assistant; a playing command it does not know stays Alexa's.
            if ABOUT_TV.search(words):
                return await self.ask(event_id, str(said or ""), attributes, now)
            return None
        command, seconds = found
        echo = self.echo_player(event_id)
        echo_state = self.hub.states.get(echo or "") or {}
        echo_changed = _when(echo_state.get("lc"))
        if echo_state.get("s") in PLAYING or (echo_changed and when - echo_changed < ECHO_BUSY_SECONDS):
            log.info("Alexa's %r was for the Echo's own music", said)
            return None
        area = (self.hub.entities.get(event_id) or {}).get("area")
        player = self.target(command, area)
        if player is None:
            log.info("Alexa's %r: nothing plays to do it on", said)
            return None
        try:
            how = await self.do(command, seconds, player)
        except (HubError, tv_mod.TvError) as error:
            log.warning("Alexa's %r on %s failed: %s", said, player, error)
            how = f"failed: {error}"
        record = {"at": now, "said": said, "command": command, "player": player, "how": how}
        self.done = [*self.done, record][-10:]
        log.info("Alexa's %r done on %s: %s %s", said, player, command, how or "")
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
        try:
            assistant.budget.take("chat", "alexa")
            async for event in assistant.chat(
                [{"role": "user", "content": question}],
                mode="chat",
                viewer=Viewer(address="alexa", person=person),
                actor="Alexa",
                lang="es",
            ):
                if event.get("type") == "reply":
                    reply = str(event.get("text") or "")
        except Exception as error:  # noqa: BLE001 - said, rather than left in silence
            log.warning("Alexa's %r: the assistant failed: %s", said, error)
            reply = "No he podido hacerlo: el asistente de Atalaya no responde."
        if reply and speaker:
            try:
                await self.hub.call_service("notify", "send_message", {"entity_id": [speaker]}, {"message": reply})
            except Exception as error:  # noqa: BLE001
                log.warning("could not say on %s: %s", speaker, error)
        record = {"at": now, "said": said, "command": "assistant", "player": speaker, "how": reply}
        self.done = [*self.done, record][-10:]
        log.info("Alexa's %r went to the assistant: %s", said, reply)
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
            for _ in range(VOLUME_STEPS if self.tv_of_media(speaker) else 1):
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
        return web.json_response({"enabled": True, **remote.describe()})

    async def start(_app: web.Application) -> None:
        if remote is not None:
            tasks.append(asyncio.create_task(remote.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/alexa-remote", describe)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
