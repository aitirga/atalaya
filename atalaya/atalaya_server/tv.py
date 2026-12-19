"""The TV and the Apple TV on it, driven as one thing.

Opening Netflix from the dashboard takes four steps in Home Assistant: wake the
Apple TV (its media player's turn_on; with HDMI-CEC that usually turns the TV on
and puts its input), turn the TV on if it is still off (an LG wakes by Wake-on-LAN,
which Home Assistant does for webostv's turn_on), put the TV on the Apple TV's
input, and launch the app (the Apple TV's select_source). Both devices can
wake together. The page and the assistant share the same checks and retries.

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

The sound goes where it is asked (sound_output): the TV's own speakers, the
soundbar on its HDMI eARC, or Bluetooth headphones. An LG on Bluetooth joins the
headphones it was last paired with, so they have to be paired with the TV once
(and free: AirPods busy with a phone may not come).
"""

from __future__ import annotations

import asyncio
import functools
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .appliances import Appliance, is_streamer_input
from .direct import Way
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
TV_WAKE_SECONDS = 40.0
TV_WAKE_AGAIN_SECONDS = 8.0  # Wake-on-LAN again: a packet gets lost, or the TV is not listening yet
BOX_WAKE_SECONDS = 12.0
BOX_SETTLE_SECONDS = 2.0
INPUT_SETTLE_SECONDS = 2.0  # HDMI-CEC may be switching the input already: not pulled back and forth
INPUT_WAIT_SECONDS = 5.0  # how long the TV may take to show the input it was asked for
INPUT_TRIES = 2  # a TV that just booted may open its home screen over the input it was given
LATE_TV_SECONDS = 300.0  # a TV that did not wake: if it is switched on meanwhile, the input is still put
INPUT_HISTORY_HOURS = 240.0
SHOWN_WAIT_SECONDS = 8.0  # how long the TV may take to see the Apple TV on its input («Apple OTT»)
APP_WAIT_SECONDS = 4.0  # how long the Apple TV may take to say it opened the app asked for
APP_TRIES = 2
HDMI_APP = re.compile(r"^com\.webos\.app\.hdmi\d+$")  # webOS's app of an HDMI input
POLL_SECONDS = 0.4
START_SETTLE_SECONDS = 4.0  # a title's page takes this long to be there after its link
START_WAIT_SECONDS = 8.0  # how long after a «select» the Apple TV may take to say it plays
START_TRIES = 3  # a cold app may first ask who is watching
EPISODE_WAIT_SECONDS = 6.0  # how long an app may take to show another episode after «next» or «previous»
CREDITS_WAIT_SECONDS = 15.0  # at the credits an app counts down to the next episode before it starts it
CREDITS_LEFT_SECONDS = 3.0  # where «next» jumps to when the app does not take it: this close to the end
RESTARTED_SECONDS = 10.0  # «previous» that put the episode back to its start, not on the one before
CHANGED_RECENTLY_SECONDS = 30.0  # an episode changed this recently (by Atalaya): a second ask is the same one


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
    while True:
        current = hub.states.get(entity_id) or {}
        if done(current.get("s"), current.get("a") or {}):
            return True
        left = end - time.monotonic()
        if left <= 0:
            return False
        await hub.wait_for_update(entity_id, min(POLL_SECONDS, left))


# The TV's media player -> the webOS app of the Apple TV's HDMI input (com.webos.app.hdmi2). It is
# opened by that id: the input's name in the TV's list changes («Apple OTT» while it is on, «HDMI 2»
# otherwise), and select_source fails with a name the list does not have at that moment.
_inputs: dict[str, str] = {}
_inputs_file: Path | None = None  # where they are kept, so a restart does not forget them (keep_inputs)
_late: dict[str, asyncio.Task[None]] = {}  # TV id -> waiting for a TV that did not wake to finish the job
_locks: dict[str, asyncio.Lock] = {}  # TV id -> one thing put on it at a time


_choices: dict[str, SourceChoice] = {}


def cancel_choice(media: str) -> None:
    """Stop a previous switch, including one still waiting for the TV to power up."""
    if choice := _choices.pop(media, None):
        for task in (choice.task, _late.pop(choice.tv.id, None), _starting.pop(choice.tv.id, None)):
            if task:
                task.cancel()


def release_source(hub: Hub, media: str) -> None:
    """An explicit change or power-off also releases the PC's temporary HDMI guard."""
    cancel_choice(media)
    if hub.on_source_choice:
        hub.on_source_choice(media)


