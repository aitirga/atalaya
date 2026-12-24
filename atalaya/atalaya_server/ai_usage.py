"""What the assistant's model is asked, and how much: per day, per part of Atalaya and per model.

Every answer from OpenAI says what it took (`usage`: the tokens read, those read from the cache, those
written, those spent thinking), and the web searches and pictures sent show in the request and the
answer. They are added up here by who asked (the module that called the assistant: live_matches,
esports_brief, now_brief…), so the spend can be followed to where it goes. Voice calls are counted as
calls (their minutes are billed by OpenAI apart). Kept for KEEP_DAYS in data/assistant/usage.json and
shown at GET /api/assistant/usage.
"""

from __future__ import annotations

import contextlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from aiohttp import web

KEEP_DAYS = 21
FIELDS = ("calls", "input", "cached", "output", "reasoning", "web", "images")


def caller() -> str:
    """The part of Atalaya that asked: the first module on the stack outside the assistant's own."""
    frame = sys._getframe(1)  # noqa: SLF001 - the cheapest way to know who called
    while frame is not None:
        name = str(frame.f_globals.get("__name__") or "")
        if not name.endswith((".ai", ".ai_usage")) and name not in ("asyncio", "contextlib"):
            return name.rsplit(".", 1)[-1] or "?"
        frame = frame.f_back
    return "?"


def counted(body: dict[str, Any], answer: dict[str, Any]) -> dict[str, int]:
    """What one request to /responses took."""
    usage = answer.get("usage") or {}
    said = body.get("input")
    images = 0
    if isinstance(said, list):
        for item in said:
            for part in (item.get("content") or []) if isinstance(item, dict) else []:
                if isinstance(part, dict) and part.get("type") == "input_image":
                    images += 1
    return {
        "calls": 1,
        "input": int(usage.get("input_tokens") or 0),
        "cached": int((usage.get("input_tokens_details") or {}).get("cached_tokens") or 0),
        "output": int(usage.get("output_tokens") or 0),
        "reasoning": int((usage.get("output_tokens_details") or {}).get("reasoning_tokens") or 0),
        "web": sum(1 for item in answer.get("output") or [] if _searched(item)),
        "images": images,
    }


def _searched(item: dict[str, Any]) -> bool:
    """A web search that is billed: opening a page it found, or looking inside it, is not."""
    if item.get("type") != "web_search_call":
        return False
    return (item.get("action") or {}).get("type", "search") == "search"


class Usage:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.days: dict[str, dict[str, dict[str, int]]] = {}
        if path is not None and path.exists():
            with contextlib.suppress(OSError, ValueError):
                kept = json.loads(path.read_text())
                self.days = kept if isinstance(kept, dict) else {}

    def add(self, who: str, model: str, took: dict[str, int]) -> None:
        day = self.days.setdefault(date.today().isoformat(), {})
        row = day.setdefault(f"{who} · {model}", dict.fromkeys(FIELDS, 0))
        for field in FIELDS:
            row[field] = row.get(field, 0) + int(took.get(field) or 0)
        self._save()

    def describe(self, days: int = 7) -> dict[str, Any]:
        """The last `days` days, the heaviest first, and their totals per row."""
        since = (date.today() - timedelta(days=days - 1)).isoformat()
        total: dict[str, dict[str, int]] = {}
        for day, rows in self.days.items():
            if day < since:
                continue
            for key, row in rows.items():
                into = total.setdefault(key, dict.fromkeys(FIELDS, 0))
                for field in FIELDS:
                    into[field] += int(row.get(field) or 0)
        heaviest = sorted(total.items(), key=lambda item: item[1]["input"] + 4 * item[1]["output"], reverse=True)
        return {
            "since": since,
            "rows": [{"who": key, **row} for key, row in heaviest],
            "days": {day: self.days[day] for day in sorted(self.days) if day >= since},
        }

    def _save(self) -> None:
        if self.path is None:
            return
        oldest = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        self.days = {day: rows for day, rows in self.days.items() if day >= oldest}
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.days))
            tmp.replace(self.path)


USAGE = web.AppKey("ai_usage", Usage)


def setup(app: web.Application, usage: Usage) -> None:
    app[USAGE] = usage
    app.router.add_get("/api/assistant/usage", _describe)


async def _describe(request: web.Request) -> web.Response:
    """?days=7: what the model was asked, per part of Atalaya and model, the heaviest first."""
    try:
        days = max(1, min(KEEP_DAYS, int(request.query.get("days") or 7)))
    except ValueError:
        days = 7
    return web.json_response(request.app[USAGE].describe(days))
