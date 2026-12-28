"""The assistant: a chat and a voice that drive the house through the tools in tools.py.

It runs on the owner's own OpenAI key (the `openai_api_key` option, or
OPENAI_API_KEY outside Home Assistant). Nothing is kept: the page holds the
conversation while it is open and sends it with every message, and the server
forgets it once it has answered. OpenAI is asked not to store it either.

* Chat: the Responses API, with the tools as functions, looped until the model
  answers in words. Two modes share it: "chat" (do things, answer questions) and
  "build" (write automations and scripts as drafts to review).
* Quick: one structured answer from a cheap model (`quick_model`, gpt-6-luna),
  for small jobs such as turning "leche, pan y fruta" into shopping list items.
* Plans: with the owner's Claude or ChatGPT plan connected (agents/), both of the above are asked of it first,
  through its official client, and of the key only when no plan can answer.
* Voice: the Realtime API over WebRTC, straight from the browser to OpenAI. The
  server opens the call: it hands OpenAI the browser's offer together with the
  session it configures (model, voice, instructions, tools) in one request, so
  no key reaches the browser. It also runs the tools the model calls, which the
  browser relays. The microphone needs HTTPS (or localhost): see __main__.py.

Every route spends the owner's money, so each one checks the Origin and counts
requests per device and per day.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

import aiohttp

from . import card_design, view_chat
from .agents.accounts import Agents, calling, sparing, split
from .agents.clients import AgentError, Ask
from .agents.turn import TurnTool
from .ai_usage import Usage, caller, counted
from .hub import log
from .made import MAX_HTML

if TYPE_CHECKING:
    from .router import Router
from .tools import CHAT, VOICE, Context, Toolbox, ToolError, strict_schema
from .viewer import Viewer

OPENAI_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-6.1-terra"
MAX_WEB_CALLS = 8  # searches and pages opened for one answer of structured(); each search is billed apart
DEFAULT_QUICK_MODEL = "gpt-6-luna"
DEFAULT_VOICE_MODEL = "gpt-realtime-2.1"
DEFAULT_VOICE = "marin"
TRANSCRIPTION_MODEL = "gpt-realtime-whisper"
MAX_STEPS = 10
MAX_MESSAGES = 40
MAX_MESSAGE_CHARS = 6000
MAX_TOOL_OUTPUT = 24_000
REQUEST_TIMEOUT = 90
AGENT_VIEW_SECONDS = 420  # it writes a whole page (made.py)
AGENT_CHAT_SECONDS = 330  # an agent does all its steps in one go, and adding an esport takes a couple of minutes
MAX_SDP = 32 * 1024  # a browser's offer is a few kB


@dataclass
class Limits:
    """How much one device and the whole house may spend."""

    per_device_per_10_min: int = 40
    tool_calls_per_10_min: int = 150
    chat_per_day: int = 600
    voice_per_day: int = 60
    quick_per_day: int = 1000


@dataclass
class _Budget:
    limits: Limits
    _recent: dict[tuple[str, str], deque[float]] = field(default_factory=dict)
    _day: str = ""
    _daily: dict[str, int] = field(default_factory=dict)

    def take(self, kind: str, address: str) -> None:
        """Count one request, or raise BudgetError when a limit is reached."""
        today = datetime.now().date().isoformat()
        if today != self._day:
            self._day, self._daily = today, {}
        window = self._recent.setdefault((kind, address), deque())
        now = time.monotonic()
        while window and now - window[0] > 600:
            window.popleft()
        per_device = self.limits.tool_calls_per_10_min if kind == "tool" else self.limits.per_device_per_10_min
        if len(window) >= per_device:
            raise BudgetError("too many requests from this device: wait a few minutes")
        daily = {
            "chat": self.limits.chat_per_day,
            "voice": self.limits.voice_per_day,
            "quick": self.limits.quick_per_day,
        }.get(kind)
        if daily is not None and self._daily.get(kind, 0) >= daily:
            raise BudgetError("the assistant has reached today's limit; it is available again tomorrow")
        window.append(now)
        self._daily[kind] = self._daily.get(kind, 0) + 1


class BudgetError(RuntimeError):
    pass


_METER = """You read domestic gas meters (Spain: Elster/Honeywell BK-G4, Itron/Actaris Gallus, Pietro Fiorentini,
Sagemcom, Diehl...) from a phone photo. Give the register: the total volume that has gone through, in m³.

