"""The TV and the Apple TV on it, driven as one thing.

Opening Netflix from the dashboard takes four steps in Home Assistant: wake the
Apple TV (its media player's turn_on; with HDMI-CEC that usually turns the TV on
and puts its input), turn the TV on if it is still off (an LG wakes by Wake-on-LAN,
which Home Assistant does for webostv's turn_on), put the TV on the Apple TV's
input, and launch the app (the Apple TV's select_source). They are done here, in
order and waiting for the TV, so the page and the assistant ask for one thing.

Keys go to the Apple TV's remote (remote.send_command), from a short list: the
browser never sends Home Assistant a free-form command.

Text goes to whatever text field the Apple TV has on screen (hub.type_text). That
is also how a series nobody has watched yet is started: the Apple TV's own Search
app is opened and the title typed in it, which finds it in every app at once.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from .appliances import Appliance
from .hub import Hub, HubError, log

# What the Apple TV's remote understands (pyatv), and what the page's remote offers.
KEYS = frozenset(
    {
        "up",
        "down",
        "left",
        "right",
        "select",
        "menu",
        "home",
        "play_pause",
        "skip_backward",
        "skip_forward",
        "next",
        "previous",
        "home_hold",  # the app switcher
    }
)
SEARCH_APPS = ("search", "buscar")  # tvOS's Search app, as an English or a Spanish Apple TV lists it
SEARCH_SETTLE_SECONDS = 2.5  # the Search app takes a moment to show its text field
TYPE_TRIES = 4
TYPE_RETRY_SECONDS = 1.0
MAX_TEXT = 120
TV_ON_STATES = frozenset({"on", "playing", "paused", "idle", "buffering"})
BOX_ASLEEP = frozenset({"off", "standby", "unavailable", "unknown"})
TV_WAKE_SECONDS = 25.0
BOX_WAKE_SECONDS = 12.0
BOX_SETTLE_SECONDS = 2.0
POLL_SECONDS = 0.4


class TvError(ValueError):
    """The TV cannot do what was asked."""


def tv_of(appliances: list[Appliance], appliance_id: str) -> Appliance:
    tv = next((item for item in appliances if item.id == appliance_id and item.kind == "tv"), None)
    if tv is None:
        raise TvError("no such TV")
    return tv


def apps(hub: Hub, tv: Appliance) -> list[str]:
    streamer = tv.roles.get("streamer")
    return [str(app) for app in ((hub.states.get(streamer or "") or {}).get("a", {}).get("source_list") or [])]


def art_entities(appliances: list[Appliance]) -> set[str]:
    """The players whose cover art the page may fetch: the TVs and their boxes."""
    return {
        entity
        for item in appliances
        if item.kind == "tv"
        for role in ("media", "streamer")
        if (entity := item.roles.get(role))
    }


async def _wait(hub: Hub, entity_id: str, done, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if done((hub.states.get(entity_id) or {}).get("s"), (hub.states.get(entity_id) or {}).get("a") or {}):
            return True
        await asyncio.sleep(POLL_SECONDS)
    return False


async def wake(hub: Hub, tv: Appliance) -> dict[str, Any]:
    """Turn the Apple TV and the TV on and put the Apple TV's input; wait until both answer.

    The Apple TV is woken with its media player's turn_on (pyatv powers it on over
    Companion). Its remote's turn_on only connects Home Assistant to it: it does
    not wake a sleeping Apple TV, which is why an app asked for from a dark living
    room never opened. A box that just woke gets a moment before an app is
    launched on it.
    """
    streamer, remote, media = tv.roles.get("streamer"), tv.roles.get("streamer_remote"), tv.roles["media"]
    if not streamer:
        raise TvError(f"{tv.name} has no Apple TV")
    box_was_awake = (hub.states.get(streamer) or {}).get("s") not in BOX_ASLEEP
    if remote and (hub.states.get(streamer) or {}).get("s") == "unavailable":
        await hub.call_service("remote", "turn_on", {"entity_id": [remote]}, {})  # Home Assistant reconnects
    await hub.call_service("media_player", "turn_on", {"entity_id": [streamer]}, {})
    if (hub.states.get(media) or {}).get("s") not in TV_ON_STATES:
        await hub.call_service("media_player", "turn_on", {"entity_id": [media]}, {})
    box_awake = await _wait(hub, streamer, lambda state, _a: state not in BOX_ASLEEP, BOX_WAKE_SECONDS)
    tv_on = await _wait(hub, media, lambda state, _a: state in TV_ON_STATES, TV_WAKE_SECONDS)
    wanted = tv.streamer_input
    # HDMI-CEC may still be switching the input: a short wait first avoids pulling the TV back and forth.
    if tv_on and wanted and not await _wait(hub, media, lambda _s, attributes: attributes.get("source") == wanted, 2.0):
        await hub.call_service("media_player", "select_source", {"entity_id": [media]}, {"source": wanted})
    if not box_was_awake:
        await asyncio.sleep(BOX_SETTLE_SECONDS)
    return {"tv_on": tv_on, "box_awake": box_awake, "input": wanted}


async def open_app(hub: Hub, tv: Appliance, app: str | None, actor: str = "") -> dict[str, Any]:
    """Turn the TV and its Apple TV on, put the Apple TV's input and open `app` (or just show the Apple TV)."""
    if app is not None and app not in apps(hub, tv):
        raise TvError(f"the Apple TV has no app {app!r}")
    woke = await wake(hub, tv)
    if app is not None:
        await hub.call_service("media_player", "select_source", {"entity_id": [tv.roles["streamer"]]}, {"source": app})
    log.info("%s opened %s on %s", actor or "someone", app or "the Apple TV", tv.name)
    return {"ok": True, **woke, "app": app}