class SourceChoice:
    """Reserve the input before waiting for a PC or a TV. A newer tap wins on this TV only."""

    def __init__(self, hub: Hub, tv: Appliance) -> None:
        self.tv = tv
        self.media = tv.roles["media"]
        self.task: asyncio.Task | None = None
        release_source(hub, self.media)
        _choices[self.media] = self

    @property
    def current(self) -> bool:
        return _choices.get(self.media) is self

    async def run(self, switch: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
        # Only the TV work is cancellable. Never cancel the HTTP handler or replay a PC order.
        if self.current:
            self.task = asyncio.create_task(switch())
            try:
                return await self.task
            except asyncio.CancelledError:
                if self.current or asyncio.current_task().cancelling():
                    raise
            finally:
                self.task = None
        return {"superseded": True}


def keep_inputs(path: Path) -> None:
    """Keep the inputs learnt in `path`, and take back those kept there before."""
    global _inputs_file
    _inputs_file = path
    try:
        kept = json.loads(path.read_text())
        _inputs.update({str(tv): str(app) for tv, app in kept.items() if HDMI_APP.match(str(app))})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as error:
        log.warning("could not read the TVs' inputs in %s: %s", path, error)


def _remember(media: str, app_id: str) -> None:
    if _inputs.get(media) == app_id:
        return
    _inputs[media] = app_id
    if _inputs_file is not None:
        try:
            _inputs_file.write_text(json.dumps(_inputs))
        except OSError as error:
            log.warning("could not keep the TVs' inputs: %s", error)


def learn(hub: Hub, tv: Appliance) -> str | None:
    """The Apple TV's input, learnt from the TV when it shows it now (or before). watching.py asks often."""
    media = tv.roles.get("media")
    if not media or not tv.roles.get("streamer"):
        return None
    attributes = (hub.states.get(media) or {}).get("a") or {}
    app_id = str(attributes.get("app_id") or "")
    if HDMI_APP.match(app_id) and is_streamer_input(attributes.get("source")):
        _remember(media, app_id)
    return _inputs.get(media)


def _one_at_a_time(func):
    """Two taps in a row do not wake the TV twice at once: the second waits for the first, then goes."""

    @functools.wraps(func)
    async def run(hub: Hub, tv: Appliance, *args: Any, **kwargs: Any) -> Any:
        async with _locks.setdefault(tv.id, asyncio.Lock()):
            return await func(hub, tv, *args, **kwargs)

    return run


async def _learn_from_history(hub: Hub, tv: Appliance) -> str | None:
    """The Apple TV's input as the TV last showed it in Home Assistant's history (the last days)."""
    media = tv.roles["media"]
    end = time.time()
    try:
        raw = await hub.ask(
            "history/history_during_period",
            start_time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(end - INPUT_HISTORY_HOURS * 3600)),
            end_time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(end)),
            entity_ids=[media],
            minimal_response=False,
            no_attributes=False,
            significant_changes_only=False,
        )
    except Exception as error:  # noqa: BLE001 - without the history, the input's name is tried
        log.info("%s: no history to learn the Apple TV's input from (%s)", tv.name, error)
        return None
    for row in reversed((raw or {}).get(media) or []):
        attributes = row.get("a") or {}
        app_id = str(attributes.get("app_id") or "")
        if HDMI_APP.match(app_id) and is_streamer_input(attributes.get("source")):
            if media not in _inputs:
                _remember(media, app_id)
            log.info("%s: the Apple TV is on %s (from the history)", tv.name, app_id)
            break
    return _inputs.get(media)


async def _tv_wakes(hub: Hub, media: str, remote: str | None = None) -> bool:
    """Wait for the TV to be on, asking it again every few seconds, two ways: Wake-on-LAN (a packet that
    an LG ignores for a while after being switched off) and «home» on the Apple TV, which, fully awake,
    switches the TV on over HDMI-CEC like its own remote does."""
    end = time.monotonic() + TV_WAKE_SECONDS
    while True:
        left = end - time.monotonic()
        if await _wait(hub, media, lambda state, _a: state in TV_ON_STATES, min(TV_WAKE_AGAIN_SECONDS, left)):
            return True
        if time.monotonic() >= end:
            return False
        log.info("%s is still off: asking again", media)
        await hub.call_service("media_player", "turn_on", {"entity_id": [media]}, {})
        if remote:
            await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": "home"})