How to find the register: it is the counter labelled "m³", a single row of 8 number wheels (sometimes 7 or 9)
in a window. The first wheels, on a black or dark background, are whole m³ (usually 5, often starting with
zeros). The last ones, red or in a red frame, sometimes after a comma, are the decimals (usually 3; the very
last may be a small unmarked wheel or a dial: leave it out if it has no digit). Everything else is not the
register: the serial number and its barcode, the year, "G4", "Qmax/Qmin", pmax, "V 1,2 dm³", "1 imp = 0,01 m³",
the model and the brand.

How to read it: look closely, wheel by wheel, from left to right, and write the digits exactly as they show,
keeping the leading zeros. A wheel caught between two digits is the lower one, except a 9 turning to 0, which
is still 9. Do not round and do not make up a digit you cannot see: when a wheel cannot be read, say so in the
note and set sure to false.

whole: the black wheels' digits (only digits). decimals: the red wheels' digits (only digits, may be empty).
sure: true only when every digit is clear. note: in a few words in Spanish, what was hard or what is wrong with
the photo (blurry, glare, cut off, not a gas meter), or empty. If the photo shows no gas meter or the register
cannot be read at all, whole is empty."""

_METER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "whole": {"type": "string"},
        "decimals": {"type": "string"},
        "sure": {"type": "boolean"},
        "note": {"type": "string"},
    },
    "required": ["whole", "decimals", "sure", "note"],
    "additionalProperties": False,
}


def meter_answer(raw: dict[str, Any], last: dict[str, Any] | None = None, now: float | None = None) -> dict[str, Any]:
    """The model's digits as {"m3", "sure", "note", "digits"}, checked against the last reading kept.

    The digits come as text so that the decimals are never the model's arithmetic: "01234" and "567"
    are 1234.567 m³. A meter only goes up, and a home burns a few m³ a day at most (a boiler at full
    power, 24 kW, burns about 2 m³ an hour), so a reading that goes down or jumps is flagged, not kept.
    """
    whole = "".join(ch for ch in str(raw.get("whole") or "") if ch.isdigit())
    decimals = "".join(ch for ch in str(raw.get("decimals") or "") if ch.isdigit())
    note = str(raw.get("note") or "").strip()
    if not whole:
        return {"m3": None, "sure": False, "note": note, "digits": ""}
    m3 = round(int(whole) + (int(decimals) / 10 ** len(decimals) if decimals else 0.0), 3)
    sure = bool(raw.get("sure"))
    if last is not None:
        now = time.time() if now is None else now
        hours = max(1.0, (now - float(last["at"])) / 3600)
        if m3 < float(last["m3"]):
            sure = False
            note = f"{note} · Menor que la última lectura ({last['m3']:g} m³)".strip(" ·")
        elif m3 - float(last["m3"]) > 3 * hours + 5:
            sure = False
            note = f"{note} · Demasiado por encima de la última lectura ({last['m3']:g} m³)".strip(" ·")
    return {"m3": m3, "sure": sure, "note": note, "digits": f"{whole},{decimals}" if decimals else whole}


class AssistantError(RuntimeError):
    """OpenAI refused or failed; the message is safe to show."""


# What a web search leaves in the model's sentences: «([fide.com](https://…?utm_source=openai))», a bare
# «[fide.com](https://…)» and OpenAI's own marks (private-use characters around «cite turn0search0»).
_ADDRESS = r"https?://(?:[^()\s]|\([^()\s]*\))*"
_CITED = re.compile(rf"\s*\(\s*\[[^\]]*\]\({_ADDRESS}\)(?:[\s,;]*\[[^\]]*\]\({_ADDRESS}\))*\s*\)")
_LINKED = re.compile(rf"\[([^\]]*)\]\({_ADDRESS}\)")
_MARKED = re.compile("\\s*\ue200[^\ue201]*\ue201")
_TRACKED = re.compile(r"([?&])utm_source=openai(&?)")


def uncited(value: Any) -> Any:
    """An answer without the citations a web search leaves in its texts: they are read, and said aloud, as
    they come. Sources have their own fields; an address alone only loses OpenAI's tracking."""
    if isinstance(value, dict):
        return {key: uncited(one) for key, one in value.items()}
    if isinstance(value, list):
        return [uncited(one) for one in value]
    if not isinstance(value, str):
        return value
    if "](" in value or "\ue200" in value:
        value = _MARKED.sub("", _LINKED.sub(r"\1", _CITED.sub("", value))).strip()
    return _TRACKED.sub(lambda found: found[1] if found[2] else "", value)


