"""What the assistant wrote: the automations and scripts saved from its drafts, and whose they are.

Home Assistant does not record who made an automation, so Atalaya keeps its own
list: one entry for each draft saved from the page or through MCP, with the
person the device belonged to. The page shows them as a group of their own,
lets anybody hand one to somebody else, and deletes them.

Only what is on this list can be deleted from Atalaya: the automations written
by hand in Home Assistant are not its to remove.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("atalaya")

KINDS = ("automation", "script")
MAX_ITEMS = 500
GRACE_SECONDS = 3600  # Home Assistant takes a moment to show what was just saved: do not forget it meanwhile


class CreationError(ValueError):
    pass


@dataclass
class Creations:
    path: Path | None
    items: list[dict[str, Any]] = field(default_factory=list)  # {kind, id, alias, description, person, at}
    on_change: Callable[[], None] | None = None

    def __post_init__(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("creations: could not read %s: %s", self.path, error)
            return
        self.items = [
            item
            for item in data.get("items") or []
            if isinstance(item, dict) and item.get("kind") in KINDS and item.get("id")
        ]

    def _changed(self) -> None:
        if self.path is not None:
            temporary = self.path.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps({"items": self.items}, indent=1, ensure_ascii=False))
                os.replace(temporary, self.path)
            except OSError as error:
                log.warning("creations: could not write %s: %s", self.path, error)
        if self.on_change is not None:
            self.on_change()

    def find(self, kind: str, object_id: str) -> dict[str, Any] | None:
        return next((item for item in self.items if item["kind"] == kind and item["id"] == object_id), None)

    def need(self, kind: str, object_id: str) -> dict[str, Any]:
        item = self.find(kind, object_id)
        if item is None:
            raise CreationError("the assistant did not make that one")
        return item

    def record(
        self, kind: str, object_id: str, alias: str, description: str, person: str | None, now: float | None = None
    ) -> dict[str, Any]:
        """Note a saved draft. Saving over one keeps its day and its person, unless it had nobody."""
        item = self.find(kind, object_id)
        if item is None:
            item = {"kind": kind, "id": object_id, "person": person, "at": int(now if now is not None else time.time())}
            self.items.append(item)
            del self.items[:-MAX_ITEMS]
        elif item.get("person") is None:
            item["person"] = person
        item.update(alias=alias, description=description)
        self._changed()
        return item

    def assign(self, kind: str, object_id: str, person: str | None) -> dict[str, Any]:
        item = self.need(kind, object_id)
        item["person"] = person
        self._changed()
        return item

    def forget(self, kind: str, object_id: str) -> None:
        self.items.remove(self.need(kind, object_id))
        self._changed()

    def prune(self, states: Mapping[str, Mapping[str, Any]], now: float | None = None) -> None:
        """Drop what somebody has since deleted in Home Assistant."""
        present = existing(states)
        moment = now if now is not None else time.time()
        kept = [
            item
            for item in self.items
            if (item["kind"], item["id"]) in present or moment - item.get("at", 0) < GRACE_SECONDS
        ]
        if len(kept) != len(self.items):
            self.items = kept
            self._changed()

    def describe(self, states: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """The list for the page, and the people one of them can be given to (their names only)."""
        people = sorted(
            (
                {"id": entity_id, "name": (state.get("a") or {}).get("friendly_name") or entity_id[7:]}
                for entity_id, state in states.items()
                if entity_id.startswith("person.")
            ),
            key=lambda person: person["name"].lower(),
        )
        return {"items": self.items, "people": people}


def existing(states: Mapping[str, Mapping[str, Any]]) -> set[tuple[str, str]]:
    """The (kind, id) of every automation and script Home Assistant has now."""
    found: set[tuple[str, str]] = set()
    for entity_id, state in states.items():
        if entity_id.startswith("automation."):
            found.add(("automation", str((state.get("a") or {}).get("id"))))
        elif entity_id.startswith("script."):
            found.add(("script", entity_id[7:]))
    return found


def demo_creations() -> Creations:
    """Two of the demo house's automations, as if the assistant had written them."""
    now = int(time.time())
    return Creations(
        None,
        [
            {
                "kind": "automation",
                "id": "demo_luces_al_anochecer",
                "alias": "Luces · al anochecer",
                "description": "Enciende la lámpara del salón cuando se pone el sol y hay alguien en casa.",
                "person": "person.ana",
                "at": now - 3 * 86400,
            },
            {
                "kind": "automation",
                "id": "demo_lavadora_aviso",
                "alias": "Lavadora · aviso al terminar",
                "description": "Avisa al móvil de Leo cuando la lavadora termina.",
                "person": "person.leo",
                "at": now - 86400,
            },
        ],
    )
