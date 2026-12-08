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
read or done, and too many wrong ones close the path for a while.

Alexa's free words need a word before them (its AMAZON.SearchQuery slot never stands alone), so the
model has one intent per first word («pon …», «que …», «cuánto …»: INTENTS), and the word is put
back before the rest. The words go to the assistant (ai.py, the page's chat, with its tools), as
alexa_remote.py does, and never to an Echo's own player.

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
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from aiohttp import web

from .alexa_bridge import DEFAULT_ECHO
from .alexa_remote import ALEXA
from .hub import log
from .viewer import Viewer

PATH = "/api/alexa-skill"
HEADER = "X-Atalaya-Skill"
INVOCATION = "atalaya"
SLOT = "frase"
ANSWER_SECONDS = 5.5  # Alexa gives a skill 8 s: what the assistant has by then is said by the skill itself
MAX_WORDS = 300  # characters of what was said that are passed on
MAX_SPOKEN = 700  # characters said back
WRONG = (20, 600.0)  # wrong secrets in this many seconds close the path for as long
MOVED_SECONDS = 20.0  # a voice event this close to the request is the Echo that was spoken to

# What an order starts with: (intent, the word put back before what the slot caught, as an order, after «que»,
# whether it is also said alone). «Alexa, dile a Atalaya que ponga Frieren» reaches the skill as «ponga Frieren»
# (2026-12-08: with only «pon» in the model Alexa answered for itself), so each verb is there in both forms.
VERBS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...], bool], ...] = (
    ("Pon", "pon", ("pon", "ponme", "ponnos", "reproduce"), ("ponga", "pongas", "reproduzca"), False),
    ("Dime", "dime", ("dime", "dinos"), ("diga", "digas"), False),
    ("Enciende", "enciende", ("enciende",), ("encienda", "enciendas"), False),
    ("Apaga", "apaga", ("apaga",), ("apague", "apagues"), False),
    ("Sube", "sube", ("sube",), ("suba", "subas"), False),
    ("Baja", "baja", ("baja",), ("baje", "bajes"), False),
    ("Quita", "quita", ("quita",), ("quite", "quites"), False),
    ("Pausa", "pausa", ("pausa", "para"), ("pause", "pare"), True),
    ("Sigue", "sigue", ("sigue", "continúa"), ("siga", "sigas", "continúe"), True),
    ("Adelanta", "adelanta", ("adelanta", "avanza", "salta"), ("adelante", "avance", "salte"), False),
    ("Retrocede", "retrocede", ("retrocede", "rebobina"), ("retroceda", "rebobine"), False),
    ("Busca", "busca", ("busca",), ("busque", "busques"), False),
    ("Anade", "añade", ("añade", "apunta"), ("añada", "apunte"), False),
    ("Avisa", "avisa", ("avisa",), ("avise", "avises"), False),
    ("Abre", "abre", ("abre",), ("abra", "abras"), False),
    ("Cierra", "cierra", ("cierra",), ("cierre", "cierres"), False),
    ("Cambia", "cambia", ("cambia",), ("cambie", "cambies"), False),
    ("Activa", "activa", ("activa",), ("active", "actives"), False),
    ("Desactiva", "desactiva", ("desactiva",), ("desactive", "desactives"), False),
    ("Manda", "manda", ("manda", "envía"), ("mande", "envíe"), False),
    ("Limpia", "limpia", ("limpia", "aspira"), ("limpie", "aspire"), False),
    ("Revisa", "revisa", ("revisa", "mira", "comprueba"), ("revise", "mire", "compruebe"), False),
    ("Lee", "lee", ("lee", "léeme"), ("lea", "leas"), False),
    ("Cuenta", "cuéntame", ("cuéntame", "cuenta"), ("cuente", "cuentes"), False),
    ("Calienta", "precalienta", ("calienta", "precalienta"), ("caliente", "precaliente"), False),
    ("Programa", "programa", ("programa",), ("programe", "programes"), False),
    ("Recuerda", "recuerda", ("recuerda", "recuérdame"), ("recuerde", "recuerdes"), False),
    ("Silencia", "silencia", ("silencia",), ("silencie", "silencies"), False),
    ("Deja", "deja", ("deja",), ("deje", "dejes"), False),
    ("Haz", "haz", ("haz",), ("haga", "hagas"), False),
)
# What a question or a wish starts with: (intent, the word put back, the ways it is said).
OTHERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Que", "que", ("que",)),
    ("Quiero", "quiero", ("quiero", "queremos", "quiera", "queramos")),
    ("Cuanto", "cuánto", ("cuánto", "cuánta", "cuántos", "cuántas")),
    ("Como", "cómo", ("cómo",)),
    ("Donde", "dónde", ("dónde",)),
    ("Cuando", "cuándo", ("cuándo",)),
    ("Cual", "cuál", ("cuál", "cuáles")),
    ("Quien", "quién", ("quién",)),
    ("Si", "si", ("si",)),
    ("Hay", "hay", ("hay",)),
)


