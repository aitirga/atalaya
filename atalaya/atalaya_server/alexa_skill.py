"""«Alexa, dile a Atalaya que…»: a skill of the house's own, whose words go to Atalaya's assistant.

Through Home Assistant Alexa can only turn things on and off and run scenes: it never hands over what
was said. And what was said cannot be read back from Amazon's history either: it keeps a whole
conversation under its first words (alexa_remote.py). A custom skill is the one way Alexa gives the
words themselves, as they are said: «Alexa, dile a Atalaya que ponga Frieren por donde íbamos»,
«Alexa, pregunta a Atalaya cuánto llevamos gastado este mes», or «Alexa, abre Atalaya» and then the
order.

The skill lives in the household's Amazon developer account, unpublished (it answers only on that
account's Echos), hosted by Alexa: its code (`lambda_code`) only passes each request on to

    POST https://<public_host>/api/alexa-skill      X-Atalaya-Skill: <secret>

and says what comes back. That call arrives from the internet, where Atalaya otherwise answers only
to devices let in (access.py): this one path is let through to be judged here, by its secret (kept
in data/access/alexa_skill.json, made on the first start) and then by the skill's id, which is the
first one seen with the secret and the only one taken after that. Without the secret nothing is
read or done. Wrong keys are throttled without blocking the real skill.

alexa_model.py decodes the words. An exact match runs through the house's own tools or the
same actions as its Alexa scenes. Other words go to the page's assistant.

Alexa waits 8 seconds for an answer. What the assistant has by ANSWER_SECONDS is the skill's own
answer; when it takes longer the skill says «Voy» and the answer is said on that Echo when it
comes (Home Assistant's notify). The Echo is the one whose voice event moved at the request (learnt
and kept per Alexa device id), else the living room's.

GET /api/alexa-skill (from home only) gives what the console needs: the address, the code with the
secret in it and the model.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
import tempfile
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from aiohttp import web

from .ai import BudgetError
from .alexa_bridge import DEFAULT_ECHO, Bridge
from .alexa_model import (
    CHECK_SERIES,
    FREE,
    HELLO,
    HELP,
    NOT_UNDERSTOOD,
    SERIES,
    SHORT,
    elicit_order,
    interaction_model,
    series_directive,
    words_of,
)
from .alexa_model import INTENTS as INTENTS
from .alexa_orders import action_for, direct, normalized, series_order
from .alexa_remote import ALEXA, MISSING_TITLE, REMOTE, command_of, fold, paused_video
from .alexa_titles import TITLES
from .alexa_vocabulary import Entry, Vocabulary
from .hub import log
from .viewer import Viewer
from .watching import MAX_SHOWS

PATH = "/api/alexa-skill"
HEADER = "X-Atalaya-Skill"
ANSWER_SECONDS = 5.5  # Alexa gives a skill 8 s: what the assistant has by then is said by the skill itself
TV_ANSWER_SECONDS = 1.5  # a cold start or a slow HDMI change: acknowledge, keep working and report the result
MAX_SPOKEN = 700  # characters said back
WRONG = (20, 600.0)
RETRY_SECONDS = 150
MAX_REQUESTS = 256
WORK_SECONDS = 60.0
CONFIRM_SECONDS = 45.0
VOCABULARY_SECONDS = 25 * 60  # Alexa keeps dynamic entities for 30 minutes per customer
MOVED_SECONDS = 20.0  # a voice event this close to the request is the Echo that was spoken to
NEW_MODEL = frozenset({FREE, SERIES, CHECK_SERIES, *SHORT})
DIAGNOSTIC_INTENTS = NEW_MODEL.union(INTENTS, {"AMAZON.YesIntent", "AMAZON.FallbackIntent"})

WORKING = "Voy."
NO_ASSISTANT = "El asistente de Atalaya no está encendido."
FAILED = "No he podido hacerlo: el asistente de Atalaya no responde."
LIMIT = "El asistente ha llegado al límite de consultas. Prueba más tarde."
UNCERTAIN = "No he podido confirmar el resultado. Compruébalo en Atalaya."


def lambda_code(url: str, secret: str) -> str:
    """The skill's whole code (lambda_function.py of an Alexa-hosted Python skill): pass on, say back."""
    return f'''"""Atalaya: passes what Alexa heard on to the house and says what comes back. Made by Atalaya."""

import json
import urllib.request

URL = {url!r}
SECRET = {secret!r}
SORRY = "No llego a Atalaya ahora mismo."


def lambda_handler(event, context):
    request = urllib.request.Request(
        URL,
        data=json.dumps(event).encode(),
        headers={{"Content-Type": "application/json", "{HEADER}": SECRET}},
    )
    try:
        with urllib.request.urlopen(request, timeout=7) as response:
            return json.loads(response.read())
    except Exception as error:  # the house does not answer: said, not left in silence
        print("Atalaya did not answer:", error)
        speech = {{"type": "PlainText", "text": SORRY}}
        return {{"version": "1.0", "response": {{"outputSpeech": speech, "shouldEndSession": True}}}}
'''


