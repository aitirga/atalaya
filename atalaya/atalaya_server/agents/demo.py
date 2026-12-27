"""The demo house's plans: one connected, the other to connect. No client is ever run."""

from __future__ import annotations

import asyncio
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from .accounts import Agents
from .clients import CLAUDE_MODELS, Answer, Ask, Client, Status, Unfit


class DemoClient(Client):
    def __init__(self, status: Status, page: dict[str, str]) -> None:
        super().__init__(Path(tempfile.gettempdir()) / "atalaya-demo-agents")
        self.found, self.page = status, page

    async def look(self) -> Status:
        return self.found

    async def run(self, ask: Ask) -> Answer:
        raise Unfit("the demo house asks nobody")

    async def login(self, told: Callable[[dict[str, str]], None], code: asyncio.Future[str]) -> bool:
        told(self.page)
        await asyncio.wait({code}, timeout=60 if self.page["needs"] == "code" else 5)
        now = int(time.time())
        windows = [{"kind": "seven_day", "used": 31, "resets": now + 5 * 86400}]
        models = [{"id": "gpt-6.3-astra", "name": "GPT-6.3-Astra"}, {"id": "gpt-6-luna", "name": "GPT-6-Luna"}]
        self.found = Status("ready", "plus", self.found.models or models, self.found.windows or windows)
        return True

    async def logout(self) -> None:
        self.found = Status("signed_out", models=self.found.models)


def demo_agents() -> Agents:
    now = int(time.time())
    windows = [
        {"kind": "five_hour", "used": 20, "resets": now + 2 * 3600},
        {"kind": "seven_day", "used": 64, "resets": now + 3 * 86400},
    ]
    models = [{"id": key, "name": name} for key, name in CLAUDE_MODELS]
    claude = DemoClient(Status("ready", "pro", models, windows), {"url": "https://claude.ai/", "needs": "code"})
    page = {"url": "https://auth.openai.com/codex/device", "code": "DEMO-12345", "needs": "approval"}
    agents = Agents(None, {"claude": claude, "codex": DemoClient(Status("signed_out"), page)})
    agents.owner["claude"] = "person.ana"
    agents.status["claude"], agents.status["codex"] = claude.found, Status("signed_out")
    agents.checked = dict.fromkeys(agents.clients, now - 600)
    return agents
