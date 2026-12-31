"""One disposable run of the official client per question: Claude Code (`claude -p`) or Codex (`codex app-server`).

Neither gets a shell, files or the house's secrets: the environment is made from nothing, the built-in tools are
off except the web search, and any other tool is one of Atalaya's (turn.py). What a client says when it fails may
hold an address or a sign-in link, so it is classified here and never logged.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

NAMES = ("claude", "codex")
CHECK_SECONDS = 20
LOGIN_SECONDS = 900  # what a device code lasts
EFFORTS = {"none": "low", "minimal": "low"}  # what OpenAI's API calls no thinking, for a client that always thinks
PICTURES = ("image/jpeg", "image/png", "image/webp", "image/gif")
PLANS = {"free", "go", "plus", "pro", "prolite", "team", "business", "enterprise", "edu", "max", "ultra"}
# Claude Code has no list of models to ask for; Codex says its own (Codex.look).
CLAUDE_MODELS = (
    ("claude-opus-5-6", "Opus 5.6"),
    ("claude-sonnet-5-6", "Sonnet 5.6"),
    ("claude-haiku-5-5", "Haiku 5.5"),
    ("claude-fable-5-2", "Fable 5.2"),
)
CODEX_OFF = (
    "shell_tool",
    "unified_exec",
    "apps",
    "hooks",
    "plugins",
    "multi_agent",
    "multi_agent_v2",
    "image_generation",
    "view_image",
    "memories",
    "in_app_browser",
)
_DATA_URL = re.compile(r"data:([\w.+-]+/[\w.+-]+);base64,(.+)", re.S)


class AgentError(RuntimeError):
    """The client did not answer. `rest`: how long to leave it alone before asking it again."""

    rest = 120.0


class SignedOut(AgentError):
    rest = 0.0  # its state says it: it is not asked until it is signed in


class Unfit(AgentError):
    """This client cannot take this question (a PDF for Codex): the next one may."""

    rest = 0.0


class Exhausted(AgentError):
    """The plan has nothing left, until `until`."""

    def __init__(self, message: str, until: float | None = None) -> None:
        super().__init__(message)
        self.rest = max(300.0, until - time.time()) if until else 1800.0


@dataclass
class Ask:
    instructions: str
    parts: list[dict[str, str]]  # {"text"}, {"image": data URL} or {"pdf": data URL}, in order
    model: str
    schema: dict[str, Any] | None = None
    effort: str = "low"
    web: bool = False
    seconds: float = 90.0
    tools: tuple[str, str] | None = None  # the address and key of a turn's tools (turn.py)
    draws: bool = False  # it may make a picture


@dataclass
class Answer:
    text: str
    input: int = 0
    cached: int = 0
    output: int = 0
    searches: int = 0
    pictures: list[bytes] = field(default_factory=list)


@dataclass
class Status:
    state: str = "unknown"  # ready, signed_out, other_auth, missing, unavailable or unknown
    plan: str | None = None
    models: list[dict[str, str]] = field(default_factory=list)
    windows: list[dict[str, Any]] = field(default_factory=list)  # {"kind", "used": 0-100, "resets": epoch}


def split_data(url: str) -> tuple[str, str]:
    found = _DATA_URL.fullmatch(url)
    if not found:
        raise Unfit("not a data URL")
    return found[1].lower(), found[2]


@contextlib.asynccontextmanager
async def _process(command: list[str], cwd: str, env: dict[str, str]) -> AsyncIterator[asyncio.subprocess.Process]:
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=cwd,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=32 * 1024 * 1024,
        start_new_session=True,
    )
    try:
        yield process
    finally:
        await _end(process)


async def _end(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    for sign in (15, 9):
        with contextlib.suppress(ProcessLookupError, PermissionError):  # macOS: it has just ended by itself
            os.killpg(process.pid, sign)  # its children too
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), 3)
            return


async def _frames(process: asyncio.subprocess.Process) -> AsyncIterator[dict[str, Any]]:
    assert process.stdout is not None  # noqa: S101 - it was asked for
    while line := await process.stdout.readline():
        with contextlib.suppress(ValueError):
            frame = json.loads(line)
            if isinstance(frame, dict):
                yield frame


class Client:
    name = ""
    command = ""
    install = ""

    def __init__(self, folder: Path) -> None:
        self.folder = folder  # its own sign-in, apart from any other on this machine
        self.on_windows: Callable[[list[dict[str, Any]]], None] = lambda _windows: None

    def binary(self) -> str | None:
        extra = [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
        return shutil.which(self.command, path=os.pathsep.join([os.environ.get("PATH", ""), *extra]))

    def environment(self) -> dict[str, str]:
        """From nothing: the app's own keys, Home Assistant's token included, never reach the client."""
        home = self.folder / "home"
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        shell = next((path for path in ("/bin/bash", "/bin/zsh", "/bin/sh") if Path(path).exists()), "/bin/sh")
        env = {
            "HOME": str(home),
            "USER": "atalaya",
            "PATH": os.pathsep.join(["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"]),
            "SHELL": shell,
            "LANG": "C.UTF-8",
            "TMPDIR": tempfile.gettempdir(),
        }
        if zone := os.environ.get("TZ"):
            env["TZ"] = zone
        return env

    def _need(self) -> str:
        binary = self.binary()
        if not binary:
            raise SignedOut(f"{self.command} is not installed")
        return binary

    async def look(self) -> Status:
        """Who is signed in and what is left of the plan. It sends no question and opens no browser."""
        if not self.binary():
            return Status("missing")
        try:
            return await asyncio.wait_for(self._look(), CHECK_SECONDS)
        except (AgentError, OSError, ValueError, KeyError, TypeError, AttributeError, TimeoutError):
            return Status("unavailable")

    async def run(self, ask: Ask) -> Answer:
        """The answer, or an AgentError with words that hold nothing of the account."""
        try:
            with tempfile.TemporaryDirectory(prefix="atalaya-agent-") as cwd:
                return await asyncio.wait_for(self._run(ask, cwd), ask.seconds)
        except TimeoutError:
            raise AgentError(f"{self.name} took more than {ask.seconds:.0f} s") from None
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise AgentError(f"{self.name} could not be run ({type(error).__name__})") from None

    async def _look(self) -> Status:
        raise NotImplementedError

    async def _run(self, ask: Ask, cwd: str) -> Answer:
        raise NotImplementedError

    async def login(self, told: Callable[[dict[str, str]], None], code: asyncio.Future[str]) -> bool:
        """The client's own sign-in: `told` gets the page to open, `code` what the person copies from it."""
        raise NotImplementedError

    async def logout(self) -> None:
        raise NotImplementedError