_PERSONA = """You are Atalaya, the voice and chat of a home, running on the owner's Home Assistant.
Reply in the language the person writes or speaks in ({lang} by default). Be brief and warm: one or two
sentences unless asked for more. No markdown tables.

How to act:
- When asked to change something, do it with the tools straight away, then say what you did in a few words.
  Ask first only when the request is genuinely ambiguous (two rooms with that name) or risky.
- Never say something is done unless the tool returned ok. If a tool fails, say why plainly.
- "All the lights", "the living room": use area targets or the entity ids listed below.
- The oven, when the house has its scripts (list_appliances says so): oven_status and oven_control, which also
  set how long it cooks, add time to it, delay its start and set its kitchen timer.
- Appliances (oven, hob, dishwasher, washer, TV, Thermomix): use list_appliances and control_appliance. Bosch
  appliances only start remotely with remote start enabled on the appliance and the door closed; the LG washer
  runs the course chosen on its own panel. Hobs never switch on remotely. Say so when it matters.
- Energy questions: appliance_energy. Its kWh are estimates from running time: say "about".
- The shopping list ("la compra", "la lista"): shopping_add, shopping_list, shopping_update. Give each item a
  short {lang} name, its aisle and one emoji; quantities only when said. When asked what is needed, call
  shopping_list and answer in a sentence: the person also sees the list as a card.
- Locks and alarms are out of reach on purpose.
- The person sees your words, and in the chat also a small card for each action and draft.

The house now ({now}):
{house}"""

_BUILD = """
You are in the automation workshop. The person describes what the house should do on its own, or a sequence to
run on demand, and you write it:
- Look up the real entity ids first (home_overview, search_entities for sensors, list_appliances, get_routine to
  start from an existing one). Never invent an entity id.
- Then call propose_automation (something that runs by itself: triggers, conditions, actions) or
  propose_script (a named sequence to run by hand or by voice). Always a complete config in Home Assistant's
  current spelling (triggers/conditions/actions with `trigger:` and `action:` keys).
- "When I leave home": trigger on the person's entity going from home to not_home, or on zone.home dropping
  to 0 for "when everybody leaves". Prefer `for:` of a couple of minutes to avoid false alarms.
- For an appliance start, add a condition that its remote start is on, and send a message to the person's phone
  when it cannot start: notify_targets lists the real notify services. Never invent one.
- After proposing, explain in two or three short lines what it does and any catch. The person saves it with the
  button on the draft; if they ask for changes, propose again with the same alias and id."""


_VIEWS = """
You are in the workshop of pages («Vistas»). Use esports_import for seasons and view_from_sources for data
tables. When the person asks for a custom design, use view_save:
- Look first at the real data it will show, with the tools the page will run, so that you know their shape.
- Then save it once, whole and working: read your script again in your head, a small screen first. If an earlier
  page is to be changed, view_get it, keep what they did not ask to change and save it with the same id.
- It must be useful today: real data and real buttons, nothing invented as if it were real.
- Afterwards say in one or two short lines what it does and what could be changed."""


def _language(lang: str | None) -> str:
    return "Spanish" if (lang or "es").startswith("es") else "English"


