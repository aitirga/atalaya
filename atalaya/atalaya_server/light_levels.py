"""The automatic lights' two settings: how warm their whites are and how bright they are.

They live in two Home Assistant helpers so that the house's automations («Luces · tono cálido según
la hora», «Salón · luz que sigue a las personas», «Entrada · movimiento», the holidays' simulation)
read the same values as Atalaya's own lamps (the dining table, the cinema mode, the automatic mode):

- Warmth (`input_number.luces_calidez`): kelvin added to every white of the hour, 2700 K by day,
  2400 K in the evening and 2200 K at night; below zero they are warmer, above it more neutral.
- Intensity (`input_number.luces_intensidad`): the living room's main light by day, 20-100 %
  (85 % by default); every other automatic level (the small hours, the night, the hallway, the table,
  the cinema mode) goes up and down with it, as it was written against the 75 % it had.

The living room's per-lamp presence ceilings (input_number.luces_presencia_*)
are applied by its Home Assistant automation. They do not scale other rooms.
Without the helpers (another house, the demo without them) the defaults hold.
"""

from __future__ import annotations

from typing import Any

WARMTH = "input_number.luces_calidez"
INTENSITY = "input_number.luces_intensidad"
DEFAULT_WARMTH = 0
DEFAULT_INTENSITY = 85
REFERENCE = 75  # the living room's light by day the levels in the code were written with
WARMTH_RANGE = (-500, 1000)
INTENSITY_RANGE = (20, 100)

# The whites of the hour, before the warmth: from 7 to 19 h, from 19 to 22 h, and at night.
DAY_WHITES = ((7, 19, 2700), (19, 22, 2400))
NIGHT_WHITE = 2200
WHITES = (2700, 2400, 2200)
DOWN = frozenset({"unavailable", "unknown", ""})


def _number(states: dict[str, Any], entity_id: str, default: float, bounds: tuple[float, float]) -> float:
    state = states.get(entity_id) or {}
    text = state.get("s")
    if text is None or str(text) in DOWN:
        return default
    try:
        value = float(text)
    except (TypeError, ValueError):
        return default
    low, high = bounds
    return min(high, max(low, value))


def warmth(states: dict[str, Any]) -> int:
    """Kelvin added to the hour's whites (0 without the helper)."""
    return round(_number(states, WARMTH, DEFAULT_WARMTH, WARMTH_RANGE))


def intensity(states: dict[str, Any]) -> float:
    """The automatic brightness as a factor of the levels written in the code (85/75 without the helper)."""
    return _number(states, INTENSITY, DEFAULT_INTENSITY, INTENSITY_RANGE) / REFERENCE


def white_for(hour: int, shift: int = 0) -> int:
    """The hour's warm white, moved by the warmth setting."""
    base = next((kelvin for start, end, kelvin in DAY_WHITES if start <= hour < end), NIGHT_WHITE)
    return base + shift


def whites(shift: int = 0) -> tuple[int, ...]:
    """Every white the automations put, with this warmth: another one is somebody's choice."""
    return tuple(kelvin + shift for kelvin in WHITES)


def scaled(percent: float, factor: float) -> int:
    """A brightness written in the code, at the intensity setting (1-100 %)."""
    return int(min(100, max(1, round(percent * factor))))