def _intents() -> dict[str, tuple[str, tuple[str, ...]]]:
    """intent -> (the word put back before what the slot caught, the ways it is said)."""
    found: dict[str, tuple[str, tuple[str, ...]]] = {}
    for key, word, orders, after_que, alone in VERBS:
        samples = [f"{form} {{frase}}" for form in (*orders, *after_que)]
        samples += [f"que {form} {{frase}}" for form in after_que]
        if alone:
            samples += [*orders, *after_que]
        found[f"Frase{key}"] = (word, tuple(samples))
    for key, word, ways in OTHERS:
        found[f"Frase{key}"] = (word, tuple(f"{way} {{frase}}" for way in ways))
    return found


INTENTS = _intents()

HELLO = "Dime."
HELP = (
    "Dime qué quieres, empezando por la orden: pon el siguiente capítulo de la serie, apaga las luces del salón, "
    "cuánto llevamos gastado este mes."
)
NOT_UNDERSTOOD = "No te he entendido. Empieza por la orden: pon, apaga, dime, cuánto."
WORKING = "Voy."
NO_ASSISTANT = "El asistente de Atalaya no está encendido."
FAILED = "No he podido hacerlo: el asistente de Atalaya no responde."
DONE = "Hecho."


def interaction_model() -> dict[str, Any]:
    """What goes in the skill's JSON editor (es-ES)."""
    intents: list[dict[str, Any]] = [
        {"name": name, "samples": []}
        for name in (
            "AMAZON.CancelIntent",
            "AMAZON.HelpIntent",
            "AMAZON.StopIntent",
            "AMAZON.NavigateHomeIntent",
            "AMAZON.FallbackIntent",
        )
    ]
    for name, (_word, samples) in INTENTS.items():
        intents.append(
            {"name": name, "slots": [{"name": SLOT, "type": "AMAZON.SearchQuery"}], "samples": list(samples)}
        )
    return {"interactionModel": {"languageModel": {"invocationName": INVOCATION, "intents": intents, "types": []}}}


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


def words_of(request: dict[str, Any]) -> str | None:
    """What was said, with its first word back, from one of the model's intents; None for any other."""
    intent = request.get("intent") or {}
    found = INTENTS.get(str(intent.get("name") or ""))
    if found is None:
        return None
    value = ((intent.get("slots") or {}).get(SLOT) or {}).get("value")
    rest = re.sub(r"\s+", " ", str(value or "")).strip()
    if not rest:
        # said alone («pausa»), for the few that can be; a slot that caught nothing is not an order
        return found[0] if found[0] in found[1] else None
    return f"{found[0]} {rest}"[:MAX_WORDS]


