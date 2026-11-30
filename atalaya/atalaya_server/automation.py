"""Automations and scripts written by the assistant: what they may do, and how they read.

A generated automation is saved into Home Assistant with the Supervisor's
administrator token, so it must not be a way around policy.py. Every action it
contains is checked against the same list the dashboard has, plus notifications;
locks, alarm panels, shell commands and Home Assistant's own administration stay
out. Triggers and conditions only read the house, so they are free.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from typing import Any

from .appliances import PLATFORMS
from .policy import ALLOWED_SERVICES, APPLIANCE_ONLY

MAX_CONFIG_BYTES = 32 * 1024
MAX_DEPTH = 12
MODES = frozenset({"single", "restart", "queued", "parallel"})

# Actions that do not touch a device. Home Assistant spells calls `action:` (since
# 2024.8) or `service:`; everything else here is flow control.
_FLOW_KEYS = frozenset(
    {
        "delay",
        "wait_template",
        "wait_for_trigger",
        "choose",
        "if",
        "repeat",
        "parallel",
        "sequence",
        "condition",
        "variables",
        "stop",
        "enabled",
        "continue_on_error",
    }
)
_NOTIFY = re.compile(r"^notify\.[a-z0-9_]+$")
_EXTRA_SERVICES = {"persistent_notification.create", "persistent_notification.dismiss", "tts.speak"}
_FORBIDDEN_KEYS = frozenset({"event", "device_id", "domain"})  # firing events and device actions bypass the list
_ENTITY_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")


class ConfigError(ValueError):
    """The generated configuration is not something Atalaya will save."""


def _service_allowed(name: str) -> bool:
    if name in _EXTRA_SERVICES or _NOTIFY.match(name):
        return True
    domain, _, service = name.partition(".")
    return service in ALLOWED_SERVICES.get(domain, ())


def _targets(step: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for holder in (step.get("target") or {}, step.get("data") or {}, step):
        if not isinstance(holder, dict):
            continue
        value = holder.get("entity_id")
        if isinstance(value, str):
            found += [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            found += [str(part) for part in value]
    return found


def _check_actions(
    actions: Any, entities: dict[str, dict[str, Any]], warnings: list[str], depth: int = 0, where: str = "actions"
) -> None:
    if depth > MAX_DEPTH:
        raise ConfigError("the actions are nested too deeply")
    if isinstance(actions, dict):
        actions = [actions]
    if not isinstance(actions, list):
        raise ConfigError(f"{where} must be a list")
    for index, step in enumerate(actions):
        place = f"{where}[{index}]"
        if not isinstance(step, dict):
            raise ConfigError(f"{place} must be an object")
        if "device_id" in step and "condition" not in step:
            raise ConfigError(f"{place}: device actions are not allowed, call a service on an entity instead")
        if set(step) & (_FORBIDDEN_KEYS - {"device_id"}) and "condition" not in step:
            raise ConfigError(f"{place}: firing events and device actions are not allowed")
        call = step.get("action") or step.get("service")
        if call is not None:
            if not isinstance(call, str) or "{{" in call:
                raise ConfigError(f"{place}: the service must be written out, not templated")
            if not _service_allowed(call):
                raise ConfigError(f"{place}: {call} is not something Atalaya lets automations do")
            domain = call.split(".", 1)[0]
            known_notify = any(name.startswith("notify.") for name in entities)
            if domain == "notify" and known_notify and call not in entities and call != "notify.send_message":
                warnings.append(f"{place}: {call} does not exist in this house")
            targets = _targets(step)
            if domain != "notify" and not targets and not (step.get("target") or {}).get("area_id"):
                warnings.append(f"{place}: {call} has no target")
            for entity_id in targets:
                if "{{" in entity_id:
                    raise ConfigError(f"{place}: targets must be written out, not templated")
                if not _ENTITY_ID.match(entity_id):
                    raise ConfigError(f"{place}: {entity_id!r} is not an entity id")
                if entity_id not in entities and not entity_id.startswith(("notify.", "tts.")):
                    warnings.append(f"{place}: {entity_id} does not exist in this house")
                if domain in APPLIANCE_ONLY and (entities.get(entity_id) or {}).get("platform") not in PLATFORMS:
                    raise ConfigError(f"{place}: {entity_id} is not an appliance's control")
                if domain not in ("notify", "tts", "persistent_notification") and entity_id.split(".", 1)[0] != domain:
                    raise ConfigError(f"{place}: {call} cannot act on {entity_id}")
        # Walk into the nested sequences of choose/if/repeat/parallel.
        for key in ("sequence", "then", "else", "default", "parallel"):
            if key in step:
                _check_actions(step[key], entities, warnings, depth + 1, f"{place}.{key}")
        if isinstance(step.get("repeat"), dict) and "sequence" in step["repeat"]:
            _check_actions(step["repeat"]["sequence"], entities, warnings, depth + 1, f"{place}.repeat")
        if isinstance(step.get("choose"), list):
            for option_index, option in enumerate(step["choose"]):
                if isinstance(option, dict) and "sequence" in option:
                    _check_actions(option["sequence"], entities, warnings, depth + 1, f"{place}.choose[{option_index}]")
        if call is None and not set(step) & _FLOW_KEYS:
            raise ConfigError(f"{place}: unknown kind of step ({', '.join(sorted(step)) or 'empty'})")


def _size_check(config: Any) -> None:
    if len(json.dumps(config, default=str)) > MAX_CONFIG_BYTES:
        raise ConfigError("the configuration is too large")


def _as_list(config: dict[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        if key in config:
            value = config[key]
            return value if isinstance(value, list) else [value]
    return []


def validate_automation(config: Any, entities: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """Check an automation and return it in Home Assistant's current spelling, with warnings."""
    if not isinstance(config, dict):
        raise ConfigError("an automation is an object")
    _size_check(config)
    alias = config.get("alias")
    if not isinstance(alias, str) or not alias.strip():
        raise ConfigError("the automation needs an alias (its name)")
    triggers = _as_list(config, "triggers", "trigger")
    actions = _as_list(config, "actions", "action")
    if not triggers:
        raise ConfigError("the automation needs at least one trigger")
    if not actions:
        raise ConfigError("the automation needs at least one action")
    for trigger in triggers:
        if not isinstance(trigger, dict) or not (trigger.get("trigger") or trigger.get("platform")):
            raise ConfigError("every trigger needs its kind, e.g. trigger: state")
        if (trigger.get("trigger") or trigger.get("platform")) in ("device", "webhook"):
            raise ConfigError("device and webhook triggers are not allowed")
    warnings: list[str] = []
    _check_actions(actions, entities, warnings)
    mode = config.get("mode", "single")
    if mode not in MODES:
        raise ConfigError(f"mode must be one of {', '.join(sorted(MODES))}")
    normalized: dict[str, Any] = {
        "id": str(config.get("id") or int(time.time() * 1000)),
        "alias": alias.strip(),
        "description": str(config.get("description") or "Creada con el asistente de Atalaya"),
        "triggers": triggers,
        "conditions": _as_list(config, "conditions", "condition"),
        "actions": actions,
        "mode": mode,
    }
    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", normalized["id"]):
        raise ConfigError("the automation id may only have letters, digits, - and _")
    return normalized, warnings


