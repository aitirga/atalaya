"""A quick way in for everyday orders: Jev sorts them, and only the rest reach the model.

"Apaga las luces" or "baja la persiana del salón" do not need a language model
that reasons and calls tools in a loop. TypeSafe's Jev answers closed questions
about a text (which action, which room, which scene) with a probability. When it
is sure the order is one of a few plain ones, Atalaya does it itself through the
same tool and policy as the model, and answers in a sentence. Anything else
(questions, brightness or colour, temperatures, times, appliances, a doubtful
answer, Jev being slow or down) goes to the model as before.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import aiohttp

from .hub import log
from .tools import _INTERNAL, CHAT, Context, Toolbox, ToolError
from .viewer import Viewer

JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_TIMEOUT = 4.0
CONFIDENCE = 0.85  # below this the order goes to the model
MAX_TEXT = 300  # longer than an everyday order: the model reads it
MAX_SCENES = 40

OTHER = "otra"
NO_ROOM = "sin_estancia"
WHOLE_HOUSE = "toda_la_casa"

# action -> (domain, service, may it go to the whole house when no room is said)
ACTIONS: dict[str, tuple[str, str, bool]] = {
    "luces_encender": ("light", "turn_on", False),
    "luces_apagar": ("light", "turn_off", True),
    "persianas_subir": ("cover", "open_cover", True),
    "persianas_bajar": ("cover", "close_cover", True),
}
_ACTION_CRITERIA = {
    "luces_encender": "Pide encender la luz o las luces, sin decir brillo, color, hora ni condición.",
    "luces_apagar": "Pide apagar la luz o las luces, sin decir hora ni condición.",
    "persianas_subir": "Pide subir o abrir la persiana, el estor o las cortinas, del todo y ahora.",
    "persianas_bajar": "Pide bajar o cerrar la persiana, el estor o las cortinas, del todo y ahora.",
    "escena": "Pide poner o activar una escena o un ambiente concreto por su nombre.",
    OTHER: (
        "Cualquier otra cosa: una pregunta, varias órdenes a la vez, un brillo, color o posición "
        "concretos, temperatura, aire o calefacción, electrodomésticos, música o tele, una hora o "
        "condición, crear automatizaciones, o algo que no está claro."
    ),
}
_SAID = {
    "es": {
        "light.turn_on": "Hecho: he encendido las luces de {where}.",
        "light.turn_off": "Hecho: he apagado las luces de {where}.",
        "cover.open_cover": "Hecho: estoy subiendo las persianas de {where}.",
        "cover.close_cover": "Hecho: estoy bajando las persianas de {where}.",
        "scene.turn_on": "Hecho: he puesto la escena {where}.",
        WHOLE_HOUSE: "toda la casa",
    },
    "en": {
        "light.turn_on": "Done: I turned on the lights in {where}.",
        "light.turn_off": "Done: I turned off the lights in {where}.",
        "cover.open_cover": "Done: raising the blinds in {where}.",
        "cover.close_cover": "Done: lowering the blinds in {where}.",
        "scene.turn_on": "Done: scene {where} is on.",
        WHOLE_HOUSE: "the whole house",
    },
}


class JevError(RuntimeError):
    """Jev did not answer; the order goes to the model."""


class Jev:
    """The one call Atalaya makes to TypeSafe's Jev: a text and closed questions, answered with probabilities."""

    def __init__(self, api_key: str, model: str = "jev-latest", url: str = JEV_URL) -> None:
        self.api_key = api_key
        self.model = model
        self.url = url
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def ask(self, state: str, questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=JEV_TIMEOUT))
        try:
            async with self._session.post(
                self.url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "state": state, "questions": questions},
            ) as response:
                response.raise_for_status()
                return (await response.json())["answers"]
        except (aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError) as error:
            raise JevError(str(error) or type(error).__name__) from error


@dataclass
class Answer:
    choice: str
    confidence: float
    probabilities: dict[str, float]