class Claude(Client):
    name = "Claude"
    command = "claude"

    def environment(self) -> dict[str, str]:
        return {
            **super().environment(),
            "CLAUDE_CONFIG_DIR": str(self.folder),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }

    async def _look(self) -> Status:
        async with _process([self._need(), "auth", "status", "--json"], str(self.folder), self.environment()) as run:
            assert run.stdout is not None  # noqa: S101
            said = json.loads(await run.stdout.read())
        if not said["loggedIn"]:
            return Status("signed_out")
        if said.get("authMethod") != "claude.ai":
            return Status("other_auth")
        plan = said.get("subscriptionType")
        models = [{"id": key, "name": name} for key, name in CLAUDE_MODELS]
        return Status("ready", plan if plan in PLANS else None, models)

    def arguments(self, ask: Ask, cwd: str) -> list[str]:
        servers: dict[str, Any] = {}
        if ask.tools:
            headers = {"Authorization": "Bearer ${ATALAYA_TURN}"}
            servers["atalaya"] = {"type": "http", "url": ask.tools[0], "headers": headers}
        said = Path(cwd) / "instructions.txt"
        said.write_text(ask.instructions, encoding="utf-8")
        allowed = [*(["WebSearch"] if ask.web else []), *(["mcp__atalaya"] if ask.tools else [])]
        return [
            self._need(),
            "-p",
            "--restricted",
            "--no-session-persistence",
            *("--tools", "WebSearch" if ask.web else ""),
            "--strict-mcp-config",
            *("--mcp-config", json.dumps({"mcpServers": servers})),
            *("--permission-mode", "dontAsk"),
            *(["--allowedTools", ",".join(allowed)] if allowed else []),
            *("--model", ask.model),
            *("--effort", EFFORTS.get(ask.effort, ask.effort)),
            *("--system-prompt-file", str(said)),
            *(["--json-schema", json.dumps(ask.schema)] if ask.schema else []),
            *("--input-format", "stream-json", "--output-format", "stream-json", "--verbose"),
        ]

    @staticmethod
    def content(parts: list[dict[str, str]]) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = []
        for part in parts:
            if "text" in part:
                content.append({"type": "text", "text": part["text"]})
                continue
            mime, data = split_data(part.get("image") or part["pdf"])
            source = {"type": "base64", "media_type": mime, "data": data}
            if "pdf" in part:
                content.append({"type": "document", "source": source})
            elif mime in PICTURES:
                content.append({"type": "image", "source": source})
            else:
                raise Unfit(f"Claude does not take {mime}")
        return content

    async def _run(self, ask: Ask, cwd: str) -> Answer:
        env = self.environment()
        if ask.tools:
            env["ATALAYA_TURN"] = ask.tools[1]
        message = {"type": "user", "message": {"role": "user", "content": self.content(ask.parts)}}
        searches = 0
        resets: float | None = None
        refused = False
        async with _process(self.arguments(ask, cwd), cwd, env) as run:
            assert run.stdin is not None  # noqa: S101
            run.stdin.write((json.dumps(message) + "\n").encode())
            await run.stdin.drain()
            run.stdin.close()
            async for frame in _frames(run):
                kind = frame.get("type")
                if kind == "assistant":
                    used = frame["message"].get("content") or []
                    searches += sum(1 for one in used if one.get("type") == "tool_use" and one["name"] == "WebSearch")
                elif kind == "rate_limit_event":
                    info = frame.get("rate_limit_info") or {}
                    self.on_windows(self.windows(info))
                    refused = info.get("status") == "rejected"
                    resets = info.get("resetsAt")
                elif kind == "result":
                    return self._answer(ask, frame, searches, refused, resets)
        raise AgentError("Claude stopped without an answer")

    @staticmethod
    def windows(info: dict[str, Any]) -> list[dict[str, Any]]:
        rows = info.get("unifiedWindows") or {}
        if not rows and info.get("rateLimitType") and info.get("utilization") is not None:
            rows = {info["rateLimitType"]: info}
        return [
            {"kind": kind, "used": round(100 * row["utilization"]), "resets": row.get("resetsAt")}
            for kind, row in rows.items()
            if isinstance(row, dict) and isinstance(row.get("utilization"), (int, float))
        ]

    @staticmethod
    def _answer(ask: Ask, frame: dict[str, Any], searches: int, refused: bool, resets: float | None) -> Answer:
        said = str(frame.get("result") or "")
        if frame.get("is_error") or frame.get("subtype") != "success":
            status = frame.get("api_error_status")
            if status == 429 or refused or re.search(r"\blimit\b", said, re.I):
                raise Exhausted("Claude's plan has reached its limit", resets)
            if status == 401 or re.search(r"not logged in|/login|authenticat", said, re.I):
                raise SignedOut("Claude is signed out")
            if status == 404:
                raise AgentError("the Claude plan does not have that model")
            raise AgentError(f"Claude did not finish ({frame.get('subtype')}, {status or 'no status'})")
        if ask.schema:
            if not isinstance(frame.get("structured_output"), dict):
                raise AgentError("Claude did not answer with the shape asked for")
            said = json.dumps(frame["structured_output"], ensure_ascii=False)
        if not said.strip():
            raise AgentError("Claude answered nothing")
        usage = frame.get("usage") or {}
        cached = int(usage.get("cache_read_input_tokens") or 0)
        fresh = int(usage.get("input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0)
        return Answer(said, fresh + cached, cached, int(usage.get("output_tokens") or 0), searches)

    async def login(self, told: Callable[[dict[str, str]], None], code: asyncio.Future[str]) -> bool:
        command = [self._need(), "auth", "login", "--claudeai"]
        env = {**self.environment(), "BROWSER": "/bin/false"}  # the page is opened by the person, on their device
        async with _process(command, str(self.folder), env) as run:
            assert run.stdin is not None and run.stdout is not None  # noqa: S101
            said = b""
            while not (link := re.search(rb"https://\S+/oauth/authorize\?\S+(?=\s)", said)):
                piece = await run.stdout.read(4096)
                if not piece:
                    return False
                said += piece
            told({"url": link[0].decode(), "needs": "code"})
            run.stdin.write((await code).encode() + b"\n")
            await run.stdin.drain()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(run.stdout.read(), 60)
            return await asyncio.wait_for(run.wait(), 10) == 0

    async def logout(self) -> None:
        async with _process([self._need(), "auth", "logout"], str(self.folder), self.environment()) as run:
            await asyncio.wait_for(run.wait(), CHECK_SECONDS)


class Codex(Client):
    name = "Codex"
    command = "codex"

    def environment(self) -> dict[str, str]:
        return {**super().environment(), "CODEX_HOME": str(self.folder)}

    @contextlib.asynccontextmanager
    async def _session(self, cwd: str, ask: Ask | None = None) -> AsyncIterator[Any]:
        env = self.environment()
        servers = "{}"
        if ask is not None and ask.tools:
            env["ATALAYA_TURN"] = ask.tools[1]
            servers = (
                f'{{atalaya={{url="{ask.tools[0]}",bearer_token_env_var="ATALAYA_TURN",required=true,'
                'default_tools_approval_mode="approve",tool_timeout_sec=300}}'
            )
        web = "live" if ask is not None and ask.web else "disabled"
        command = [self._need(), "app-server", "--stdio"]
        for setting in (
            f"mcp_servers={servers}",
            f'web_search="{web}"',
            'model_provider="openai"',
            "project_doc_max_bytes=0",
            'cli_auth_credentials_store="file"',
        ):
            command += ["-c", setting]
        for feature in CODEX_OFF:
            if feature != "image_generation" or ask is None or not ask.draws:
                command += ["--disable", feature]
        async with _process(command, cwd, env) as run:
            assert run.stdin is not None  # noqa: S101
            frames = _frames(run)
            waiting: list[dict[str, Any]] = []  # what arrived while an answer was awaited

            async def send(frame: dict[str, Any]) -> None:
                run.stdin.write((json.dumps(frame) + "\n").encode())
                await run.stdin.drain()

            async def receive() -> dict[str, Any]:
                async for frame in frames:
                    if "id" in frame and "method" in frame:  # it asks for a permission: there is none to give
                        await send({"id": frame["id"], "error": {"code": -32601, "message": "Unavailable"}})
                        continue
                    return frame
                raise AgentError("Codex stopped without an answer")

            async def request(number: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
                await send({"id": number, "method": method, "params": params})
                while True:
                    frame = await receive()
                    if frame.get("id") != number:
                        waiting.append(frame)
                        continue
                    if "error" in frame:
                        raise AgentError(f"Codex could not do {method} ({(frame['error'] or {}).get('code')})")
                    return frame.get("result") or {}

            async def following() -> dict[str, Any]:
                return waiting.pop(0) if waiting else await receive()

            await request(1, "initialize", {"clientInfo": {"name": "atalaya", "title": "Atalaya", "version": "1"}})
            await send({"method": "initialized"})
            account = (await request(2, "account/read", {})).get("account") or {}
            yield account, request, following

    async def _look(self) -> Status:
        async with self._session(str(self.folder)) as (account, request, _):
            if not account.get("type"):
                return Status("signed_out")
            if account["type"] != "chatgpt":
                return Status("other_auth")
            models = [
                {"id": str(one["id"]), "name": str(one.get("displayName") or one["id"])}
                for one in (await request(3, "model/list", {})).get("data") or []
                if not one.get("hidden")
            ]
            windows: list[dict[str, Any]] = []
            with contextlib.suppress(AgentError, KeyError, TypeError):
                windows = self.windows((await request(4, "account/rateLimits/read", {}))["rateLimits"])
            plan = account.get("planType")
            return Status("ready", plan if plan in PLANS else None, models, windows)

    @staticmethod
    def windows(limits: dict[str, Any]) -> list[dict[str, Any]]:
        found = []
        for row in (limits.get("primary"), limits.get("secondary")):
            if isinstance(row, dict) and isinstance(row.get("usedPercent"), (int, float)):
                kind = "seven_day" if (row.get("windowDurationMins") or 0) > 1440 else "five_hour"
                found.append({"kind": kind, "used": round(row["usedPercent"]), "resets": row.get("resetsAt")})
        return found

    @staticmethod
    def content(parts: list[dict[str, str]]) -> list[dict[str, Any]]:
        if any("pdf" in part for part in parts):
            raise Unfit("Codex does not take a PDF")
        return [
            {"type": "text", "text": part["text"]} if "text" in part else {"type": "image", "url": part["image"]}
            for part in parts
        ]

    async def _run(self, ask: Ask, cwd: str) -> Answer:
        content = self.content(ask.parts)
        async with self._session(cwd, ask) as (account, request, following):
            if account.get("type") != "chatgpt":
                raise SignedOut("Codex is signed out")
            thread = await request(
                5,
                "thread/start",
                {
                    "cwd": cwd,
                    "ephemeral": True,
                    "approvalPolicy": "never",
                    "sandbox": "read-only",
                    "baseInstructions": ask.instructions,
                    "model": ask.model,
                    "modelProvider": "openai",
                },
            )
            turn = {
                "threadId": thread["thread"]["id"],
                "input": content,
                "model": ask.model,
                "effort": EFFORTS.get(ask.effort, ask.effort),
                **({"outputSchema": ask.schema} if ask.schema else {}),
            }
            await request(6, "turn/start", turn)
            answer = Answer("")
            while True:
                frame = await following()
                method, params = frame.get("method"), frame.get("params") or {}
                if method == "item/completed":
                    item = params["item"]
                    if item["type"] == "agentMessage":
                        answer.text = item["text"]  # the last one is the answer
                    elif item["type"] == "webSearch":
                        answer.searches += 1
                    elif item["type"] == "imageGeneration":
                        self._keep(item, answer)
                elif method == "thread/tokenUsage/updated":
                    used = (params.get("tokenUsage") or {}).get("total") or {}
                    answer.input = int(used.get("inputTokens") or 0)
                    answer.cached = int(used.get("cachedInputTokens") or 0)
                    answer.output = int(used.get("outputTokens") or 0)
                elif method == "account/rateLimits/updated":
                    if windows := self.windows(params.get("rateLimits") or {}):
                        self.on_windows(windows)
                elif method == "turn/completed":
                    self._check(params["turn"])
                    if not answer.text.strip():
                        raise AgentError("Codex answered nothing")
                    return answer

    def _keep(self, item: dict[str, Any], answer: Answer) -> None:
        """A picture it made. It leaves another copy in its own folder, which nobody would ever clear away."""
        with contextlib.suppress(ValueError):  # not in base64
            if raw := base64.b64decode(str(item.get("result") or "").rpartition(",")[2]):
                answer.pictures.append(raw)
        drawn, saved = (self.folder / "generated_images").resolve(), Path(str(item.get("savedPath") or "/")).resolve()
        if saved.is_relative_to(drawn) and saved != drawn:
            with contextlib.suppress(OSError):
                saved.unlink()
                saved.parent.rmdir()

    @staticmethod
    def _check(turn: dict[str, Any]) -> None:
        if turn["status"] == "completed":
            return
        why = (turn.get("error") or {}).get("codexErrorInfo")
        if why in ("usageLimitExceeded", "sessionBudgetExceeded"):
            raise Exhausted("the ChatGPT plan has reached its limit")
        if why == "unauthorized":
            raise SignedOut("Codex is signed out")
        raise AgentError(f"Codex did not finish ({why if isinstance(why, str) else turn['status']})")

    async def login(self, told: Callable[[dict[str, str]], None], code: asyncio.Future[str]) -> bool:
        async with self._session(str(self.folder)) as (_, request, following):
            asked = await request(3, "account/login/start", {"type": "chatgptDeviceCode"})
            told({"url": asked["verificationUrl"], "code": asked["userCode"], "needs": "approval"})
            while True:
                frame = await following()
                if frame.get("method") == "account/login/completed":
                    return bool((frame.get("params") or {}).get("success"))

    async def logout(self) -> None:
        async with self._session(str(self.folder)) as (_, request, _following):
            await request(3, "account/logout", {})