def say(text: str, *, end: bool = True) -> dict[str, Any]:
    response: dict[str, Any] = {"outputSpeech": {"type": "PlainText", "text": text}, "shouldEndSession": end}
    if not end:
        response["reprompt"] = {"outputSpeech": {"type": "PlainText", "text": text}}
    return {"version": "1.0", "response": response}


def spoken(text: str) -> str:
    """An answer as it is said: no marks of writing, not too long."""
    plain = re.sub(r"[*_`#>]+|\[([^\]]*)\]\([^)]*\)", r"\1", text or "")
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) > MAX_SPOKEN:
        plain = plain[:MAX_SPOKEN].rsplit(" ", 1)[0] + "…"
    return plain


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _when(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class Skill:
    """The skill's side in the house: who may call, what they said, what is answered and where."""

    def __init__(
        self,
        hub: Any,
        assistant: Any,
        path: Path | None = None,
        *,
        bridge: Bridge | None = None,
        series: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.hub = hub
        self.assistant = assistant
        self.bridge = bridge
        self.series = series
        self.dialog = series  # opt-in assumes the corresponding es-ES interaction model was built
        self._vocabulary: dict[str, tuple[float, dict[str, Any]]] = {}
        self.path = path
        self.clock = clock
        self.secret = secrets.token_urlsafe(32)
        self.skill_id: str | None = None
        self.devices: dict[str, str] = {}  # Alexa's device id -> the voice event of that Echo
        self.done: list[dict[str, Any]] = []
        self._wrong: deque[float] = deque(maxlen=WRONG[0])
        self._requests: dict[str, tuple[float, asyncio.Task[dict[str, Any]]]] = {}
        self._confirmations: dict[tuple[str, str], tuple[float, str | Entry]] = {}
        self.daily: Vocabulary | None = None
        self._missing: dict[str, float] = {}
        self._history: dict[tuple[str, str], tuple[float, list[dict[str, str]]]] = {}
        self.recent: deque[dict[str, Any]] = deque(maxlen=20)
        self._tasks: set[asyncio.Task[Any]] = set()
        self._load()

    # -- kept ---------------------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            kept = json.loads(self.path.read_text())
            if not isinstance(kept, dict) or not isinstance(kept.get("secret"), str) or not kept["secret"]:
                raise ValueError
            self.secret = kept["secret"]
            if isinstance(kept.get("skill_id"), str):
                self.skill_id = kept["skill_id"] or None
            self.dialog = self.dialog or kept.get("dialog") is True
            self.devices = {str(k): str(v) for k, v in _object(kept.get("devices")).items()}
        except (OSError, ValueError, KeyError, TypeError):
            self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            # Keep the working credential until the entire new pairing is safely written, mode 0600.
            with tempfile.TemporaryDirectory(dir=self.path.parent) as folder:
                temporary = Path(folder) / self.path.name
                temporary.write_text(
                    json.dumps(
                        {
                            "secret": self.secret,
                            "skill_id": self.skill_id,
                            "devices": self.devices,
                            "dialog": self.dialog,
                        }
                    )
                )
                temporary.chmod(0o600)
                temporary.replace(self.path)
        except OSError as error:
            log.warning("could not keep the Alexa skill's secret: %s", error)

    # -- who calls ----------------------------------------------------------------------------------

    def closed(self) -> bool:
        now = self.clock()
        while self._wrong and now - self._wrong[0] > WRONG[1]:
            self._wrong.popleft()
        return len(self._wrong) >= WRONG[0]

    def knows(self, given: str | None) -> bool:
        if given and hmac.compare_digest(given.encode(), self.secret.encode()):
            return True
        if not self.closed():
            self._wrong.append(self.clock())
        return False

    def is_ours(self, body: dict[str, Any]) -> bool:
        """The skill that calls is the one first seen with the secret."""
        system = _object(_object(body.get("context")).get("System"))
        app_id = _object(system.get("application")).get("applicationId")
        session_id = _object(_object(body.get("session")).get("application")).get("applicationId")
        skill_id = app_id or session_id
        if not isinstance(skill_id, str) or not re.fullmatch(r"amzn1\.ask\.skill\.[A-Za-z0-9-]{1,128}", skill_id):
            return False
        if app_id and session_id and app_id != session_id:
            return False
        if self.skill_id is None:
            self.skill_id = skill_id
            self._save()
            log.info("Paired the Alexa skill")
        return hmac.compare_digest(skill_id.encode(), self.skill_id.encode())

    # -- the Echo -----------------------------------------------------------------------------------

    def voice_events(self) -> list[str]:
        return sorted(
            entity_id
            for entity_id, entry in self.hub.entities.items()
            if entity_id.startswith("event.") and entity_id.endswith("_voice_event") and entry.get("platform") in ALEXA
        )

    def echo_event(self, device_id: str, asked_at: float) -> str | None:
        """Prefer a known Echo. An unrelated recent conversation must not redirect a delayed answer."""
        known = self.devices.get(device_id)
        if known and known in self.voice_events():
            return known
        moved = [
            (when, event_id)
            for event_id in self.voice_events()
            if (when := _when((self.hub.states.get(event_id) or {}).get("s")))
            and abs(when - asked_at) < MOVED_SECONDS
            and ((self.hub.states[event_id].get("a") or {}).get("voice_command") != "")
        ]
        if len(moved) == 1 and device_id and self.devices.get(device_id) != moved[0][1]:
            self.devices[device_id] = moved[0][1]
            self._save()
        if len(moved) == 1:
            return moved[0][1]
        return None

    def speaker(self, event_id: str | None) -> str:
        device = (self.hub.entities.get(event_id or "") or {}).get("device")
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
            DEFAULT_ECHO,
        )

    def room(self, event_id: str | None) -> str | None:
        area = (self.hub.entities.get(event_id or "") or {}).get("area")
        return next((a.get("name") for a in getattr(self.hub, "areas", []) if a.get("id") == area), area)

    # -- the answer ---------------------------------------------------------------------------------

    def handled(self, words: str, when: float, event_id: str | None = None) -> bool:
        """A skill order can also arrive a few seconds later in the Echo's passive history."""
        phrase = normalized(words)
        command = command_of(phrase)
        for record in reversed(self.done):
            if event_id and record.get("event") and record["event"] != event_id:
                continue
            if record.get("said") and -2 <= when - record["at"] <= MOVED_SECONDS:
                other = normalized(record["said"])
                if phrase == other or (command and command == command_of(other)):
                    return True
                if self.bridge and not command and (order := series_order(self.bridge, phrase, suggestions=False)):
                    sent = series_order(self.bridge, other, suggestions=False)
                    if sent and order.play and order.play == sent.play:
                        return True
        return False

    async def ask(self, said: str, room: str | None, history: list[dict[str, str]] | None = None) -> str:
        assistant = self.assistant
        if assistant is None or not getattr(assistant, "enabled", False):
            return NO_ASSISTANT
        question = (
            f"[Dicho a la skill de Atalaya en Alexa, en el Echo de {room or 'casa'}. Hazlo con tus herramientas si "
            "es una orden, y contesta en una o dos frases cortas para decir en voz alta, sin listas ni enlaces.] "
            f"{said}"
        )
        reply = ""
        try:
            assistant.budget.take("chat", "alexa")
            async for event in assistant.chat(
                [*(history or []), {"role": "user", "content": question}],
                mode="chat",
                viewer=Viewer(address="alexa"),
                actor="Alexa",
                lang="es",
                hurry=True,
            ):
                if event.get("type") == "reply":
                    reply = str(event.get("text") or "")
        except BudgetError:
            return LIMIT
        except Exception as error:  # noqa: BLE001 - said, rather than left in silence
            log.warning("Alexa assistant failed (%s)", type(error).__name__)
            return FAILED
        text = spoken(reply)
        return text if text and text not in {"…", "..."} else UNCERTAIN

    def _track(self, task: asyncio.Task[Any]) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self, _app: web.Application) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def handle(self, body: dict[str, Any]) -> dict[str, Any]:
        """Coalesce concurrent deliveries including the wait and any follow-up speech."""
        request = _object(body.get("request"))
        key = request.get("requestId")
        if not isinstance(key, str) or not key:
            return await self._handle(body, request)
        now = self.clock()
        self._requests = {k: v for k, v in self._requests.items() if now - v[0] < RETRY_SECONDS}
        if key in self._requests:
            return await asyncio.shield(self._requests[key][1])
        if len(self._requests) >= MAX_REQUESTS:
            return say(LIMIT)
        task = asyncio.create_task(self._handle(body, request))
        self._requests[key] = (now, task)
        self._track(task)
        return await asyncio.shield(task)

    def _continue(self, key: tuple[str, str], said: str, reply: str) -> dict[str, Any]:
        if not all(key):
            return say(reply)
        history = self._history.pop(key, (0, []))[1]
        history = [*history[-4:], {"role": "user", "content": said}, {"role": "assistant", "content": reply}]
        if len(self._history) >= MAX_REQUESTS:
            self._history.pop(next(iter(self._history)))
        self._history[key] = (self.clock(), history)
        answer = say(reply, end=False)
        response = answer["response"]
        response["reprompt"]["outputSpeech"]["text"] = "¿Algo más?"
        if self.dialog:
            response["directives"] = [elicit_order()]
        return answer

    def missing_title(self, event_id: str, when: float) -> None:
        """Only remember the Echo and time. A passive transcript cannot start a guessed show."""
        if self.series and event_id in self.devices.values():
            self._missing[event_id] = when

    def _suggest_recent(self, key: tuple[str, str], now: float) -> dict[str, Any] | None:
        if not (self.series and self.bridge and all(key) and len(self._confirmations) < MAX_REQUESTS):
            return None
        shows = self.daily.active_shows() if self.daily else self.bridge.toolbox.watching.recent(MAX_SHOWS)
        show = next((s for s in shows if s.series), None)
        if not show:
            return None
        self._confirmations[key] = (now, show.id)
        self.recent.append({"at": now, "status": "confirm", "route": "direct"})
        return say(spoken(f"No me llegó el título. ¿Quieres ver {show.name}?"), end=False)

    def _launch(self, system: dict[str, Any], session: dict[str, Any], now: float) -> dict[str, Any]:
        """Amazon rejects an ElicitSlot and UpdateDynamicEntities in the same response."""
        self.recent.append({"at": now, "status": "launch"})
        answer = say(HELLO, end=False)
        response = answer["response"]
        response["reprompt"]["outputSpeech"]["text"] = HELP
        if self.series and self.bridge:
            shows = self.daily.active_shows() if self.daily else self.bridge.toolbox.watching.recent(MAX_SHOWS)
            titles = [s.name for s in shows if s.series]
            update = series_directive(titles)
            # Reuse an unchanged vocabulary across sessions for this Amazon customer only. The
            # clock starts when we send the titles. Merely opening again never extends it.
            user = _object(system.get("user")).get("userId") or _object(session.get("user")).get("userId")
            self._vocabulary = {k: v for k, v in self._vocabulary.items() if 0 <= now - v[0] < VOCABULARY_SECONDS}
            customer = user if isinstance(user, str) else ""
            previous = self._vocabulary.get(customer)
            if not previous or previous[1] != update:
                if customer and (previous or len(self._vocabulary) < MAX_REQUESTS):
                    self._vocabulary[customer] = (now, update)
                response["directives"] = [update]
                response["reprompt"]["outputSpeech"]["text"] = "Prueba a decir por favor y la frase completa."
                return answer
        if self.dialog:
            response["directives"] = [elicit_order()]
        return answer

    async def _handle(self, body: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        kind = request.get("type")
        intent = _object(request.get("intent"))
        name = str(intent.get("name") or "")
        session = _object(body.get("session"))
        system = _object(_object(body.get("context")).get("System"))
        device_id = str(_object(system.get("device")).get("deviceId") or "")
        session_id = str(session.get("sessionId") or "")
        key = (session_id, device_id)
        self._history = {k: v for k, v in self._history.items() if 0 <= now - v[0] < 90}
        if session.get("new") or kind in {"LaunchRequest", "SessionEndedRequest"}:
            self._history.pop(key, None)
        # A suggestion is valid for one reply from the same Echo and session. No IDs go to Amazon.
        self._confirmations = {k: v for k, v in self._confirmations.items() if 0 <= now - v[0] < CONFIRM_SECONDS}
        pending = self._confirmations.pop(key, None)
        if kind in {"LaunchRequest", "IntentRequest"}:
            missed = self._missing.pop(self.devices.get(device_id, ""), None)
            if (
                kind == "LaunchRequest"
                and missed is not None
                and 0 <= now - missed <= 90
                and (suggestion := self._suggest_recent(key, now))
            ):
                return suggestion
        if kind == "LaunchRequest":
            return self._launch(system, session, now)
        if kind != "IntentRequest":
            if kind == "SessionEndedRequest" and request.get("reason") in ("ERROR", "EXCEEDED_MAX_REPROMPTS"):
                self.recent.append({"at": now, "status": "session_error"})
            return {"version": "1.0", "response": {}}
        if name in ("AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.NavigateHomeIntent", "AMAZON.NoIntent") or (
            intent.get("confirmationStatus") == "DENIED"
        ):
            self._history.pop(key, None)
            return say("Vale.")
        if name == "AMAZON.HelpIntent":
            return say(HELP, end=False)
        said = words_of(request) if intent else None
        if said and fold(said).removesuffix(" por favor") in {
            "atras",
            "salir",
            "sal",
            "volver atras",
            "terminar",
            "fin",
            "hasta luego",
            "ya esta",
            "eso es todo",
        }:
            self._history.pop(key, None)
            return say("Vale.")
        if name in NEW_MODEL and not self.dialog:
            self.dialog = True  # known new model, including households with title sharing turned off
            self._save()
        if name == FREE and said:
            words = fold(said).removesuffix(" por favor")
            if words in {
                "adios",
                "nada",
                "salir",
                "sal",
                "para",
                "pausa la skill",
                "cancela",
                "cancelar",
                "olvidalo",
                "no",
                "gracias",
            }:
                self._history.pop(key, None)
                return say("Vale.")
            if words in {"escucha", "una orden", "tengo una pregunta"}:
                said = None
        series_id = None
        action = None
        if name == "AMAZON.YesIntent":
            if not pending or session.get("new") is not False:
                return say("No hay ninguna serie pendiente de confirmar.")
            said = "sí"
            target = pending[1]
            if isinstance(target, Entry):
                if not self.daily or target not in self.daily.entries():
                    return say("Ya no está en la lista.")
                if target.kind == "juego":
                    action = {"accion": "tele_juego", "entry": target}
                else:
                    series_id = target.target
            else:
                series_id = target
        if said is None and (name == FREE or (name == "AMAZON.FallbackIntent" and self.dialog)):
            answer = say(HELLO if name == FREE else "No te he entendido. Repite la frase completa.", end=False)
            answer["response"]["directives"] = [elicit_order()]
            self.recent.append({"at": now, "status": "listening" if name == FREE else "fallback", "intent": name})
            return answer
        if said is None:
            self.done = [*self.done, {"at": now, "said": None, "intent": name, "reply": NOT_UNDERSTOOD}][-10:]
            self.recent.append({"at": now, "status": "fallback"})
            return say(NOT_UNDERSTOOD, end=False)
        event_id = self.echo_event(device_id, now)
        record: dict[str, Any] = {
            "at": now,
            "intent": name,
            "said": said,
            "reply": None,
            "late": False,
            "event": event_id,
        }
        self.done = [*self.done, record][-10:]
        trace: dict[str, Any] = {"at": now, "status": "working"}
        if name in DIAGNOSTIC_INTENTS:
            trace["intent"] = name
        self.recent.append(trace)
        # Record even a clarification before returning, so a delayed voice event cannot play it.
        if self.bridge and not series_id and not action:
            phrase = normalized(said)
            if phrase.startswith("pon ") and MISSING_TITLE.fullmatch(phrase[4:]):
                record["reply"] = "Falta el título."
                trace["status"] = "missing_title"
                return self._suggest_recent(key, now) or say("Dime el nombre de la serie.", end=False)
            suggest = bool(self.series and session_id and device_id and len(self._confirmations) < MAX_REQUESTS)
            order = series_order(self.bridge, said, suggestions=suggest)
            # Give exact library matches priority. Learned names always need confirmation to play.
            resolved = self.daily.resolve(phrase) if self.daily and not (order and order.play) else None
            if resolved:
                purpose, entry = resolved
                trace.update(status="answered", route="direct")
                if entry is None:
                    record["reply"] = "Hay varias coincidencias. Dime el nombre completo."
                    return self._continue(key, said, record["reply"])
                if purpose == "hint" and self.daily:
                    record["reply"] = self.daily.hint(entry, phrase)
                    return self._continue(key, said, record["reply"])
                if purpose == "check":
                    record["reply"] = f"Sí, reconozco {entry.title}."
                    return self._continue(key, said, record["reply"])
                if purpose in {"watch", "game"}:
                    if not entry.target:
                        record["reply"] = f"Sigues {entry.title}, pero aún no está en Seguir viendo."
                        return self._continue(key, said, record["reply"])
                    if suggest:
                        self._confirmations[key] = (now, entry)
                        verb = "jugar a" if purpose == "game" else "ver"
                        record["reply"] = f"¿Quieres {verb} {entry.title}?"
                        trace["status"] = "confirm"
                        return say(record["reply"], end=False)
                    return say("Dime el nombre completo.", end=False)
                if purpose == "channel":
                    record["said"] = f"¿Qué hay de nuevo en el canal {entry.title}?"
                else:
                    action = {"accion": purpose, "juego": entry.target}
            elif order and order.reply:
                if order.confirm:
                    self._confirmations[key] = (now, order.confirm)
                record["reply"] = spoken(order.reply)
                trace.update(
                    status="confirm" if order.confirm else "listening" if order.listen else "answered", route="direct"
                )
                if order.listen:
                    return say(record["reply"], end=False)
                return self._continue(key, said, record["reply"])
            if order:
                series_id = order.play
        if self.bridge and not action:
            action = action_for(self.bridge, normalized(said), series_id)
        area = (self.hub.entities.get(event_id or "") or {}).get("area")
        if area and action and action["accion"] in {"reanudar", "seguir_viendo"}:
            action["area"] = area
        is_tv = action and (
            action["accion"].startswith("tele_")
            or action["accion"] in {"seguir_viendo", "siguiente_capitulo", "capitulo_anterior", "pausa", "reanudar"}
        )
        history = self._history.get(key, (0, []))[1]
        task = asyncio.create_task(self._answer(record, self.room(event_id), trace, action, history))
        self._track(task)
        finished, _ = await asyncio.wait(
            {task}, timeout=min(ANSWER_SECONDS, TV_ANSWER_SECONDS) if is_tv else ANSWER_SECONDS
        )
        if finished:
            return self._continue(key, said, task.result())
        record["late"] = True
        trace["ack_ms"] = round((self.clock() - now) * 1000)
        self._track(asyncio.create_task(self._say_later(task, trace, device_id, now)))
        return self._continue(key, said, WORKING)

    async def _answer(
        self,
        record: dict[str, Any],
        room: str | None,
        trace: dict[str, Any],
        action: dict[str, Any] | None,
        history: list[dict[str, str]],
    ) -> str:
        try:
            async with asyncio.timeout(WORK_SECONDS):
                if action and action["accion"] == "tele_juego" and self.daily:
                    entry = action["entry"]
                    if entry not in self.daily.entries():
                        reply = "El juego ya no está en la biblioteca de la tele."
                    else:
                        result = await self.daily.box.pcs.play(entry.pc, int(entry.target), "Alexa")
                        reply = "Has cambiado de fuente." if result.get("superseded") else f"Abro {entry.title}."
                else:
                    reply = await direct(self.bridge, record["said"], action=action)
                trace["route"] = "direct" if reply is not None else "assistant"
                if reply is None:
                    reply = await self.ask(record["said"], room, history)
        except Exception as error:  # noqa: BLE001 - a command might already have run
            log.warning("Alexa order failed (%s)", type(error).__name__)
            reply = UNCERTAIN
        text = spoken(reply) or UNCERTAIN
        record["reply"] = text
        trace["status"] = {FAILED: "error", UNCERTAIN: "uncertain", LIMIT: "limit", NO_ASSISTANT: "disabled"}.get(
            text, "answered"
        )
        trace["ms"] = round((self.clock() - record["at"]) * 1000)
        return text

    async def _say_later(self, task: asyncio.Task[str], trace: dict[str, Any], device_id: str, asked: float) -> None:
        reply = await task
        speaker = self.speaker(self.echo_event(device_id, asked))
        try:
            await self.hub.call_service("notify", "send_message", {"entity_id": [speaker]}, {"message": reply})
            trace["delivery"] = "notify"
        except Exception as error:  # noqa: BLE001
            trace["delivery"] = "failed"
            log.warning("could not say on %s: %s", speaker, type(error).__name__)

    def describe(self, host: str | None) -> dict[str, Any]:
        url = f"https://{host}{PATH}" if host else None
        return {
            "enabled": True,
            "url": url,
            "skill_id": self.skill_id,
            "devices": self.devices,
            "done": self.done,
            "model": interaction_model(),
            "code": lambda_code(url, self.secret) if url else None,
        }


# -- wiring --------------------------------------------------------------------------------------

SKILL: web.AppKey[Skill | None] = web.AppKey("alexa_skill")


def setup(app: web.Application, skill: Skill | None, access: Any = None, *, bridge: Bridge | None = None) -> None:
    """POST /api/alexa-skill for the skill, GET for the household at home."""
    app[SKILL] = skill

    async def call(request: web.Request) -> web.Response:
        if skill is None:
            raise web.HTTPNotFound
        if not skill.knows(request.headers.get(HEADER)):
            if skill.closed():
                raise web.HTTPTooManyRequests(text="too many wrong keys")
            raise web.HTTPForbidden(text="not the skill")
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="not JSON") from None
        envelope = _object(_object(body).get("request"))
        if not envelope.get("type"):
            raise web.HTTPBadRequest(text="missing request")
        if "timestamp" in envelope:
            sent = _when(envelope["timestamp"])
            if sent is None or abs(skill.clock() - sent) > RETRY_SECONDS:
                raise web.HTTPForbidden(text="expired request")
        if not skill.is_ours(body):
            raise web.HTTPForbidden(text="not the skill")
        return web.json_response(await skill.handle(body))

    async def describe(request: web.Request) -> web.Response:
        if skill is None:
            return web.json_response({"enabled": False})
        if access is not None and access.outside(request):
            raise web.HTTPForbidden(text="only from home")  # it carries the secret
        return web.json_response(skill.describe(getattr(access, "host", None)), headers={"Cache-Control": "no-store"})

    async def status(request: web.Request) -> web.Response:
        # Deliberately separate from the setup endpoint. No keys, Amazon IDs or conversation text.
        remote = request.app.get(REMOTE)
        events = []
        if skill is not None:
            events.extend({"source": "skill", **entry} for entry in skill.recent)
        if remote is not None:
            events.extend({"source": "remote", **entry} for entry in remote.recent)
        if bridge is not None:
            events.extend({"source": "scene", **entry} for entry in bridge.recent)
        return web.json_response(
            {
                "configured": skill is not None,
                "paired": bool(skill and skill.skill_id),
                "series": bool(skill and skill.series),
                "dictionary": len(TITLES),
                "daily": skill.daily.status() if skill and skill.daily else None,
                "video_paused": bool(remote and paused_video(remote.hub, remote.appliances(), remote.clock())),
                "remote": remote is not None,
                "echos": len(remote.voice_events()) if remote else 0,
                "recent": sorted(events, key=lambda x: x["at"], reverse=True)[:8],
            },
            headers={"Cache-Control": "no-store"},
        )

    async def model(_request: web.Request) -> web.Response:
        return web.json_response(
            interaction_model(),
            headers={
                "Content-Disposition": 'attachment; filename="atalaya-es-ES.json"',
            },
        )

    async def stop(application: web.Application) -> None:
        if skill is not None:
            await skill.stop(application)
        if bridge is not None:
            await bridge.stop()

    app.on_cleanup.append(stop)
    app.router.add_get("/api/alexa/status", status)
    app.router.add_get("/api/alexa/model", model)
    app.router.add_post(PATH, call)
    app.router.add_get(PATH, describe)