async def open_link(hub: Hub, tv: Appliance, link: str, app: str | None = None, actor: str = "") -> dict[str, Any]:
    """Open a link on the Apple TV (a series on tv.apple.com, an episode on disneyplus.com...), else its app."""
    woke = await wake(hub, tv)
    streamer = tv.roles["streamer"]
    if link:
        data = {"media_content_type": "url", "media_content_id": link}
        await hub.call_service("media_player", "play_media", {"entity_id": [streamer]}, data)
    elif app and app in apps(hub, tv):
        await hub.call_service("media_player", "select_source", {"entity_id": [streamer]}, {"source": app})
    log.info("%s opened %s on %s", actor or "someone", link or app or "the Apple TV", tv.name)
    return {"ok": True, **woke, "link": link or None, "app": app}


async def press(hub: Hub, tv: Appliance, key: str, actor: str = "") -> dict[str, Any]:
    """One key of the Apple TV's remote."""
    remote = tv.roles.get("streamer_remote")
    if not remote:
        raise TvError(f"{tv.name} has no Apple TV remote")
    if key not in KEYS:
        raise TvError(f"unknown key {key!r}")
    await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": key})
    log.debug("%s pressed %s on %s", actor or "someone", key, tv.name)
    return {"ok": True}


async def type_text(hub: Hub, tv: Appliance, text: str, actor: str = "") -> dict[str, Any]:
    """Write in the text field the Apple TV has on screen (its search box, a password...); "" empties it."""
    streamer = tv.roles.get("streamer")
    if not streamer:
        raise TvError(f"{tv.name} has no Apple TV")
    try:
        await hub.type_text(streamer, str(text)[:MAX_TEXT])
    except HubError:
        raise TvError("the Apple TV has no text field on screen") from None
    log.debug("%s typed on %s", actor or "someone", tv.name)
    return {"ok": True}


def search_app(hub: Hub, tv: Appliance) -> str | None:
    return next((app for app in apps(hub, tv) if app.casefold().strip() in SEARCH_APPS), None)


async def search_on_box(hub: Hub, tv: Appliance, text: str, actor: str = "") -> dict[str, Any]:
    """Turn everything on, open the Apple TV's Search and type `text` in it: the title shows in every app."""
    app = search_app(hub, tv)
    if app is None:
        raise TvError("the Apple TV has no Search app")
    woke = await wake(hub, tv)
    streamer = tv.roles["streamer"]
    await hub.call_service("media_player", "select_source", {"entity_id": [streamer]}, {"source": app})
    typed = False
    for _try in range(TYPE_TRIES):
        await asyncio.sleep(SEARCH_SETTLE_SECONDS if _try == 0 else TYPE_RETRY_SECONDS)
        try:
            await hub.type_text(streamer, str(text)[:MAX_TEXT])
            typed = True
            break
        except HubError:
            continue
    log.info("%s searched %r on %s%s", actor or "someone", text, tv.name, "" if typed else " (not typed)")
    return {"ok": True, **woke, "app": app, "typed": typed, "text": text}