def _when(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class Skill:
    """The skill's side in the house: who may call, what they said, what is answered and where."""

    def __init__(
        self, hub: Any, assistant: Any, path: Path | None = None, *, clock: Callable[[], float] = time.time
    ) -> None:
        self.hub = hub
        self.assistant = assistant
        self.path = path
        self.clock = clock
        self.secret = secrets.token_urlsafe(32)
        self.skill_id: str | None = None
        self.devices: dict[str, str] = {}  # Alexa's device id -> the voice event of that Echo
        self.done: list[dict[str, Any]] = []
        self._wrong: deque[float] = deque()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._load()

    # -- kept ---------------------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            kept = json.loads(self.path.read_text())
            self.secret = str(kept["secret"])
            self.skill_id = kept.get("skill_id") or None
            self.devices = {str(k): str(v) for k, v in (kept.get("devices") or {}).items()}
        except (OSError, ValueError, KeyError, TypeError):
            self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.write_text(
                json.dumps({"secret": self.secret, "skill_id": self.skill_id, "devices": self.devices})
            )
            self.path.chmod(0o600)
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
        self._wrong.append(self.clock())
        return False

    def is_ours(self, body: dict[str, Any]) -> bool:
        """The skill that calls is the one first seen with the secret."""
        system = (body.get("context") or {}).get("System") or {}
        skill_id = str(
            (system.get("application") or {}).get("applicationId")
            or ((body.get("session") or {}).get("application") or {}).get("applicationId")
            or ""
        )
        if not skill_id.startswith("amzn1.ask.skill."):
            return False
        if self.skill_id is None:
            self.skill_id = skill_id
            self._save()
            log.info("The Alexa skill is %s from now on", skill_id)
        return hmac.compare_digest(skill_id.encode(), self.skill_id.encode())

    # -- the Echo -----------------------------------------------------------------------------------

    def voice_events(self) -> list[str]:
        return sorted(
            entity_id
            for entity_id, entry in self.hub.entities.items()
            if entity_id.startswith("event.") and entity_id.endswith("_voice_event") and entry.get("platform") in ALEXA
        )

    def echo_event(self, device_id: str, asked_at: float) -> str | None:
        """The voice event of the Echo spoken to: the one that moved at the request, else the one learnt."""
        moved = [
            (when, event_id)
            for event_id in self.voice_events()
            if (when := _when((self.hub.states.get(event_id) or {}).get("s"))) and abs(when - asked_at) < MOVED_SECONDS
        ]
        if len(moved) == 1 and device_id and self.devices.get(device_id) != moved[0][1]:
            self.devices[device_id] = moved[0][1]
            self._save()
        if len(moved) == 1:
            return moved[0][1]
        return self.devices.get(device_id)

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

    async def ask(self, said: str, room: str | None) -> str:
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
                [{"role": "user", "content": question}],
                mode="chat",
                viewer=Viewer(address="alexa"),
                actor="Alexa",
                lang="es",
            ):
                if event.get("type") == "reply":
                    reply = str(event.get("text") or "")
        except Exception as error:  # noqa: BLE001 - said, rather than left in silence
            log.warning("The skill's %r: the assistant failed: %s", said, error)
            return FAILED
        return spoken(reply) or DONE

    async def handle(self, body: dict[str, Any]) -> dict[str, Any]:
        """Alexa's request to its answer."""
        request = body.get("request") or {}
        kind = request.get("type")
        if kind == "LaunchRequest":
            return say(HELLO, end=False)
        if kind != "IntentRequest":
            return {"version": "1.0", "response": {}}  # the session ended: nothing to say
        name = str((request.get("intent") or {}).get("name") or "")
        if name in ("AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.NavigateHomeIntent"):
            return say("Vale.")
        if name == "AMAZON.HelpIntent":
            return say(HELP, end=False)
        said = words_of(request)
        now = self.clock()
        if said is None:
            self.done = [*self.done, {"at": now, "said": None, "intent": name, "reply": NOT_UNDERSTOOD}][-10:]
            return say(NOT_UNDERSTOOD, end=False)
        device_id = str((((body.get("context") or {}).get("System") or {}).get("device") or {}).get("deviceId") or "")
        event_id = self.echo_event(device_id, now)
        record: dict[str, Any] = {"at": now, "said": said, "reply": None, "late": False}
        self.done = [*self.done, record][-10:]
        task = asyncio.create_task(self.ask(said, self.room(event_id)))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        finished, _pending = await asyncio.wait({task}, timeout=ANSWER_SECONDS)
        if finished:
            record["reply"] = task.result()
            log.info("The skill's %r: %s", said, record["reply"])
            return say(record["reply"])
        record["late"] = True
        late = asyncio.create_task(self._say_later(task, record, device_id, now))
        self._tasks.add(late)
        late.add_done_callback(self._tasks.discard)
        return say(WORKING)

    async def _say_later(self, task: asyncio.Task[str], record: dict[str, Any], device_id: str, asked: float) -> None:
        reply = await task
        record["reply"] = reply
        speaker = self.speaker(self.echo_event(device_id, asked))
        log.info("The skill's %r, said later on %s: %s", record["said"], speaker, reply)
        try:
            await self.hub.call_service("notify", "send_message", {"entity_id": [speaker]}, {"message": reply})
        except Exception as error:  # noqa: BLE001
            log.warning("could not say on %s: %s", speaker, error)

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


def setup(app: web.Application, skill: Skill | None, access: Any = None) -> None:
    """POST /api/alexa-skill for the skill, GET for the household at home."""
    app[SKILL] = skill

    async def call(request: web.Request) -> web.Response:
        if skill is None:
            raise web.HTTPNotFound
        if skill.closed():
            raise web.HTTPTooManyRequests(text="too many wrong keys")
        if not skill.knows(request.headers.get(HEADER)):
            raise web.HTTPForbidden(text="not the skill")
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="not JSON") from None
        if not isinstance(body, dict) or not skill.is_ours(body):
            raise web.HTTPForbidden(text="not the skill")
        return web.json_response(await skill.handle(body))

    async def describe(request: web.Request) -> web.Response:
        if skill is None:
            return web.json_response({"enabled": False})
        if access is not None and access.outside(request):
            raise web.HTTPForbidden(text="only from home")  # it carries the secret
        return web.json_response(skill.describe(getattr(access, "host", None)))

    app.router.add_post(PATH, call)
    app.router.add_get(PATH, describe)