def validate_script(config: Any, entities: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], list[str]]:
    """Check a script and return (object id, config, warnings)."""
    if not isinstance(config, dict):
        raise ConfigError("a script is an object")
    _size_check(config)
    alias = config.get("alias")
    if not isinstance(alias, str) or not alias.strip():
        raise ConfigError("the script needs an alias (its name)")
    sequence = _as_list(config, "sequence")
    if not sequence:
        raise ConfigError("the script needs a sequence of actions")
    warnings: list[str] = []
    _check_actions(sequence, entities, warnings, where="sequence")
    object_id = str(config.get("id") or slugify(alias))
    if not re.match(r"^[a-z0-9_]{1,64}$", object_id):
        raise ConfigError("the script id may only have lowercase letters, digits and _")
    mode = config.get("mode", "single")
    if mode not in MODES:
        raise ConfigError(f"mode must be one of {', '.join(sorted(MODES))}")
    normalized: dict[str, Any] = {
        "alias": alias.strip(),
        "description": str(config.get("description") or "Creado con el asistente de Atalaya"),
        "sequence": sequence,
        "mode": mode,
    }
    for key in ("icon", "fields"):
        if key in config:
            normalized[key] = config[key]
    return object_id, normalized, warnings


def slugify(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:64] or "script"


# ---- YAML, for people to read ------------------------------------------------

_PLAIN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_ .,/()áéíóúñÁÉÍÓÚÑüÜ-]*$")
_RESERVED = frozenset({"yes", "no", "on", "off", "true", "false", "null", "~", "y", "n"})


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    text = str(value)
    if (
        _PLAIN.match(text)
        and text.lower() not in _RESERVED
        and not text.endswith(" ")
        and not re.match(r"^[\d.:-]+$", text)
    ):
        return text
    return json.dumps(text, ensure_ascii=False)


def to_yaml(value: Any, indent: int = 0) -> str:
    """A small YAML writer for configs made of objects, lists and scalars (what Home Assistant stores)."""
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            return pad + "{}"
        lines = []
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}{_scalar(key)}:")
                lines.append(to_yaml(item, indent + 1))
            else:
                lines.append(f"{pad}{_scalar(key)}: {_inline(item)}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return pad + "[]"
        lines = []
        for item in value:
            if isinstance(item, (dict, list)) and item:
                body = to_yaml(item, indent + 1).lstrip()
                lines.append(f"{pad}- {body}")
            else:
                lines.append(f"{pad}- {_inline(item)}")
        return "\n".join(lines)
    return pad + _scalar(value)


def _inline(value: Any) -> str:
    if isinstance(value, dict):
        return "{}"
    if isinstance(value, list):
        return "[]"
    return _scalar(value)
