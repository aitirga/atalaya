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

A link may land on a title's page instead of playing (Crunchyroll's series): then
«select» is pressed on what the app has in focus, its «continue», until the Apple
TV says that app plays (start). The keys are spaced so that one that did start the
episode is seen before the next, which would pause it.

Sleep turns a TV off later: after some minutes, or when the episode on its Apple
TV ends (its title changes, or the Apple TV goes back to a menu). Then what plays
is paused, so the series stays where it was left, and the TV and the Apple TV are
turned off. What is pending is kept in a file: a restart does not forget it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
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
MAX_SLEEP_MINUTES = 360
SLEEP_POLL_SECONDS = 5.0
EPISODE_MAX_SECONDS = 4 * 3600.0  # an episode that never ends (left paused): the TV goes off all the same
BOX_PLAYING = frozenset({"playing", "paused", "buffering"})
TV_ON_STATES = frozenset({"on", "playing", "paused", "idle", "buffering"})
BOX_ASLEEP = frozenset({"off", "standby", "unavailable", "unknown"})
TV_WAKE_SECONDS = 25.0
BOX_WAKE_SECONDS = 12.0
BOX_SETTLE_SECONDS = 2.0
POLL_SECONDS = 0.4
START_SETTLE_SECONDS = 4.0  # a title's page takes this long to be there after its link
START_WAIT_SECONDS = 8.0  # how long after a «select» the Apple TV may take to say it plays
START_TRIES = 3  # a cold app may first ask who is watching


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


_starting: dict[str, asyncio.Task[bool]] = {}  # TV id -> the keys being pressed to start what was opened


async def open_link(
    hub: Hub, tv: Appliance, link: str, app: str | None = None, actor: str = "", *, press: bool = False
) -> dict[str, Any]:
    """Open a link on the Apple TV (an episode on disneyplus.com, a series in Crunchyroll...), else its app.

    `press`: the link lands on a page whose button in focus starts the episode; it is pressed, in
    the background, until the app plays. A link the Apple TV refuses falls back to opening the app.
    """
    woke = await wake(hub, tv)
    streamer = tv.roles["streamer"]
    if (pending := _starting.pop(tv.id, None)) is not None:
        pending.cancel()  # a tap on something else: the keys of the one before stop
    opened = None
    if link:
        if press and (hub.states.get(streamer) or {}).get("s") == "playing":
            # So that «playing» afterwards means the link did it.
            await hub.call_service("media_player", "media_pause", {"entity_id": [streamer]}, {})
        try:
            data = {"media_content_type": "url", "media_content_id": link}
            await hub.call_service("media_player", "play_media", {"entity_id": [streamer]}, data)
            opened = link
        except HubError as error:
            log.warning("%s would not open %s: %s", tv.name, link, error)
    if opened is None and app and app in apps(hub, tv):
        await hub.call_service("media_player", "select_source", {"entity_id": [streamer]}, {"source": app})
    if opened and press:
        task = _starting[tv.id] = asyncio.create_task(start(hub, tv, app))
        task.add_done_callback(lambda done: _starting.pop(tv.id, None) if _starting.get(tv.id) is done else None)
    log.info("%s opened %s on %s", actor or "someone", opened or app or "the Apple TV", tv.name)
    plays = "episode" if opened else "app" if app else None
    return {"ok": True, **woke, "link": opened, "app": app, "plays": plays, "pressing": bool(opened and press)}


async def start(hub: Hub, tv: Appliance, app: str | None = None) -> bool:
    """Press «select» on the page a link opened until the Apple TV plays (in `app`); True when it does."""
    streamer, remote = tv.roles["streamer"], tv.roles.get("streamer_remote")
    if not remote:
        return False

    def plays(state: Any, attributes: dict[str, Any]) -> bool:
        return state == "playing" and (not app or attributes.get("app_name") == app)

    # A title's page never plays by itself: the first «select» is pressed whatever the Apple TV says
    # meanwhile (a trailer under the page's buttons, what was on before).
    await asyncio.sleep(START_SETTLE_SECONDS)
    for _ in range(START_TRIES):
        try:
            await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": "select"})
        except HubError as error:
            log.warning("%s: could not press select: %s", tv.name, error)
            return False
        if await _wait(hub, streamer, plays, START_WAIT_SECONDS):
            return True
    log.warning("%s: what was opened did not start playing", tv.name)
    return False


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


async def seek(hub: Hub, tv: Appliance, position: Any, actor: str = "") -> dict[str, Any]:
    """Jump to a point (in seconds) of what the Apple TV plays."""
    streamer = tv.roles.get("streamer")
    state = hub.states.get(streamer or "") or {}
    try:
        duration = float(state.get("a", {}).get("media_duration"))
        position = float(position)
    except (TypeError, ValueError):
        raise TvError("nothing is playing that can be moved through") from None
    if not streamer or state.get("s") not in BOX_PLAYING:
        raise TvError("nothing is playing that can be moved through")
    position = round(max(0.0, min(position, duration - 2.0)), 1)
    await hub.call_service("media_player", "media_seek", {"entity_id": [streamer]}, {"seek_position": position})
    log.debug("%s moved %s to %s s", actor or "someone", tv.name, position)
    return {"ok": True, "position": position}


