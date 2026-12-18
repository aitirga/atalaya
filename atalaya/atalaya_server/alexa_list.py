"""What is said to Alexa ends up on Atalaya's shopping list.

"Alexa, añade leche a la lista de la compra" puts the item on Amazon's own list, which Home Assistant's
Alexa Devices integration shows as a todo entity (todo.<account>_shopping_list). Atalaya keeps the house's
list itself (shopping.py), so it empties Amazon's into it: every item gets the same reading as one said to
Siri (quantity, aisle, a product seen before), lands on the list as added by Alexa, and is then removed
from Amazon's list, so Amazon's stays empty and nothing is added twice.

Nothing to set up: every Alexa shopping list Home Assistant knows is followed. The entity's state is the
number of items still to buy, so Home Assistant is only asked for the items when there are some.

And the other way: as Amazon's list is always empty, Alexa could not say what is on the list. Atalaya writes
the house's list into Home Assistant as `sensor.atalaya_lista_compra` (state: how many, `productos`: which), and
a Home Assistant script («Leer la compra», exposed to Alexa) reads it out on the Echo.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from .hub import Hub, HubError, log
from .shopping import Shopping, ShoppingError

POLL_SECONDS = 15.0
_EMPTY = {"0", "", "unknown", "unavailable", "None"}


def alexa_lists(entities: dict[str, dict[str, Any]]) -> list[str]:
    """The shopping lists of the Amazon accounts in Home Assistant (not their to-do lists)."""
    return sorted(
        entity_id
        for entity_id, info in entities.items()
        if entity_id.startswith("todo.")
        and entity_id.endswith("_shopping_list")
        and info.get("platform") == "alexa_devices"
    )


class AlexaInbox:
    def __init__(self, hub: Hub, shopping: Shopping, lang: Callable[[], str]) -> None:
        self.hub = hub
        self.shopping = shopping
        self.lang = lang

    async def run(self) -> None:
        while True:
            try:
                await self.sweep()
            except (HubError, ShoppingError) as error:
                log.warning("could not bring Alexa's shopping list over: %s", error)
            except Exception:  # noqa: BLE001 - the loop must outlive one bad answer
                log.exception("Alexa's shopping list failed")
            await asyncio.sleep(POLL_SECONDS)

    async def sweep(self) -> list[dict[str, Any]]:
        """Move whatever is on Alexa's lists to the house's list; returns the items added."""
        added: list[dict[str, Any]] = []
        failure: HubError | ShoppingError | None = None
        for entity_id in alexa_lists(self.hub.entities):
            if str((self.hub.states.get(entity_id) or {}).get("s")) in _EMPTY:
                continue
            try:
                for item in await self._items(entity_id):
                    summary = item.get("summary")
                    if not isinstance(summary, str) or not (text := summary.strip()):
                        continue
                    moved = await self._add(text)
                    if not moved:
                        continue
                    added += moved
                    # A retry after a failed removal merges with the same product on our list.
                    await self.hub.call_service(
                        "todo", "remove_item", {"entity_id": [entity_id]}, {"item": item.get("uid") or text}
                    )
            except (HubError, ShoppingError) as error:
                failure = error  # keep importing the other accounts before reporting the failure
        if failure is not None:
            raise failure
        return added

    async def _items(self, entity_id: str) -> list[dict[str, Any]]:
        answer = await self.hub.ask(
            "call_service",
            domain="todo",
            service="get_items",
            target={"entity_id": entity_id},
            service_data={"status": ["needs_action"]},
            return_response=True,
        )
        response = (answer or {}).get("response") or {}
        items = (response.get(entity_id) or {}).get("items") or []
        return [i for i in items if isinstance(i, dict) and i.get("status", "needs_action") == "needs_action"]

    async def _add(self, text: str) -> list[dict[str, Any]]:
        try:
            reading = await self.shopping.interpret(text, self.lang())
        except ShoppingError:
            reading = {"action": "add", "items": []}
        # Alexa only puts things on a list: whatever the reading thinks the words ask for, they are items.
        entries = reading["items"] if reading.get("action") == "add" and reading.get("items") else [{"name": text}]
        added = self.shopping.add(entries, "alexa", "Alexa")
        log.info("Imported %d shopping items from Alexa", len(added))
        return added


# -- the other way: the house's list, readable by Home Assistant (and Alexa, through a script) ------------

LIST_ENTITY = "sensor.atalaya_lista_compra"
REWRITE_EVERY = 10 * 60.0  # written entities live until Home Assistant restarts (see export.py)


def list_state(shopping: Shopping) -> tuple[str, dict[str, Any]]:
    """`sensor.atalaya_lista_compra`: how many things are still to buy, and which (`productos`, as said aloud)."""
    pending = shopping.pending()
    spoken = [f"{item['name']} ({item['quantity']})" if item.get("quantity") else str(item["name"]) for item in pending]
    return str(len(pending)), {
        "friendly_name": "Atalaya · lista de la compra",
        "icon": "mdi:cart-outline",
        "productos": spoken,
    }


class ListMirror:
    """Keeps `sensor.atalaya_lista_compra` up to date: on every change, and every few minutes anyway."""

    def __init__(self, hub: Hub, shopping: Shopping) -> None:
        self.hub = hub
        self.shopping = shopping
        self.changed = asyncio.Event()
        self.changed.set()  # written once at start
        self._warned = False

    def poke(self) -> None:
        self.changed.set()

    async def run(self) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.changed.wait(), REWRITE_EVERY)
            self.changed.clear()
            await self.write()

    async def write(self) -> bool:
        state, attributes = list_state(self.shopping)
        try:
            await self.hub.write_state(LIST_ENTITY, state, attributes)
        except HubError as error:
            if not self._warned:  # once: a house without the REST API would say it every ten minutes
                log.warning("could not write %s: %s", LIST_ENTITY, error)
                self._warned = True
            return False
        self._warned = False
        return True
