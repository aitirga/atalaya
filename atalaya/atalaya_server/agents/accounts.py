"""Who answers each thing Atalaya asks the AI: the owner's Claude or ChatGPT plan, or the OpenAI key as before.

A choice is "client:model" ("claude:claude-opus-5-6"), "api" (the key) or, for a task, nothing: the house's order.
An answer is asked of the task's choice, then of the house's first and second, and in the end of the key, so a
plan that runs out, a client signed out or a model gone never leaves the house without an answer.

A plan is its owner's: it answers what they ask and what Atalaya does by itself, never another person's request,
a guest's or a device nobody is known to hold. RESERVE leaves something of the plan for its owner's own work.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from ..hub import log
from .clients import LOGIN_SECONDS, AgentError, Answer, Ask, Claude, Client, Codex, SignedOut, Status
from .turn import Turns, TurnTool

OPUS = "claude:claude-opus-5-6"
ASTRA = "codex:gpt-6.3-astra"
API = "api"
RESERVE = 5  # percent of a plan's window left to its owner
CHECK_SECONDS = 2 * 3600
FIRST_CHECK_SECONDS = 20
AT_ONCE = 3  # each client run takes a few hundred MB
LOOK_SECONDS = 15  # for the first look at the plans, when something is asked as Atalaya starts
WAIT_SECONDS = 20  # for one of those places; after it, the key answers
# The modules that ask, by task: what Settings lets one choose for.
TASKS: dict[str, tuple[str, ...]] = {
    "chat": ("assistant_routes",),
    "esports": ("esports", "live_matches", "pandascore", "bertso"),
    "tv": ("guide", "creators", "episodes", "content_search", "podcasts", "podimo", "watching", "kick"),
    "music": ("spotify", "music_routes", "songs."),
    "nutrition": ("nutrition",),
    "papers": ("bill", "expense", "gas"),
    "chess": ("chess_tutor",),
    "house": (),  # everything else: the shopping list, the checkup, the notices
}
# Whose request is being answered: a function that says it, or None when Atalaya works by itself.
# Work nobody asked for and that is not worth paying: only a plan with plenty left does it, never the key.
sparing: ContextVar[bool] = ContextVar("agents_sparing", default=False)
SPARE = 25  # percent of a plan such work always leaves
asking: ContextVar[Callable[[], Awaitable[str | None]] | None] = ContextVar("agents_asking", default=None)


def task_of(module: str) -> str:
    for task, modules in TASKS.items():
        if any(module.startswith(one) for one in modules):
            return task
    return "house"


def calling() -> str:
    """The part of Atalaya on the stack that asked, by its whole module ("songs.reader")."""
    frame = sys._getframe(1)  # noqa: SLF001 - as ai_usage.caller, which gives only the last name
    package = __name__.split(".", 1)[0] + "."
    while frame is not None:
        name = str(frame.f_globals.get("__name__") or "")
        if name.startswith(package):
            name = name.removeprefix(package)
            if name not in ("ai", "ai_usage") and not name.startswith("agents"):
                return name
        frame = frame.f_back
    return ""


def split(choice: str) -> tuple[str, str]:
    client, _, model = choice.partition(":")
    return client, model


class Agents:
    def __init__(self, folder: Path | None, clients: dict[str, Client] | None = None) -> None:
        self.folder = folder
        if clients is None:
            clients = {"claude": Claude(folder / "claude"), "codex": Codex(folder / "codex")} if folder else {}
        self.clients = clients
        self.status: dict[str, Status] = {name: Status() for name in clients}
        self.checked: dict[str, float] = {}
        self.default = OPUS
        self.second = ASTRA
        self.tasks: dict[str, str] = {}
        self.reserve = RESERVE
        self.owner: dict[str, str] = {}
        self.resting: dict[str, float] = {}
        self.last: dict[str, dict[str, Any]] = {}  # task -> who answered it last and when
        self.logins: dict[str, dict[str, Any]] = {}
        self.turns = Turns()
        self.clock = time.time
        self._slots = asyncio.Semaphore(AT_ONCE)
        self._looking: dict[str, asyncio.Task[Status]] = {}
        self._watch: asyncio.Task[None] | None = None
        for name, client in clients.items():
            client.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            client.on_windows = lambda windows, name=name: self._windows(name, windows)
        self._load()

    # -- what is kept -------------------------------------------------------------------------------

    @property
    def _file(self) -> Path | None:
        return self.folder / "choice.json" if self.folder else None

    def _load(self) -> None:
        if self._file is None:
            return
        try:
            kept = json.loads(self._file.read_text())
        except (OSError, ValueError):
            return
        if not isinstance(kept, dict):
            return
        with contextlib.suppress(ValueError):
            self.choose(kept, save=False)
        owner = kept.get("owner")
        if isinstance(owner, dict):
            self.owner = {k: v for k, v in owner.items() if k in self.clients and isinstance(v, str)}

    def _save(self) -> None:
        if self._file is None:
            return
        kept = {
            "default": self.default,
            "second": self.second,
            "tasks": self.tasks,
            "reserve": self.reserve,
            "owner": self.owner,
        }
        try:
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=1))
            tmp.chmod(0o600)
            tmp.replace(self._file)
        except OSError as error:
            log.warning("agents: the choice could not be kept: %s", error)

    def choose(self, asked: dict[str, Any], *, save: bool = True) -> None:
        """The house's order and each task's own; ValueError when something is not a choice. All or nothing."""

        def valid(choice: Any) -> str:
            client, model = split(choice) if isinstance(choice, str) else ("", "")
            known = client in ("claude", "codex") and model and len(model) <= 60
            if choice != API and not (known and all(ch.isalnum() or ch in "-._" for ch in model)):
                raise ValueError("unknown choice")
            return choice

        default = valid(asked.get("default", self.default))
        second = valid(asked.get("second", self.second))
        reserve = asked.get("reserve", self.reserve)
        if isinstance(reserve, bool) or not isinstance(reserve, int) or not 0 <= reserve <= 90:
            raise ValueError("reserve")
        tasks = dict(self.tasks)
        for task, choice in (asked.get("tasks") or {}).items():
            if task not in TASKS:
                raise ValueError("unknown task")
            if choice:
                tasks[task] = valid(choice)
            else:
                tasks.pop(task, None)
        self.default, self.second, self.tasks, self.reserve = default, second, tasks, reserve
        if save:
            self._save()

    # -- the accounts -------------------------------------------------------------------------------

    async def start(self) -> None:
        if self.clients and self._watch is None:
            self._watch = asyncio.create_task(self._run())

    async def _run(self) -> None:
        """Every few hours each account is checked: that it is still signed in, its models and what is left."""
        await asyncio.sleep(FIRST_CHECK_SECONDS)
        while True:
            await self.check()
            await asyncio.sleep(CHECK_SECONDS)

    async def close(self) -> None:
        running = [task for task in (self._watch, *self._looking.values()) if task is not None]
        running += [login["task"] for login in self.logins.values()]
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        await self.turns.close()

    async def check(self, names: Iterable[str] | None = None) -> None:
        await asyncio.gather(*(self._check(name) for name in names or self.clients))

    async def _check(self, name: str) -> Status:
        """One look at a time per client: asking twice waits for the same answer."""
        if name not in self._looking:
            task = asyncio.create_task(self.clients[name].look())
            self._looking[name] = task
            task.add_done_callback(lambda _: self._looking.pop(name, None))
        found = await asyncio.shield(self._looking[name])
        before = self.status[name]
        if found.state == "unavailable" and before.state == "ready":
            log.info("agents: %s did not say how it is; it stays as it was", name)
            return before
        if found.state != before.state:
            log.info("agents: %s is %s", name, found.state)
        found.windows = found.windows or before.windows  # Claude says them only when it answers
        self.status[name], self.checked[name] = found, self.clock()
        return found

    def _windows(self, name: str, windows: list[dict[str, Any]]) -> None:
        kinds = {row["kind"] for row in windows}
        kept = [row for row in self.status[name].windows if row["kind"] not in kinds]
        self.status[name].windows = [*kept, *windows]

    def login(self, name: str, person: str) -> None:
        """Start the client's own sign-in; `person` will be whose plan it is."""
        if name in self.logins and not self.logins[name]["task"].done():
            return
        entry: dict[str, Any] = {"code": asyncio.get_running_loop().create_future(), "shown": {}, "failed": False}

        async def run() -> None:
            try:
                done = await asyncio.wait_for(
                    self.clients[name].login(entry["shown"].update, entry["code"]), LOGIN_SECONDS
                )
            except (AgentError, OSError, ValueError, KeyError, TimeoutError):
                done = False
            if done:
                self.owner[name] = person
                self.resting.pop(name, None)
                self._save()
                await self._check(name)
                log.info("agents: %s was connected", name)
            entry["failed"] = not done

        entry["task"] = asyncio.create_task(run())
        self.logins[name] = entry

    def code(self, name: str, code: str) -> bool:
        entry = self.logins.get(name)
        if entry is None or entry["task"].done() or entry["code"].done():
            return False
        entry["code"].set_result(code)
        return True

    async def cancel(self, name: str) -> None:
        if entry := self.logins.pop(name, None):
            entry["task"].cancel()
            await asyncio.gather(entry["task"], return_exceptions=True)

    async def logout(self, name: str) -> None:
        await self.cancel(name)
        with contextlib.suppress(AgentError, OSError, TimeoutError):
            await self.clients[name].logout()
        self.owner.pop(name, None)
        self.status[name] = Status()
        self._save()
        await self._check(name)

    # -- who answers --------------------------------------------------------------------------------

    def ready(self, name: str) -> bool:
        """Whether a client may be asked now: signed in, not resting and with more than the reserve left."""
        status = self.status.get(name)
        if status is None or status.state != "ready" or name not in self.owner:
            return False
        return self.resting.get(name, 0) <= self.clock() and not self._spent(name)

    def _spent(self, name: str, reserve: int | None = None) -> bool:
        now = self.clock()
        left = self.reserve if reserve is None else reserve
        return any(
            row["used"] >= 100 - left and (row.get("resets") or now + 1) > now for row in self.status[name].windows
        )

    def order(self, task: str) -> list[str]:
        """The choices to ask, in order, up to the key (which is asked when none of these answers)."""
        first = self.tasks.get(task) or self.default
        found: list[str] = []
        for choice in (first, self.default, self.second):
            if choice == API:
                break
            if choice not in found:
                found.append(choice)
        return found

    async def candidates(self, task: str, among: list[str] | None = None) -> list[str]:
        """The choices of a task, or those `among` which it has to be, that can answer whoever is asking."""
        able = [choice for choice in among or self.order(task) if self.ready(split(choice)[0])]
        if sparing.get():
            able = [choice for choice in able if not self._spent(split(choice)[0], max(self.reserve, SPARE))]
        whose = asking.get()
        if able and whose is not None:
            person = await whose()
            able = [choice for choice in able if person is not None and self.owner[split(choice)[0]] == person]
        return able

    async def ask(self, choice: str, task: str, ask: Ask, tools: list[TurnTool] | None = None) -> Answer:
        """One question to one client. What goes wrong with it is remembered, so the next one skips it."""
        name, ask.model = split(choice)
        try:
            await asyncio.wait_for(self._slots.acquire(), WAIT_SECONDS)
        except TimeoutError:
            raise AgentError("too many agents are at work") from None
        try:
            if tools:
                async with self.turns.open(tools) as ask.tools:
                    answer = await self.clients[name].run(ask)
            else:
                answer = await self.clients[name].run(ask)
        except AgentError as error:
            if error.rest:
                self.resting[name] = self.clock() + error.rest
            if isinstance(error, SignedOut):
                self.status[name] = Status("signed_out")
            log.warning("agents: %s for %s: %s", choice, task, error)
            raise
        finally:
            self._slots.release()
        self.last[task] = {"choice": choice, "at": int(self.clock())}
        return answer

    async def draw(self, instructions: str, text: str, task: str, seconds: float) -> Answer:
        """A picture. Only Codex draws; AgentError when its plan cannot answer whoever is asking, or has no room."""
        await self._settle()
        mine = [choice for choice in (*self.order(task), ASTRA) if split(choice)[0] == "codex"]
        if not mine or "codex" not in {split(choice)[0] for choice in await self.candidates(task, mine[:1])}:
            raise AgentError("no plan can draw now")
        return await self.ask(mine[0], task, Ask(instructions, [{"text": text}], "", seconds=seconds, draws=True))

    async def _settle(self) -> None:
        """The first look at the plans, when something is asked as Atalaya starts."""
        if fresh := [name for name in self.owner if name in self.clients and self.status[name].state == "unknown"]:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.check(fresh), LOOK_SECONDS)

    async def respond(
        self, body: dict[str, Any], seconds: float, module: str, helpers: list[TurnTool] | None = None
    ) -> tuple[str, dict[str, Any]] | None:
        """A question written for OpenAI's Responses API, asked of a plan: its model and an answer of the same shape.
        `helpers`: Atalaya's own tools it may use to answer (esports_research.py).

        None when no plan can answer it, and then it goes to the key as before."""
        tools = [tool.get("type") for tool in body.get("tools") or []]
        if any(kind != "web_search" for kind in tools):
            return None  # the chat, which gives its tools another way (Assistant.chat)
        # The chat never comes this way: what assistant_routes asks here is the photo of the gas meter.
        task = "papers" if module == "assistant_routes" else task_of(module)
        await self._settle()
        for choice in await self.candidates(task):
            text = body.get("text") or {}
            ask = Ask(
                instructions=str(body.get("instructions") or ""),
                parts=parts_of(body.get("input")),
                model="",
                schema=(text.get("format") or {}).get("schema"),
                effort=str((body.get("reasoning") or {}).get("effort") or "low"),
                web=bool(tools),
                seconds=seconds,
            )
            try:
                answer = await self.ask(choice, task, ask, helpers)
            except AgentError:
                continue
            if body.get("tool_choice") == "required" and tools and not helpers and not answer.searches:
                # A client cannot be made to search, and one that did not would pass a guess off as today's facts.
                log.warning("agents: %s answered %s without the search it needed", choice, task)
                continue
            return split(choice)[1], as_response(answer)
        return None

    # -- what Settings shows ------------------------------------------------------------------------

    def describe(self) -> dict[str, Any]:
        now = self.clock()
        return {
            "clients": [self._described(name, now) for name in self.clients],
            "default": self.default,
            "second": self.second,
            "tasks": {task: self.tasks.get(task) for task in TASKS},
            "last": self.last,
            "reserve": self.reserve,
        }

    def _described(self, name: str, now: float) -> dict[str, Any]:
        status, entry = self.status[name], self.logins.get(name)
        signing = entry is not None and not entry["task"].done()
        resting = self.resting.get(name, 0)
        return {
            "id": name,
            "state": "signing_in" if signing else status.state,
            "plan": status.plan,
            "models": status.models,
            "windows": [row for row in status.windows if (row.get("resets") or now + 1) > now],
            "spent": self._spent(name),
            "resting": int(resting) if resting > now else None,
            "checked": int(self.checked[name]) if name in self.checked else None,
            "owner": self.owner.get(name),
            "login": entry["shown"] if signing else None,
            "failed": bool(entry and entry["failed"] and status.state != "ready"),
        }


def parts_of(said: Any) -> list[dict[str, str]]:
    """The `input` of a Responses request as a client's parts: the text and the pictures, in order."""
    if isinstance(said, str):
        return [{"text": said}]
    parts: list[dict[str, str]] = []
    for message in said or []:
        content = message.get("content")
        if isinstance(content, str):
            parts.append({"text": content})
            continue
        for piece in content or []:
            if piece.get("type") == "input_text":
                parts.append({"text": piece["text"]})
            elif piece.get("type") == "input_image":
                parts.append({"image": piece["image_url"]})
            elif piece.get("type") == "input_file":
                parts.append({"pdf": piece["file_data"]})
    return parts


def as_response(answer: Answer) -> dict[str, Any]:
    searched = [{"type": "web_search_call", "action": {"type": "search"}} for _ in range(answer.searches)]
    said = {"type": "message", "content": [{"type": "output_text", "text": answer.text}]}
    return {
        "output": [*searched, said],
        "usage": {
            "input_tokens": answer.input,
            "input_tokens_details": {"cached_tokens": answer.cached},
            "output_tokens": answer.output,
        },
    }