class Sleep:
    """Turns TVs off later: after some minutes, or when the episode on the Apple TV ends."""

    def __init__(self, hub: Hub, appliances: Callable[[], list[Appliance]], folder: Path | None = None) -> None:
        self.hub = hub
        self.appliances = appliances
        self.folder = folder
        # TV id -> {"set": when it was asked, "until": when to turn off, or None, "title": the episode to wait for}
        self.timers: dict[str, dict[str, Any]] = {}
        self.on_change: Callable[[], None] | None = None
        self._task: asyncio.Task[None] | None = None
        self._load()

    def describe(self) -> dict[str, dict[str, Any]]:
        """What the page shows: {tv id: {until}} or {tv id: {after: "episode"}}."""
        return {
            tv_id: {"until": timer["until"], "after": None if timer.get("until") else "episode"}
            for tv_id, timer in self.timers.items()
        }

    def set(
        self, tv: Appliance, *, minutes: Any = None, after_episode: bool = False, actor: str = ""
    ) -> dict[str, Any]:
        now = time.time()
        if after_episode:
            state = self.hub.states.get(tv.roles.get("streamer") or "") or {}
            title = state.get("a", {}).get("media_title")
            if state.get("s") not in BOX_PLAYING or not title:
                raise TvError("nothing is playing on the Apple TV")
            timer = {"set": now, "until": None, "title": str(title)}
        else:
            try:
                minutes = float(minutes)
            except (TypeError, ValueError):
                raise TvError("say in how many minutes") from None
            if not 1 <= minutes <= MAX_SLEEP_MINUTES:
                raise TvError(f"between 1 and {MAX_SLEEP_MINUTES} minutes")
            timer = {"set": now, "until": now + minutes * 60, "title": None}
        self.timers[tv.id] = timer
        log.info("%s set %s to turn off %s", actor or "someone", tv.name, _when(timer))
        self._changed()
        self.start()
        return self.describe()[tv.id]

    def cancel(self, tv_id: str) -> bool:
        if self.timers.pop(tv_id, None) is None:
            return False
        self._changed()
        return True

    def start(self) -> None:
        """Watch the clock while something is pending (called at startup too, for what the file kept)."""
        if self.timers and (self._task is None or self._task.done()):
            try:
                self._task = asyncio.get_running_loop().create_task(self._run())
            except RuntimeError:  # no loop yet: startup calls again
                self._task = None

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _run(self) -> None:
        while self.timers:
            try:
                await self.tick()
            except Exception as error:  # one bad state must not leave the TV on all night
                log.warning("tv sleep: %s", error)
            await asyncio.sleep(SLEEP_POLL_SECONDS)

    async def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        tvs = {item.id: item for item in self.appliances() if item.kind == "tv"}
        for tv_id, timer in list(self.timers.items()):
            tv = tvs.get(tv_id)
            if tv is None or (self.hub.states.get(tv.roles["media"]) or {}).get("s") not in TV_ON_STATES:
                self.cancel(tv_id)  # somebody turned it off already
            elif self._due(tv, timer, now):
                self.timers.pop(tv_id, None)
                self._changed()
                await self._turn_off(tv)

    def _due(self, tv: Appliance, timer: dict[str, Any], now: float) -> bool:
        if timer.get("until"):
            return now >= timer["until"]
        state = self.hub.states.get(tv.roles.get("streamer") or "") or {}
        title = state.get("a", {}).get("media_title")
        ended = state.get("s") not in BOX_PLAYING or (title is not None and str(title) != timer.get("title"))
        return ended or now - timer["set"] >= EPISODE_MAX_SECONDS

    async def _turn_off(self, tv: Appliance) -> None:
        streamer = tv.roles.get("streamer")
        try:
            if streamer and (self.hub.states.get(streamer) or {}).get("s") == "playing":
                # The next episode may have started by itself: it stays at its beginning.
                await self.hub.call_service("media_player", "media_pause", {"entity_id": [streamer]}, {})
            await self.hub.call_service("media_player", "turn_off", {"entity_id": [tv.roles["media"]]}, {})
            if streamer:
                await self.hub.call_service("media_player", "turn_off", {"entity_id": [streamer]}, {})
        except HubError as error:
            log.warning("tv sleep: could not turn %s off: %s", tv.name, error)
            return
        log.info("tv sleep: turned %s off", tv.name)

    def _changed(self) -> None:
        self._save()
        if self.on_change is not None:
            self.on_change()

    def _load(self) -> None:
        path = self.folder / "sleep.json" if self.folder else None
        if path is None or not path.exists():
            return
        try:
            self.timers = {str(tv_id): dict(timer) for tv_id, timer in json.loads(path.read_text()).items()}
        except (OSError, ValueError, TypeError, AttributeError) as error:
            log.warning("could not read the TV's sleep timers in %s: %s", path, error)

    def _save(self) -> None:
        if self.folder is None:
            return
        try:
            (self.folder / "sleep.json").write_text(json.dumps(self.timers))
        except OSError as error:
            log.warning("could not keep the TV's sleep timers: %s", error)


def _when(timer: dict[str, Any]) -> str:
    if timer.get("until"):
        return f"in {round((timer['until'] - timer['set']) / 60)} min"
    return f"when {timer.get('title')!r} ends"