async def _put_input(
    hub: Hub,
    tv: Appliance,
    learning: asyncio.Task[str | None] | None = None,
    *,
    again: bool = False,
    settling: bool = True,
) -> str | None:
    """Put the TV on the Apple TV's input, by its webOS app when known, else by its name; check it took.

    `again`: asked even when the TV is on it already, so that it looks at what comes in once more."""
    media = tv.roles["media"]
    app_id = learn(hub, tv)
    label = tv.streamer_input

    def there(_state: Any, attributes: dict[str, Any]) -> bool:
        return bool(app_id and attributes.get("app_id") == app_id) or is_streamer_input(attributes.get("source"))

    if not again and await _wait(hub, media, there, INPUT_SETTLE_SECONDS if settling else 0):
        return learn(hub, tv) or label
    if not app_id:
        app_id = await (learning or _learn_from_history(hub, tv))
        if not again and await _wait(hub, media, there, 0):
            return app_id or label
    for _ in range(INPUT_TRIES):
        listed = ((hub.states.get(media) or {}).get("a") or {}).get("source_list") or []
        if app_id:
            data = {"command": "system.launcher/launch", "payload": {"id": app_id}}
            await hub.call_service("webostv", "command", {"entity_id": [media]}, data)
        elif label and label in listed:
            await hub.call_service("media_player", "select_source", {"entity_id": [media]}, {"source": label})
        else:
            log.warning("%s: I do not know the Apple TV's input yet: put it once by hand", tv.name)
            return None
        if await _wait(hub, media, there, INPUT_WAIT_SECONDS):
            break
    else:
        log.warning("%s did not go to the Apple TV's input", tv.name)
    return app_id or label


_PLAIN_INPUT = re.compile(r"^\s*hdmi\s*\d*\s*$", re.I)  # an input named only by its port: nothing on it


def _shown_on(tv: Appliance):
    """Whether the TV sees the Apple TV giving picture on its input.

    webOS names an input after the device that gives picture on it, over HDMI-CEC: «Apple OTT», or
    «Apple TV» for a few seconds while it wakes (on the input, not LG's app of the same name). With
    nothing on it, the same input is just «HDMI 2»: the Apple TV is not up, whatever Home Assistant says.
    """
    media = tv.roles["media"]

    def shown(_state: Any, attributes: dict[str, Any]) -> bool:
        source = str(attributes.get("source") or "")
        if is_streamer_input(source):
            return True
        known = _inputs.get(media)
        return bool(known and attributes.get("app_id") == known and source and not _PLAIN_INPUT.match(source))

    return shown


async def _show_box(hub: Hub, tv: Appliance) -> bool:
    """Make sure the Apple TV gives picture on the TV, not only that the TV is on its input.

    An Apple TV woken over the network (pyatv) may say it is on and give no picture: after a while
    asleep it can take a key of its remote, as a real remote does, and Home Assistant's connection to
    it can go stale (orders taken, nothing done) until it connects again. So: wait, then «home» and
    the input again, then a new connection and a new wake, waiting a while after each.
    """
    media, streamer, remote = tv.roles["media"], tv.roles["streamer"], tv.roles.get("streamer_remote")
    shown = _shown_on(tv)
    if await _wait(hub, media, shown, SHOWN_WAIT_SECONDS):
        return True

    def what() -> Any:
        return ((hub.states.get(media) or {}).get("a") or {}).get("source")

    if remote:
        log.info("%s: no picture from the Apple TV (the TV shows %r): pressing home", tv.name, what())
        await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": "home"})
        if await _wait(hub, media, shown, SHOWN_WAIT_SECONDS):
            return True
        log.info("%s: still no picture (%r): connecting to the Apple TV again", tv.name, what())
        await hub.call_service("remote", "turn_off", {"entity_id": [remote]}, {})
        await hub.call_service("remote", "turn_on", {"entity_id": [remote]}, {})
        await _wait(hub, streamer, lambda state, _a: state not in BOX_ASLEEP, BOX_WAKE_SECONDS)
        await hub.call_service("media_player", "turn_on", {"entity_id": [streamer]}, {})
        await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": "home"})
    await _put_input(hub, tv, again=True)
    if await _wait(hub, media, shown, SHOWN_WAIT_SECONDS):
        return True
    log.warning("%s: the Apple TV gives no picture on the TV (it shows %r)", tv.name, what())
    return False