class Assistant:
    def __init__(
        self,
        toolbox: Toolbox,
        api_key: str | None,
        *,
        model: str | None = None,
        voice_model: str | None = None,
        voice: str | None = None,
        quick_model: str | None = None,
        limits: Limits | None = None,
    ) -> None:
        self.toolbox = toolbox
        self._key = (api_key or "").strip()
        self.model = model or DEFAULT_MODEL
        self.voice_model = voice_model or DEFAULT_VOICE_MODEL
        self.voice = voice or DEFAULT_VOICE
        self.quick_model = quick_model or DEFAULT_QUICK_MODEL
        self.budget = _Budget(limits or Limits())
        self.usage = Usage()  # what each part of Atalaya asks of the model (ai_usage.py; kept on disk by __main__)
        self._http: aiohttp.ClientSession | None = None
        # Where the page is also served over HTTPS, which the microphone needs (0: not served).
        self.https_port = 0
        # Jev, which does everyday orders without the model (router.py); None without a TypeSafe key.
        self.router: Router | None = None
        self.agents = Agents(None)  # the owner's plans (agents/); __main__ gives the ones of the house

    @property
    def enabled(self) -> bool:
        return bool(self._key) or any(self.agents.ready(name) for name in self.agents.clients)

    def describe(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "model": self.model if self.enabled else None,
            "voice_model": self.voice_model if self._key else None,
            "quick_model": self.quick_model if self.enabled else None,
            "https_port": self.https_port or None,
        }

    async def close(self) -> None:
        await self.agents.close()
        if self._http is not None:
            await self._http.close()
        if self.router is not None:
            await self.router.jev.close()

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                headers={"Authorization": f"Bearer {self._key}"},
            )
        return self._http

    async def _post(self, path: str, body: dict[str, Any], seconds: float | None = None) -> dict[str, Any]:
        if path == "/responses":
            answered = await self._planned(body, seconds or REQUEST_TIMEOUT)
            if answered is not None:
                return answered
            if sparing.get():
                raise AssistantError("no plan has room for this, and it is not worth the key")
        if not self._key:
            raise AssistantError("the assistant has no OpenAI key: set openai_api_key in the app's options")
        # A job that reads the web for a while (the day's esports) says how long it may take.
        patience = {"timeout": aiohttp.ClientTimeout(total=seconds)} if seconds else {}
        try:
            async with self._session().post(f"{OPENAI_URL}{path}", json=body, **patience) as response:
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise AssistantError(f"could not reach OpenAI ({type(error).__name__})") from None
        if response.status >= 400:
            _refused(path, response.status, payload)
        if path == "/responses" and isinstance(payload, dict):
            with contextlib.suppress(Exception):  # counting must never break an answer
                slow = " flex" if payload.get("service_tier") == "flex" else ""  # its tokens cost half
                self.usage.add(caller(), str(body.get("model") or "?") + slow, counted(body, payload))
        return payload

    async def _planned(
        self, body: dict[str, Any], seconds: float, helpers: list[TurnTool] | None = None
    ) -> dict[str, Any] | None:
        """The answer of one of the owner's plans (agents/), shaped as OpenAI's; None when none can give it."""
        module, who = calling(), caller()
        answered = await self.agents.respond(body, seconds, module, helpers)
        if answered is None:
            return None
        model, payload = answered
        with contextlib.suppress(Exception):
            self.usage.add(who, f"{model} plan", counted(body, payload))
        return payload

    async def _open_call(self, sdp: str, session: dict[str, Any]) -> str:
        """Answer a browser's WebRTC offer with a Realtime call configured by `session` (one request)."""
        if not self._key:
            raise AssistantError("the assistant has no OpenAI key: set openai_api_key in the app's options")
        form = aiohttp.FormData()  # a content type on each field makes it multipart, as OpenAI wants
        form.add_field("sdp", sdp, content_type="application/sdp")
        form.add_field("session", json.dumps(session), content_type="application/json")
        try:
            async with self._session().post(f"{OPENAI_URL}/realtime/calls", data=form) as response:
                answer = await response.text()
        except (aiohttp.ClientError, TimeoutError) as error:
            raise AssistantError(f"could not reach OpenAI ({type(error).__name__})") from None
        if response.status >= 400:
            try:
                payload = json.loads(answer)
            except ValueError:
                payload = None
            _refused("/realtime/calls", response.status, payload)
        with contextlib.suppress(Exception):
            self.usage.add("voice", str(session.get("model") or self.voice_model), {"calls": 1})
        return answer

    def instructions(self, viewer: Viewer, mode: str, lang: str | None) -> str:
        text = _PERSONA.format(
            lang=_language(lang),
            now=datetime.now(self.toolbox.time_zone()).strftime("%A %d %B %Y, %H:%M"),
            house=self.toolbox.brief(viewer),
        )
        if viewer.person:
            name = self.toolbox.hub.states.get(viewer.person, {}).get("a", {}).get("friendly_name")
            text += f"\n\nYou are talking with {name} ({viewer.person}): 'I', 'me' and 'when I leave' mean them."
        if mode in ("chat", "views"):
            text += view_chat.GUIDANCE
        return text + {"build": _BUILD, "views": _VIEWS}.get(mode, "")

    def _function_tools(self, audience: str, person: str | None = None) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
                "strict": strict_schema(tool.parameters),
            }
            for tool in self.toolbox.for_audience(audience, person)
        ]

    # -- chat ------------------------------------------------------------------

    async def chat(
        self,
        messages: Any,
        *,
        mode: str,
        viewer: Viewer,
        actor: str,
        lang: str | None,
        cards: bool = False,
        hurry: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """Answer the last message, yielding what happens: tool calls, drafts, then the reply. In a `hurry` (an
        Echo waits a few seconds and no more) it goes straight to the key, which answers sooner than a client."""
        history = _clean_history(messages)
        if not history or history[-1]["role"] != "user":
            raise AssistantError("the last message must be the person's")
        context = Context(self.toolbox.hub, viewer, CHAT, actor)
        if not hurry and (direct := view_chat.command(history, mode, self.toolbox.made)):
            name, args = direct
            outcome = await self.run_tool(name, args, context)
            yield _event_for(name, args, outcome)
            yield {"type": "reply", "text": view_chat.reply(name, outcome, lang)}
            return
        if self.router is not None and mode == "chat":
            done = await self.router.route(str(history[-1]["content"]), viewer, actor, lang)
            if done is not None:
                yield _event_for("call_service", done["arguments"], done["outcome"])
                yield {"type": "reply", "text": done["reply"], "by": "jev"}
                return
        conversation: list[dict[str, Any]] = list(history)
        tools = self._function_tools(CHAT, viewer.person)
        # Web chat only. Short orders, drafts, Alexa and voice keep their plain-text protocol.
        styled = cards and mode == "chat" and len(history[-1]["content"]) >= 32
        started = time.monotonic()
        for choice in [] if hurry and self._key else await self.agents.candidates("chat"):
            acted = False
            try:
                async for event in self._agent_chat(choice, history, viewer, mode, lang, context, styled):
                    acted = acted or event["type"] != "reply"
                    yield event
                return
            except AgentError:
                if acted:  # what it did is done: asking another would do it twice
                    raise AssistantError(
                        "the agent stopped half way: look at what it did before asking again"
                    ) from None
        extra = {}
        if styled:
            extra["text"] = {
                "format": {"type": "json_schema", "name": "message", "schema": card_design.CHAT_SCHEMA, "strict": True}
            }
        for _step in range(MAX_STEPS):
            response = await self._post(
                "/responses",
                {
                    "model": self.model,
                    **extra,
                    "instructions": self.instructions(viewer, mode, lang) + (card_design.PROMPT if styled else ""),
                    "input": list(conversation),
                    "tools": tools,
                    "store": False,
                    "include": ["reasoning.encrypted_content"],
                    "reasoning": {"effort": "low"},
                },
            )
            output = response.get("output") or []
            conversation += output
            calls = [item for item in output if item.get("type") == "function_call"]
            if not calls:
                text = "".join(
                    part.get("text", "")
                    for item in output
                    if item.get("type") == "message"
                    for part in item.get("content") or []
                    if part.get("type") == "output_text"
                ).strip()
                yield _reply(text, styled, started)
                return
            for call in calls:
                name = call.get("name", "")
                try:
                    arguments = json.loads(call.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                outcome = await self.run_tool(name, arguments, context)
                yield _event_for(name, arguments, outcome)
                conversation.append(
                    {"type": "function_call_output", "call_id": call.get("call_id"), "output": _clip(outcome)}
                )
        yield {"type": "reply", "text": "He hecho demasiados pasos seguidos; dime cómo seguir."}

    async def _agent_chat(
        self,
        choice: str,
        history: list[dict[str, Any]],
        viewer: Viewer,
        mode: str,
        lang: str | None,
        context: Context,
        styled: bool,
    ) -> AsyncIterator[dict[str, Any]]:
        """The chat answered by one of the owner's plans, with the same tools, told to the page as they are used."""
        started = time.monotonic()
        happened: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        def offered(name: str, description: str, parameters: dict[str, Any], writes: bool) -> TurnTool:
            async def run(arguments: dict[str, Any]) -> tuple[str, bool]:
                outcome = await self.run_tool(name, arguments, context)
                happened.put_nowait(_event_for(name, arguments, outcome))
                return _clip(outcome), bool(outcome.get("ok"))

            return TurnTool(name, description, parameters, run, writes)

        tools = [
            offered(tool.name, tool.description, tool.parameters, tool.writes)
            for tool in self.toolbox.for_audience(CHAT, viewer.person)
        ]
        earlier = "\n\n".join(f"{said['role']}: {said['content']}" for said in history[:-1])
        asked = f"The conversation so far:\n\n{earlier}\n\nNow they say:\n\n" if earlier else ""
        ask = Ask(
            instructions=self.instructions(viewer, mode, lang) + (card_design.PROMPT if styled else ""),
            parts=[{"text": asked + str(history[-1]["content"])}],
            model="",
            schema=card_design.CHAT_SCHEMA if styled else None,
            seconds=AGENT_VIEW_SECONDS if mode == "views" else AGENT_CHAT_SECONDS,
        )
        work = asyncio.create_task(self.agents.ask(choice, "chat", ask, tools))
        try:
            while not work.done() or not happened.empty():
                following = asyncio.create_task(happened.get())
                await asyncio.wait({work, following}, return_when=asyncio.FIRST_COMPLETED)
                if following.done():
                    yield following.result()
                else:
                    following.cancel()
            answer = await work
        finally:
            work.cancel()  # the person closed the page: the client is stopped too
            await asyncio.gather(work, return_exceptions=True)
        with contextlib.suppress(Exception):
            took = {"calls": 1, "input": answer.input, "cached": answer.cached, "output": answer.output}
            self.usage.add("assistant_routes", f"{split(choice)[1]} plan", took)
        yield {**_reply(answer.text, styled, started), "by": split(choice)[0]}

    async def run_tool(self, name: str, arguments: Any, context: Context) -> dict[str, Any]:
        try:
            return {"ok": True, "result": await self.toolbox.run(name, arguments, context)}
        except ToolError as error:
            return {"ok": False, "error": str(error)}

    # -- quick -----------------------------------------------------------------

    async def structured(
        self,
        instructions: str,
        text: str,
        schema: dict[str, Any],
        *,
        model: str | None = None,
        effort: str = "none",
        web: bool | Literal["required"] = False,
        seconds: float | None = None,
        image: str | list[str] | None = None,
        detail: str = "high",
        pdf: str | None = None,
        card: bool = False,
        patient: bool = False,
        plan: dict[str, Any] | None = None,
    ) -> Any:
        """One JSON answer from the cheap model, shaped by `schema`. No reasoning: these are small jobs.

        A job that needs knowledge or taste (what to watch, guide.py) names the main `model` and an `effort`;
        one that needs current facts can require a search with web="required", and one that reads a lot
        of it says how many `seconds` it may take. One that must see something gives an `image` (a data: URL, or
        several, each after its caption if it needs one), which goes after the text; `detail` "original" keeps
        small handwriting at the photo's own size. A job nobody is waiting for is `patient`: it goes first at
        OpenAI's slow tier, whose tokens cost half. `plan` is how one of the owner's plans is asked instead, when it
        can do more than the key: {tools, instructions, effort, seconds} (esports_research.plan_for).
        The caller counts it against the budget (kind "quick"), per device.
        """
        started = time.monotonic()
        if card:
            schema = card_design.schema_for(schema)
            instructions += card_design.PROMPT
        said: Any = text[:MAX_MESSAGE_CHARS]
        if image or pdf:
            said = [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": said},
                        *(
                            [{"type": "input_file", "filename": "ticket.pdf", "file_data": pdf}]
                            if pdf
                            else [
                                {"type": "input_image", "image_url": picture, "detail": detail}
                                if picture.startswith("data:")
                                else {"type": "input_text", "text": picture}
                                for picture in ([image] if isinstance(image, str) else image)
                            ]
                        ),
                    ],
                }
            ]
        body = {
            "model": model or self.quick_model,
            "instructions": instructions,
            "input": said,
            "store": False,
            "reasoning": {"effort": effort},
            "text": {"format": {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}},
            **({"tools": [{"type": "web_search"}], "max_tool_calls": MAX_WEB_CALLS} if web else {}),
            **({"tool_choice": "required"} if web == "required" else {}),
        }
        response = None
        if plan:
            deeper = {"instructions": instructions + plan["instructions"], "reasoning": {"effort": plan["effort"]}}
            if plan.get("web"):
                deeper["tools"] = [{"type": "web_search"}]
            response = await self._planned({**body, **deeper}, plan["seconds"], plan["tools"])
        if patient and response is None:
            try:
                response = await self._post("/responses", {**body, "service_tier": "flex"}, seconds)
            except AssistantError as error:  # no room for it now, or no longer offered: neither is billed
                log.info("the slow and cheap tier did not answer, asking as usual: %s", error)
        response = response or await self._post("/responses", body, seconds)
        raw = "".join(
            part.get("text", "")
            for item in response.get("output") or []
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        try:
            answer = uncited(json.loads(raw)) if web or plan else json.loads(raw)
            return card_design.finish(answer, time.monotonic() - started, web=bool(web or plan)) if card else answer
        except ValueError:
            raise AssistantError("the model did not answer in JSON") from None

    async def read_meter(self, image: bytes, mime: str, last: dict[str, Any] | None = None) -> dict[str, Any]:
        """What a photo of a gas meter reads: {"m3": number or None, "sure": bool, "note": text, "digits": text}.

        The photo goes at its own resolution ("original": the digits of a register are a small part of
        a photo, and "high" would shrink it to 2048 px), and the model thinks before it answers. `last`
        is the last reading kept ({"at", "m3"}), to flag a reading that cannot be. The owner checks the
        number before it is kept (gas.py). The caller counts it against the budget.
        """
        picture = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        response = await self._post(
            "/responses",
            {
                "model": self.model,
                "instructions": _METER,
                "input": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": "Read the register of this gas meter."},
                            {"type": "input_image", "image_url": picture, "detail": "original"},
                        ],
                    }
                ],
                "store": False,
                "reasoning": {"effort": "medium"},
                "text": {"format": {"type": "json_schema", "name": "meter", "schema": _METER_SCHEMA, "strict": True}},
            },
        )
        raw = "".join(
            part.get("text", "")
            for item in response.get("output") or []
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        try:
            answer = json.loads(raw)
        except ValueError:
            raise AssistantError("the model did not answer in JSON") from None
        if not isinstance(answer, dict):
            raise AssistantError("the model did not answer in JSON")
        return meter_answer(answer, last)

    # -- voice -----------------------------------------------------------------

    async def voice_call(self, viewer: Viewer, lang: str | None, sdp: str, recent: str = "") -> str:
        """Open a Realtime call for the browser's offer `sdp`, configured with the house and the tools.

        Returns OpenAI's answer for the browser. Minting a key for the browser instead costs one
        more trip to OpenAI before the call can start.
        """
        if not sdp.startswith("v=0") or len(sdp) > MAX_SDP:
            raise AssistantError("the browser sent no usable offer")
        instructions = self.instructions(viewer, "chat", lang) + (
            "\n\nYou are speaking out loud: short sentences, no lists, no entity ids, no markdown. "
            "Confirm actions in a few words ('Hecho, luces del salón al 40 %')."
        )
        if recent:
            instructions += f"\n\nThe chat so far, for context:\n{recent[-4000:]}"
        tools = [
            {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
            for t in self.toolbox.for_audience(VOICE, viewer.person)
        ]
        return await self._open_call(
            sdp,
            {
                "type": "realtime",
                "model": self.voice_model,
                "instructions": instructions,
                "tools": tools,
                "tool_choice": "auto",
                "audio": {
                    "input": {
                        "turn_detection": {"type": "semantic_vad", "create_response": True},
                        "transcription": {
                            "model": TRANSCRIPTION_MODEL,
                            "language": "es" if (lang or "es").startswith("es") else "en",
                        },
                        "noise_reduction": {"type": "far_field"},
                    },
                    "output": {"voice": self.voice},
                },
            },
        )


def _refused(path: str, status: int, payload: Any) -> None:
    """Raise what OpenAI's error means, in words the page can show."""
    message = ((payload if isinstance(payload, dict) else {}).get("error") or {}).get("message") or f"HTTP {status}"
    log.warning("OpenAI %s failed: %s", path, message)
    if status == 401:
        raise AssistantError("OpenAI refused the key: check openai_api_key")
    if status == 429:
        raise AssistantError("OpenAI says the key is over its limit or out of credit")
    raise AssistantError(f"OpenAI: {message}")


def _clean_history(messages: Any) -> list[dict[str, Any]]:
    """Only plain user/assistant text from the page: it holds the conversation, the server keeps nothing."""
    if not isinstance(messages, list):
        return []
    cleaned = []
    for message in messages[-MAX_MESSAGES:]:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            cleaned.append({"role": message["role"], "content": content[:MAX_MESSAGE_CHARS]})
    return cleaned


def _reply(text: str, styled: bool, started: float) -> dict[str, Any]:
    """The model's last words as the page takes them, with the card's looks when it chose them."""
    design: dict[str, Any] = {}
    if styled:
        with contextlib.suppress(ValueError):
            decoded = card_design.finish(json.loads(text), time.monotonic() - started)
            if isinstance(decoded, dict) and isinstance(decoded.get("reply"), str):
                text = decoded["reply"]
                if len(text) > 80:
                    design = card_design.fields(decoded)
    return {"type": "reply", "text": text or "…", **design}


def _clip(outcome: dict[str, Any]) -> str:
    text = json.dumps(outcome, ensure_ascii=False, default=str)
    result = outcome.get("result")
    # A page of its own is read whole: it is given back whole, changed (manage_tools.py).
    most = 2 * MAX_HTML if isinstance(result, dict) and "html" in result else MAX_TOOL_OUTPUT
    return text if len(text) <= most else text[:most] + "…(truncated)"


def _event_for(name: str, arguments: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]:
    """What the page shows for a tool call: a small card, or a draft to save."""
    result = outcome.get("result") if outcome.get("ok") else None
    if isinstance(result, dict) and "draft" in result:
        return {"type": "draft", "draft": result["draft"]}
    if name.startswith("shopping_") and outcome.get("ok"):
        # The page draws these as a small list: what was added, ticked, or the whole list.
        return {"type": "shopping", "name": name, "result": result}
    if name == "view_list" and isinstance(result, dict):
        return {"type": "views", "views": result["views"]}
    if isinstance(result, dict) and (
        name in ("source_search", "view_sources")
        or (name in ("source_add", "source_file", "source_store") and "source" in result)
    ):
        sources = result["sources"] if "sources" in result else [result["source"]]
        return {
            "type": "sources",
            "sources": [
                {key: item[key] for key in ("id", "title", "format", "count")}
                | ({"query": result["query"], "matches": item["matches"]} if name == "source_search" else {})
                for item in sources
            ],
        }
    if name == "esports_from_source" and isinstance(result, dict) and result.get("view"):
        return {"type": "view", "view": result["view"]}
    if name in ("view_save", "view_open", "view_manage", "view_from_sources", "view_from_matches", "esports_import"):
        if isinstance(result, dict):
            return {"type": "view", "view": result["view"]}
        arguments = {"title": arguments.get("title")}
    if name in ("esports_match", "esports_matches", "esports_tournament", "esports_expand") and isinstance(
        result, dict
    ):
        matches = [result["match"]] if name == "esports_match" else result["matches"]
        if matches:
            return {
                "type": "matches",
                "matches": [
                    {key: m.get(key) for key in ("championship", "id", "date", "name", "number", "a", "b", "watchable")}
                    for m in matches[:5]
                ],
            }
    if name in (
        "source_add",
        "source_discover",
        "source_store",
        "source_file",
        "esports_recording_add",
        "esports_broadcast_add",
    ):
        arguments = {"title": arguments.get("title")}  # never echo URL parameters to the chat log
    return {
        "type": "tool",
        "name": name,
        "arguments": arguments,
        "ok": bool(outcome.get("ok")),
        "error": outcome.get("error"),
        "summary": _summary(name, result),
    }


def _summary(name: str, result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    if name == "oven_control" and result.get("called"):
        return f"{result['called']} {result.get('data') or ''}".strip()
    if name in ("call_service", "control_appliance") and result.get("called"):
        target = result.get("target") or {}
        ids = target.get("entity_id") or target.get("area_id") or []
        return f"{result['called']} → {', '.join(ids)}"
    return None