def _answer(answers: dict[str, Any], name: str) -> Answer:
    raw = answers.get(name) or {}
    probabilities: dict[str, float] = {}
    for key, value in (raw.get("probabilities") or {}).items():
        try:
            probabilities[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    confidence = raw.get("confidence")
    if confidence is None:
        confidence = max(probabilities.values(), default=0.0)
    choice = str(raw.get("choice", ""))
    probabilities.setdefault(choice, float(confidence))
    return Answer(choice, float(confidence), probabilities)


class Router:
    def __init__(self, jev: Jev, toolbox: Toolbox, confidence: float = CONFIDENCE) -> None:
        self.jev = jev
        self.toolbox = toolbox
        self.confidence = confidence

    def _scenes(self, viewer: Viewer) -> dict[str, tuple[str, str]]:
        """Scenes a person would name, as question keys -> (entity_id, name)."""
        scenes: dict[str, tuple[str, str]] = {}
        for entity_id in sorted(self.toolbox.hub.states):
            entry = self.toolbox.hub.entities.get(entity_id) or {}
            if not entity_id.startswith("scene.") or entry.get("hidden") or not viewer.may_see(entity_id):
                continue
            described = self.toolbox.describe(entity_id, viewer)
            if described is None or _INTERNAL.match(described["name"]):
                continue  # scenes automations make on the fly
            scenes[f"escena_{len(scenes)}"] = (entity_id, described["name"])
            if len(scenes) >= MAX_SCENES:
                break
        return scenes

    def _questions(self, scenes: dict[str, tuple[str, str]]) -> dict[str, dict[str, Any]]:
        rooms = {WHOLE_HOUSE: "Toda la casa, todas las estancias o todo.", NO_ROOM: "No dice ninguna estancia."}
        rooms |= {area["id"]: f"La estancia {area['name']}." for area in self.toolbox.hub.areas}
        questions: dict[str, dict[str, Any]] = {
            "accion": {
                "type": "choice",
                "instructions": "¿Qué pide esta persona a su casa? Si duda, elige «otra».",
                "criteria": _ACTION_CRITERIA
                if scenes
                else {k: v for k, v in _ACTION_CRITERIA.items() if k != "escena"},
            },
            "estancia": {"type": "choice", "instructions": "¿De qué estancia habla?", "criteria": rooms},
        }
        if scenes:
            questions["escena"] = {
                "type": "choice",
                "instructions": "Si pide una escena, ¿cuál?",
                "criteria": {key: f"La escena «{name}»." for key, (_, name) in scenes.items()}
                | {"ninguna": "No pide ninguna de estas escenas."},
            }
        return questions

    def _plan(self, answers: dict[str, Any], scenes: dict[str, tuple[str, str]]) -> tuple[dict[str, Any], str] | None:
        """The call_service arguments and what to call the target, or None to leave it to the model."""
        action = _answer(answers, "accion")
        if action.confidence < self.confidence or action.choice == OTHER:
            return None
        if action.choice == "escena":
            scene = _answer(answers, "escena")
            if scene.confidence < self.confidence or scene.choice not in scenes:
                return None
            entity_id, name = scenes[scene.choice]
            return {
                "domain": "scene",
                "service": "turn_on",
                "entity_id": [entity_id],
                "area_id": None,
                "data": None,
            }, name
        if action.choice not in ACTIONS:
            return None
        domain, service, whole_by_default = ACTIONS[action.choice]
        room = _answer(answers, "estancia")
        # "Apaga las luces" leaves Jev between "the whole house" and "no room", which here mean the same.
        whole = room.probabilities.get(WHOLE_HOUSE, 0.0)
        if whole_by_default:
            whole += room.probabilities.get(NO_ROOM, 0.0)
        if whole >= self.confidence or (room.choice == WHOLE_HOUSE and room.confidence >= self.confidence):
            area, where = "all", WHOLE_HOUSE
        elif room.confidence < self.confidence or room.choice in (WHOLE_HOUSE, NO_ROOM):
            return None
        else:
            name = self.toolbox.area_name(room.choice)
            if name is None:
                return None
            area, where = room.choice, name
        return {"domain": domain, "service": service, "entity_id": None, "area_id": [area], "data": None}, where

    async def route(self, text: str, viewer: Viewer, actor: str, lang: str | None) -> dict[str, Any] | None:
        """Do an everyday order and say so, or None when the model should handle it."""
        text = text.strip()
        if not text or len(text) > MAX_TEXT:
            return None
        scenes = self._scenes(viewer)
        started = time.monotonic()
        try:
            answers = await self.jev.ask(f"Orden de una persona a su casa: {text}", self._questions(scenes))
        except JevError as error:
            log.warning("Jev did not answer (%s): the model takes it", error)
            return None
        plan = self._plan(answers, scenes)
        took = round(time.monotonic() - started, 2)
        if plan is None:
            log.info("%s: Jev passed %r to the model (%.2fs)", actor, text[:60], took)
            return None
        arguments, where = plan
        try:
            outcome = await self.toolbox.run("call_service", arguments, Context(self.toolbox.hub, viewer, CHAT, actor))
        except ToolError as error:
            log.info("%s: Jev's plan for %r failed (%s): the model takes it", actor, text[:60], error)
            return None
        said = _SAID.get((lang or "es")[:2], _SAID["es"])
        where = said.get(where, where)
        log.info("%s: Jev did %r itself in %.2fs", actor, text[:60], took)
        return {
            "arguments": arguments,
            "outcome": {"ok": True, "result": outcome},
            "reply": said[f"{arguments['domain']}.{arguments['service']}"].format(where=where),
        }