async def _finish_late(hub: Hub, tv: Appliance, then: Callable[[], Any] | None) -> None:
    """A TV that did not wake (an LG cleaning its panel after being switched off ignores Wake-on-LAN):
    when it is switched on by hand within a few minutes, its input is put and what was asked opened."""
    media = tv.roles["media"]
    try:
        if not await _wait(hub, media, lambda state, _a: state in TV_ON_STATES, LATE_TV_SECONDS):
            return
        await _put_input(hub, tv)
        await _show_box(hub, tv)
        if then is not None:
            await then()
        log.info("%s came on late: put the Apple TV's input", tv.name)
    except HubError as error:
        log.warning("%s came on late, but: %s", tv.name, error)


async def _on_box(hub: Hub, tv: Appliance, action: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    """Keep the entire action cancellable, including app retries, lookups and typing after wake."""
    if not tv.roles.get("streamer"):
        raise TvError(f"{tv.name} has no Apple TV")
    choice = SourceChoice(hub, tv)
    return {"ok": True, **await choice.run(action)}


async def _wake_box(hub: Hub, tv: Appliance, then: Callable[[], Any] | None = None) -> dict[str, Any]:
    """Turn the Apple TV and the TV on and put the Apple TV's input; wait until both answer.

    The Apple TV is woken with its media player's turn_on (pyatv powers it on over
    Companion). Its remote's turn_on only connects Home Assistant to it: it does
    not wake a sleeping Apple TV, which is why an app asked for from a dark living
    room never opened. A box that just woke gets a moment before an app is
    launched on it.

    A TV that stays off is asked again while it is waited for; if it still does not
    wake, the answer says so (tv_on False) and, should it be switched on by hand in
    the next minutes, the input is put then and `then` called (the app opened again).
    """
    streamer, remote, media = tv.roles.get("streamer"), tv.roles.get("streamer_remote"), tv.roles["media"]
    box_state = (hub.states.get(streamer) or {}).get("s")
    box_was_awake = box_state not in BOX_ASLEEP and box_state is not None
    tv_was_on = (hub.states.get(media) or {}).get("s") in TV_ON_STATES
    ready = box_was_awake and tv_was_on
    port = learn(hub, tv)
    if ready and await _wait(hub, media, _shown_on(tv), 0):
        return {"tv_on": True, "box_awake": True, "box_shown": True, "input": port or tv.streamer_input}

    async def box_wakes() -> bool:
        if ready:
            return True
        if remote and box_state == "unavailable":
            await hub.call_service("remote", "turn_on", {"entity_id": [remote]}, {})
        await hub.call_service("media_player", "turn_on", {"entity_id": [streamer]}, {})

        def awake(state: Any, _a: Any) -> bool:
            return bool(state and state not in BOX_ASLEEP)

        if await _wait(hub, streamer, awake, BOX_WAKE_SECONDS):
            return True
        log.info("%s: the Apple TV does not answer: reconnecting and waking it again", tv.name)
        if remote:
            await hub.call_service("remote", "turn_on", {"entity_id": [remote]}, {})
        await hub.call_service("media_player", "turn_on", {"entity_id": [streamer]}, {})
        return await _wait(hub, streamer, awake, BOX_WAKE_SECONDS)

    async def screen_wakes() -> bool:
        if (hub.states.get(media) or {}).get("s") not in TV_ON_STATES:
            await hub.call_service("media_player", "turn_on", {"entity_id": [media]}, {})
        return await _tv_wakes(hub, media, remote)

    async def box_ready() -> tuple[bool, float]:
        return await box_wakes(), time.monotonic()

    # A slow TV or input can absorb the entire settling time of a freshly woken box.
    # Cancel unfinished work on a new source choice or a refused service call.
    learning = None if port else asyncio.create_task(_learn_from_history(hub, tv))
    box = asyncio.create_task(box_ready())
    screen = asyncio.create_task(screen_wakes())
    try:
        (box_awake, awake_at), tv_on = await asyncio.gather(box, screen)
        wanted = None
        if tv_on:
            wanted = await _put_input(hub, tv, learning, settling=not ready)
    finally:
        pending = [task for task in (box, screen, learning) if task and not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    log.info(
        "%s: Apple TV %s, TV %s (%s)",
        tv.name,
        "awake" if box_awake else "asleep",
        "on" if tv_on else "off",
        ((hub.states.get(media) or {}).get("a") or {}).get("source"),
    )
    shown = False
    if tv_on:
        shown = await _show_box(hub, tv)
    else:
        log.warning("%s did not switch on: waiting for it to put the Apple TV's input", tv.name)
        task = _late[tv.id] = asyncio.create_task(_finish_late(hub, tv, then))
        task.add_done_callback(lambda done: _late.pop(tv.id, None) if _late.get(tv.id) is done else None)
    if box_awake and not box_was_awake:
        remaining = awake_at + BOX_SETTLE_SECONDS - time.monotonic()
        if remaining > 0:
            await asyncio.sleep(remaining)
    return {"tv_on": tv_on, "box_awake": box_awake, "box_shown": shown, "input": wanted or tv.streamer_input}


def _same_app(one: Any, other: Any) -> bool:
    return " ".join(str(one or "").split()).casefold() == " ".join(str(other or "").split()).casefold()


async def _launch(hub: Hub, tv: Appliance, app: str) -> bool | None:
    """Open an app on the Apple TV: True when it says so, None when it does not say (asked again once).

    The Apple TV reports the app that plays, not the one on screen: an app opened to its menu while
    another keeps a paused episode (Disney+ overnight) leaves app_name on the other. So silence is
    not failure, and nothing is said about it; an order Home Assistant refuses raises as ever.
    """
    streamer = tv.roles["streamer"]

    def opened(state: Any, attributes: dict[str, Any]) -> bool:
        return state not in BOX_ASLEEP and _same_app(attributes.get("app_name"), app)

    for attempt in range(1, APP_TRIES + 1):
        await hub.call_service("media_player", "select_source", {"entity_id": [streamer]}, {"source": app})
        # A menu often never changes app_name. Allow the full grace period before
        # retrying, then report unknown unless the retry itself confirmed it.
        if await _wait(hub, streamer, opened, APP_WAIT_SECONDS if attempt < APP_TRIES else 0):
            return True
        shows = ((hub.states.get(streamer) or {}).get("a") or {}).get("app_name")
        log.info("%s: the Apple TV does not say it opened %s (try %d; it says %r)", tv.name, app, attempt, shows)
    return None


@_one_at_a_time
async def open_app(hub: Hub, tv: Appliance, app: str | None, actor: str = "") -> dict[str, Any]:
    """Turn the TV and its Apple TV on, put the Apple TV's input and open `app` (or just show the Apple TV)."""
    if app is not None and app not in apps(hub, tv):
        raise TvError(f"the Apple TV has no app {app!r}")
    return await _on_box(hub, tv, lambda: _open_app(hub, tv, app, actor))


async def _open_app(hub: Hub, tv: Appliance, app: str | None, actor: str) -> dict[str, Any]:
    async def launch() -> bool | None:
        return await _launch(hub, tv, app)

    woke = await _wake_box(hub, tv, launch if app is not None else None)
    app_open = None
    if app is not None and woke["tv_on"] and not woke["box_shown"]:
        # No picture: the app is asked for once, not waited for (an Apple TV that gives no picture
        # does not say what it opens either); the page tells them to press a button on its remote.
        await hub.call_service("media_player", "select_source", {"entity_id": [tv.roles["streamer"]]}, {"source": app})
    elif app is not None:
        app_open = await launch()  # with the TV still off too: the app is there when it comes on
    log.info(
        "%s opened %s on %s: %s",
        actor or "someone",
        app or "the Apple TV",
        tv.name,
        ", ".join(f"{key} {value}" for key, value in {**woke, "app_open": app_open}.items()),
    )
    return {**woke, "app": app, "app_open": app_open}


_starting: dict[str, asyncio.Task[bool]] = {}  # TV id -> the keys being pressed to start what was opened


@_one_at_a_time
async def open_link(
    hub: Hub,
    tv: Appliance,
    link: str,
    app: str | None = None,
    actor: str = "",
    *,
    press: bool = False,
    resolve: Callable[[], Awaitable[Way | None]] | None = None,
) -> dict[str, Any]:
    """Open a link on the Apple TV (an episode on disneyplus.com, a series in Crunchyroll...), else its app.

    `press`: the link lands on a page whose button in focus starts the episode; it is pressed, in
    the background, until the app plays. A link the Apple TV refuses falls back to opening the app.
    """

    async def open_title() -> dict[str, Any]:
        # A first lookup can take several seconds. It only reads the catalogue,
        # so the TV can wake in parallel. Never open a title after another choice.
        lookup = asyncio.ensure_future(resolve()) if resolve else None
        try:
            woke = await _wake_box(hub, tv)
            if lookup:
                way = await lookup
                return await _play_link(hub, tv, woke, way.link if way else "", app, actor, bool(way and way.press))
            return await _play_link(hub, tv, woke, link, app, actor, press)
        finally:
            if lookup is not None and not lookup.done():
                lookup.cancel()
                await asyncio.gather(lookup, return_exceptions=True)

    return await _on_box(hub, tv, open_title)


async def _play_link(
    hub: Hub, tv: Appliance, woke: dict[str, Any], link: str, app: str | None, actor: str, press: bool
) -> dict[str, Any]:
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
        await _launch(hub, tv, app)
    if opened and press:
        task = _starting[tv.id] = asyncio.create_task(start(hub, tv, app))
        task.add_done_callback(lambda done: _starting.pop(tv.id, None) if _starting.get(tv.id) is done else None)
    log.info("%s opened %s on %s", actor or "someone", opened or app or "the Apple TV", tv.name)
    plays = "episode" if opened else "app" if app else None
    return {**woke, "link": opened, "app": app, "plays": plays, "pressing": bool(opened and press)}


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


@_one_at_a_time
async def power_on(hub: Hub, tv: Appliance, actor: str = "") -> dict[str, Any]:
    """The power button: only the TV, on whatever input it had. Wake-on-LAN (Home Assistant's turn_on
    for an LG), again every few seconds while it does not answer. Never «home» on the Apple TV, as
    opening an app does: its HDMI-CEC would switch the TV to the Apple TV's input."""
    media = tv.roles.get("media")
    if not media:
        raise TvError(f"{tv.name} has no screen to switch on")
    if (hub.states.get(media) or {}).get("s") in TV_ON_STATES:
        return {"ok": True, "tv_on": True}
    await hub.call_service("media_player", "turn_on", {"entity_id": [media]}, {})
    on = await _tv_wakes(hub, media)
    log.info("%s switched %s on%s", actor or "someone", tv.name, "" if on else ": it did not answer")
    return {"ok": True, "tv_on": on}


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


@_one_at_a_time
async def search_on_box(hub: Hub, tv: Appliance, text: str, actor: str = "") -> dict[str, Any]:
    """Turn everything on, open the Apple TV's Search and type `text` in it: the title shows in every app."""
    app = search_app(hub, tv)
    if app is None:
        raise TvError("the Apple TV has no Search app")
    return await _on_box(hub, tv, lambda: _search(hub, tv, app, text, actor))


async def _search(hub: Hub, tv: Appliance, app: str, text: str, actor: str) -> dict[str, Any]:
    woke = await _wake_box(hub, tv)
    streamer = tv.roles["streamer"]
    confirmed = await _launch(hub, tv, app)
    typed = False
    delays = [SEARCH_SETTLE_SECONDS, *([TYPE_RETRY_SECONDS] * (TYPE_TRIES - 1))]
    if confirmed:
        delays[:1] = [0, min(0.5, SEARCH_SETTLE_SECONDS), max(0, SEARCH_SETTLE_SECONDS - 0.5)]
    for delay in delays:
        if delay:
            await asyncio.sleep(delay)
        try:
            await hub.type_text(streamer, str(text)[:MAX_TEXT])
            typed = True
            break
        except HubError:
            continue
    log.info("%s searched %r on %s%s", actor or "someone", text, tv.name, "" if typed else " (not typed)")
    return {**woke, "app": app, "typed": typed, "text": text}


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


# -- the next or the previous episode -----------------------------------------------------------------

_episode_changed: dict[str, float] = {}  # TV id -> when Atalaya last moved it to another episode
_episode_changing: set[str] = set()  # TV ids being moved to another episode right now


def episode_changed_recently(tv: Appliance, now: float | None = None) -> bool:
    """Whether Atalaya moved this TV to another episode a moment ago: two ways of asking for one
    «next» (an Alexa scene and the words heard by the Echo) must not skip two."""
    when = _episode_changed.get(tv.id)
    return when is not None and (time.time() if now is None else now) - when < CHANGED_RECENTLY_SECONDS


_PLAYS = ("app_name", "media_content_id", "media_title", "media_series_title", "media_season", "media_episode")


def _what_plays(hub: Hub, streamer: str) -> tuple[Any, ...]:
    attributes = (hub.states.get(streamer) or {}).get("a") or {}
    return tuple(attributes.get(key) for key in _PLAYS)


def _elsewhere(hub: Hub, streamer: str, before: tuple[Any, ...], *, restart_counts: bool = False):
    """Done once the Apple TV plays something else than `before` in the same app: another id, title or
    length. Some apps (Prime Video) only name the series: with `restart_counts`, starting again from
    the beginning counts too (after «next», never something it would do on the same episode)."""
    was = _position_now(hub.states.get(streamer))
    long_before = _duration(hub.states.get(streamer))

    def done(state: Any, _attributes: dict[str, Any]) -> bool:
        if state not in ("playing", "buffering"):
            return False
        now = _what_plays(hub, streamer)
        if now[0] != before[0]:
            return False
        if any(now[1:]) and now[1:] != before[1:]:
            return True
        length = _duration(hub.states.get(streamer))
        if length and long_before and abs(length - long_before) > 1:
            return True
        at = _position_now(hub.states.get(streamer))
        return restart_counts and at is not None and was is not None and at < RESTARTED_SECONDS * 2 < was - 60

    return done


def _duration(state: dict[str, Any] | None) -> float | None:
    try:
        return float(((state or {}).get("a") or {}).get("media_duration")) or None
    except (TypeError, ValueError):
        return None


async def _media(hub: Hub, streamer: str, service: str, data: dict[str, Any] | None = None) -> bool:
    try:
        await hub.call_service("media_player", service, {"entity_id": [streamer]}, data or {})
    except HubError as error:
        log.info("%s on %s failed: %s", service, streamer, error)
        return False
    return True


@_one_at_a_time
async def _next_episode(hub: Hub, tv: Appliance) -> str | None:
    """The steps that reach the next episode, each one tried when the one before did nothing.

    1. The Apple TV's «next» (apps that keep a queue of episodes take it).
    2. A jump to the credits: every app then counts down to the next episode and plays it.
    3. «select» on what the credits show in focus, the next episode, when the app waits for it.
    Returns how it got there, or None.
    """
    streamer = tv.roles["streamer"]
    before = _what_plays(hub, streamer)
    elsewhere = _elsewhere(hub, streamer, before, restart_counts=True)
    if await _media(hub, streamer, "media_next_track") and await _wait(hub, streamer, elsewhere, EPISODE_WAIT_SECONDS):
        return "next"
    state = hub.states.get(streamer) or {}
    duration = _duration(state) or 0.0
    if duration > CREDITS_LEFT_SECONDS * 2 and state.get("s") in BOX_PLAYING:
        if state.get("s") == "paused":
            await _media(hub, streamer, "media_play")
        await _media(hub, streamer, "media_seek", {"seek_position": round(duration - CREDITS_LEFT_SECONDS, 1)})
        if await _wait(hub, streamer, elsewhere, CREDITS_WAIT_SECONDS):
            return "credits"
    remote = tv.roles.get("streamer_remote")
    # «select» only on the credits' screen: on the episode still playing it would pause it.
    if remote and (hub.states.get(streamer) or {}).get("s") != "playing":
        try:
            await hub.call_service("remote", "send_command", {"entity_id": [remote]}, {"command": "select"})
        except HubError as error:
            log.info("%s: could not press select: %s", tv.name, error)
        else:
            if await _wait(hub, streamer, elsewhere, START_WAIT_SECONDS):
                return "select"
    return None


@_one_at_a_time
async def _previous_episode(hub: Hub, tv: Appliance) -> str | None:
    """The Apple TV's «previous»: apps put the episode back to its start first, so a second one goes to
    the episode before. When neither reaches it, the episode is put back where it was."""
    streamer = tv.roles["streamer"]
    before = _what_plays(hub, streamer)
    elsewhere = _elsewhere(hub, streamer, before)
    was = _position_now(hub.states.get(streamer))
    for attempt in range(2):
        if not await _media(hub, streamer, "media_previous_track"):
            break
        if await _wait(hub, streamer, elsewhere, EPISODE_WAIT_SECONDS):
            return "previous"
        at = _position_now(hub.states.get(streamer))
        restarted = at is not None and at < RESTARTED_SECONDS and (was or 0) > RESTARTED_SECONDS * 2
        if attempt or not restarted:
            break
    if was is not None and (at := _position_now(hub.states.get(streamer))) is not None and abs(at - was) > 5:
        await _media(hub, streamer, "media_seek", {"seek_position": round(was, 1)})
    return None


def _position_now(state: dict[str, Any] | None) -> float | None:
    """Where the Apple TV is now: what it last reported plus the time played since."""
    attributes = (state or {}).get("a") or {}
    try:
        position = float(attributes.get("media_position"))
    except (TypeError, ValueError):
        return None
    if (state or {}).get("s") == "playing":
        try:
            reported = datetime.fromisoformat(str(attributes.get("media_position_updated_at"))).timestamp()
            position += max(0.0, time.time() - reported)
        except (TypeError, ValueError):
            pass
    return position


async def change_episode(
    hub: Hub,
    tv: Appliance,
    direction: str,
    actor: str = "",
    *,
    fallback: Callable[[], Awaitable[Any]] | None = None,
) -> dict[str, Any]:
    """Put the next (`direction` "next") or the previous ("previous") episode of what the Apple TV plays.

    `fallback`, for «next» when no step reached it: what the series' card would do (Crunchyroll's
    page with «continue» in focus, which after the credits is the next episode).
    Returns {ok, changed, how}.
    """
    streamer = tv.roles.get("streamer")
    if not streamer:
        raise TvError(f"{tv.name} has no Apple TV")
    if direction not in ("next", "previous"):
        raise TvError(f"unknown direction {direction!r}")
    if (hub.states.get(streamer) or {}).get("s") not in BOX_PLAYING:
        raise TvError("nothing is playing on the Apple TV")
    if tv.id in _episode_changing or episode_changed_recently(tv):
        # The same «next» asked twice (the page's button, then Alexa while it was still at it): one.
        log.info("%s asked for the %s episode on %s: already done", actor or "someone", direction, tv.name)
        return {"ok": True, "changed": True, "how": "already"}
    _episode_changing.add(tv.id)
    try:
        how = await _steps(hub, tv, direction, fallback)
    finally:
        _episode_changing.discard(tv.id)
    if how:
        _episode_changed[tv.id] = time.time()
    log.info("%s put the %s episode on %s: %s", actor or "someone", direction, tv.name, how or "it did not change")
    return {"ok": True, "changed": how is not None, "how": how}


async def _steps(hub: Hub, tv: Appliance, direction: str, fallback: Callable[[], Awaitable[Any]] | None) -> str | None:
    how = await (_next_episode if direction == "next" else _previous_episode)(hub, tv)
    if how is None and direction == "next" and fallback is not None:
        await fallback()
        how = "page"
    return how


# Where an LG can send its sound, by webOS's names: its own speakers, what is on its HDMI eARC (a soundbar,
# an amplifier) and Bluetooth (the headphones it was last paired with).
SOUND_OUTPUTS = ("tv_speaker", "external_arc", "bt_soundbar")
SOUND_WAIT_SECONDS = 8.0  # Bluetooth headphones take a few seconds to join


async def sound_output(hub: Hub, tv: Appliance, output: str, actor: str = "") -> dict[str, Any]:
    """Send the TV's sound to `output` (one of SOUND_OUTPUTS); `took` says whether the TV reports it there."""
    if output not in SOUND_OUTPUTS:
        raise TvError(f"unknown sound output {output!r}")
    media = tv.roles["media"]
    state = hub.states.get(media) or {}
    if "sound_output" not in (state.get("a") or {}):
        raise TvError(f"{tv.name} does not say where its sound goes")
    if state.get("s") not in TV_ON_STATES:
        raise TvError(f"{tv.name} is off")

    def there(_state: Any, attributes: dict[str, Any]) -> bool:
        return attributes.get("sound_output") == output

    took = False
    for _ in range(1 if output == "bt_soundbar" else 2):
        if (hub.states.get(media) or {}).get("s") not in TV_ON_STATES:
            break
        await hub.call_service("webostv", "select_sound_output", {"entity_id": [media]}, {"sound_output": output})
        if await _wait(hub, media, there, SOUND_WAIT_SECONDS):
            # ARC can reclaim the output immediately after webOS reports the requested speaker.
            await asyncio.sleep(0.6)
            if there(None, (hub.states.get(media) or {}).get("a", {})):
                took = True
                break
    now = ((hub.states.get(media) or {}).get("a") or {}).get("sound_output")
    stayed = "" if took else f" (it stayed on {now})"
    log.info("%s sent the sound of %s to %s%s", actor or "someone", tv.name, output, stayed)
    return {"ok": True, "sound_output": now, "took": took}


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
        release_source(self.hub, tv.roles["media"])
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
