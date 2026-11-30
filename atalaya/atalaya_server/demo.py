"""An invented house, so the dashboard runs with no Home Assistant at all."""

from __future__ import annotations

import asyncio
import math
import random
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from .hub import Hub, HubError

_SUPPORTED_COLOR = ["color_temp", "hs"]

# (area id, name, lights [(slug, name, on, brightness, kelvin, rgb)], base temperature or None)
_ROOMS: list[tuple[str, str, list[tuple[str, str, bool, int, int, tuple[int, int, int] | None]], float | None]] = [
    (
        "salon",
        "Salón",
        [
            ("sofa", "Sofá", True, 180, 2700, None),
            ("mesa", "Mesa", True, 230, 3000, None),
            ("lectura", "Lectura", False, 255, 4000, None),
            ("ambiente", "Ambiente", True, 120, 2700, (255, 120, 60)),
        ],
        22.4,
    ),
    (
        "cocina",
        "Cocina",
        [("techo", "Techo", True, 255, 4000, None), ("encimera", "Encimera", False, 200, 3500, None)],
        21.8,
    ),
    (
        "dormitorio",
        "Dormitorio",
        [("cama", "Cama", False, 90, 2200, None), ("armario", "Armario", False, 255, 3500, None)],
        20.6,
    ),
    (
        "estudio",
        "Estudio",
        [
            ("escritorio", "Escritorio", True, 210, 4500, None),
            ("estanteria", "Estantería", False, 140, 2700, (80, 140, 255)),
        ],
        21.3,
    ),
    ("terraza", "Terraza", [("farol", "Farol", False, 160, 2700, None)], None),
]

_AUTOMATIONS = [
    ("casa_llegar", "Casa · llegar", 3.2),
    ("casa_salir", "Casa · salir (nadie en casa)", 9.5),
    ("clima_controlador", "Clima · controlador", 0.4),
    ("clima_noche", "Clima · noche y mañana", 14.0),
    ("clima_ventilar", "Clima · aviso para ventilar", 30.0),
    ("luces_tono_calido", "Luces · tono cálido según la hora", 1.1),
    ("persiana_sol", "Persiana · protección solar", 6.0),
]

_INSTALLED = [
    ("lifx", "LIFX", "local_polling", 11, 66, "Salón"),
    ("matter", "Matter", "local_push", 2, 14, "Matter"),
    ("mqtt", "MQTT", "local_push", 6, 48, "Mosquitto broker"),
    ("met", "Meteorologisk institutt (Met.no)", "cloud_polling", 1, 1, "Casa"),
    ("mobile_app", "Mobile App", "local_push", 2, 30, "Teléfono"),
    ("homekit", "HomeKit Bridge", "local_push", 1, 0, "Bridge"),
    ("marketplace", "Marketplace", "cloud_polling", 0, 3, ""),
    ("radio_browser", "Radio Browser", "cloud_polling", 0, 0, "Radio Browser"),
    ("sun", "Sun", "calculated", 1, 8, "Sun"),
    ("backup", "Backup", "calculated", 1, 4, "Backup"),
]

_DISCOVERED = [
    ("apple_tv", "Apple TV", "local_push", "Salón"),
    ("cast", "Google Cast", "local_polling", ""),
    ("ipp", "Internet Printing Protocol (IPP)", "local_polling", "Impresora"),
    ("home_connect", "Home Connect", "cloud_push", ""),
]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sun_now() -> tuple[str, float]:
    """Where the demo sun is: a plain sine over the local day, highest at half past one."""
    local = time.localtime()
    hours = local.tm_hour + local.tm_min / 60
    elevation = round(48 * math.sin((hours - 7.5) / 24 * 2 * math.pi), 1)
    return ("above_horizon" if elevation > 0 else "below_horizon", elevation)


class DemoHub(Hub):
    mode = "demo"

    def __init__(self) -> None:
        super().__init__()
        self._random = random.Random(7)
        self._base_temperature: dict[str, float] = {}
        self._light_memory: dict[str, dict[str, Any]] = {}
        self._build()

    # -- the house ---------------------------------------------------------

    def _put(self, entity_id: str, state: str, name: str, area: str | None = None, **attributes: Any) -> None:
        category = attributes.pop("_category", None)
        self.entities[entity_id] = {
            "area": area,
            "name": name,
            "device": name,
            "hidden": False,
            "category": category,
            "platform": "demo",
        }
        self.states[entity_id] = {"s": state, "a": {"friendly_name": name, **attributes}, "lc": _now()}

    def _build(self) -> None:
        self.connected = True
        self.home = {
            "name": "Casa Demo",
            "version": "2026.11.3",
            "time_zone": "Europe/Madrid",
            "language": "es",
            "temperature_unit": "°C",
            "url": None,
        }
        self.floors = [{"id": "principal", "name": "Planta principal", "level": 0}]
        self.areas = [{"id": area, "name": name, "floor": "principal"} for area, name, _, _ in _ROOMS]

        for area, room, lights, temperature in _ROOMS:
            for slug, name, on, brightness, kelvin, rgb in lights:
                attributes: dict[str, Any] = {
                    "supported_color_modes": _SUPPORTED_COLOR,
                    "min_color_temp_kelvin": 1500,
                    "max_color_temp_kelvin": 9000,
                    "brightness": brightness if on else None,
                    "color_temp_kelvin": None if rgb or not on else kelvin,
                    "rgb_color": list(rgb) if rgb and on else None,
                    "color_mode": ("hs" if rgb else "color_temp") if on else None,
                }
                self._put(f"light.{area}_{slug}", "on" if on else "off", name, area, **attributes)
                self._light_memory[f"light.{area}_{slug}"] = {
                    "brightness": brightness,
                    "kelvin": kelvin,
                    "rgb": list(rgb) if rgb else None,
                }
            if temperature is None:
                continue
            self._base_temperature[area] = temperature
            self._put(
                f"sensor.{area}_temperatura",
                f"{temperature:.1f}",
                f"{room} temperatura",
                area,
                device_class="temperature",
                unit_of_measurement="°C",
                state_class="measurement",
            )
            self._put(
                f"sensor.{area}_humedad",
                str(self._random.randint(44, 58)),
                f"{room} humedad",
                area,
                device_class="humidity",
                unit_of_measurement="%",
                state_class="measurement",
            )

        for area, name, mode, setpoint in (
            ("salon", "Aire Salón", "heat", 22.0),
            ("dormitorio", "Aire Dormitorio", "off", 21.0),
            ("estudio", "Aire Estudio", "off", 21.5),
        ):
            self._put(
                f"climate.aire_{area}",
                mode,
                name,
                area,
                hvac_modes=["off", "auto", "cool", "dry", "heat", "fan_only"],
                fan_modes=["auto", "low", "medium", "high"],
                fan_mode="auto",
                current_temperature=self._base_temperature[area],
                temperature=setpoint,
                min_temp=16,
                max_temp=30,
                target_temp_step=0.5,
                hvac_action="heating" if mode == "heat" else "off",
            )
        self._put(
            "cover.salon_persiana",
            "open",
            "Persiana",
            "salon",
            current_position=65,
            supported_features=15,
            device_class="shade",
        )
        self._put("switch.terraza_riego", "off", "Riego", "terraza", device_class="switch")
        self._put("switch.cocina_cafetera", "on", "Cafetera", "cocina", device_class="outlet")
        self._put(
            "sensor.salon_persiana_bateria",
            "17",
            "Persiana batería",
            "salon",
            device_class="battery",
            unit_of_measurement="%",
            _category="diagnostic",
        )
        self._put(
            "sensor.terraza_sensor_bateria",
            "84",
            "Sensor terraza batería",
            "terraza",
            device_class="battery",
            unit_of_measurement="%",
            _category="diagnostic",
        )
        self._put("binary_sensor.terraza_puerta", "unavailable", "Puerta terraza", "terraza", device_class="door")

        self._put("person.ana", "home", "Ana")
        self._put("person.leo", "not_home", "Leo")
        # Whoever opens the demo is Ana, and the house is hers: she sees Leo too.
        self.unrecognised_person = "person.ana"
        self.sees_everyone = {"person.ana"}
        self._put(
            "weather.casa",
            "partlycloudy",
            "Casa",
            temperature=11.4,
            temperature_unit="°C",
            humidity=63,
            wind_speed=9.0,
            wind_speed_unit="km/h",
        )
        sun, elevation = _sun_now()
        self._put("sun.sun", sun, "Sun", elevation=elevation)
        self._put("script.buenas_noches", "off", "Buenas noches")
        self._put("script.modo_cine", "off", "Modo cine")
        self._put("scene.cena", "unknown", "Cena")
        self._put("input_select.clima_modo", "Auto", "Clima · modo", options=["Auto", "Eco", "Fuera", "Manual"])
        for slug, name, hours_ago in _AUTOMATIONS:
            triggered = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
            self._put(f"automation.{slug}", "on", name, last_triggered=triggered, mode="single")
        self._put(
            "update.home_assistant_operating_system",
            "on",
            "Home Assistant Operating System",
            installed_version="18.4",
            latest_version="18.5",
            title="Home Assistant Operating System",
            _category="config",
        )
        self._put(
            "update.home_assistant_core",
            "off",
            "Home Assistant Core",
            installed_version="2026.11.3",
            latest_version="2026.11.3",
            title="Home Assistant Core",
            _category="config",
        )

        today = datetime.now(UTC).replace(hour=11, minute=0, second=0, microsecond=0)
        conditions = ["partlycloudy", "sunny", "sunny", "rainy", "cloudy", "sunny"]
        self.weather = {
            "entity_id": "weather.casa",
            "daily": [
                {
                    "datetime": (today + timedelta(days=i)).isoformat(),
                    "condition": condition,
                    "high": 15 + (i * 3) % 5,
                    "low": 6 + (i * 2) % 4,
                    "precipitation": 4.2 if condition == "rainy" else 0,
                }
                for i, condition in enumerate(conditions)
            ],
        }

    # -- life --------------------------------------------------------------

    async def run(self) -> None:
        while True:
            await asyncio.sleep(6)
            area = self._random.choice(list(self._base_temperature))
            drift = self._base_temperature[area] + 0.6 * math.sin(time.time() / 900) + self._random.uniform(-0.15, 0.15)
            self._update(f"sensor.{area}_temperatura", f"{drift:.1f}")
            if f"climate.aire_{area}" in self.states:
                self._update(f"climate.aire_{area}", None, current_temperature=round(drift * 2) / 2)

    def _update(self, entity_id: str, state: str | None, **attributes: Any) -> None:
        current = self.states.get(entity_id)
        if current is None:
            return
        new_state = current["s"] if state is None else state
        self.set_state(
            entity_id,
            {
                "s": new_state,
                "a": {**current["a"], **attributes},
                "lc": _now() if new_state != current["s"] else current["lc"],
            },
        )

    def _targets(self, domain: str, target: dict[str, list[str]]) -> list[str]:
        found = [e for e in target.get("entity_id", []) if e in self.states]
        areas = set(target.get("area_id", []))
        found += [e for e, entry in self.entities.items() if entry["area"] in areas and e.startswith(f"{domain}.")]
        return list(dict.fromkeys(found))

    # -- requests from browsers -------------------------------------------

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        entity_ids = self._targets(domain, target)
        if not entity_ids:
            raise HubError("no such entity")
        handler = getattr(self, f"_call_{domain}", self._call_onoff)
        for entity_id in entity_ids:
            handler(entity_id, service, data)

    def _call_onoff(self, entity_id: str, service: str, _data: dict[str, Any]) -> None:
        is_on = self.states[entity_id]["s"] == "on"
        want = {"turn_on": True, "turn_off": False}.get(service, not is_on)
        self._update(entity_id, "on" if want else "off")

    def _call_light(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        current = self.states[entity_id]
        last = self._light_memory[entity_id]
        want = {"turn_on": True, "turn_off": False}.get(service, current["s"] != "on")
        if "brightness_pct" in data:
            last["brightness"] = max(1, round(float(data["brightness_pct"]) * 255 / 100))
        if "color_temp_kelvin" in data:
            last["kelvin"], last["rgb"] = int(data["color_temp_kelvin"]), None
        if "rgb_color" in data:
            last["rgb"] = [int(c) for c in data["rgb_color"]]
        self._update(
            entity_id,
            "on" if want else "off",
            brightness=last["brightness"] if want else None,
            color_temp_kelvin=last["kelvin"] if want and not last["rgb"] else None,
            rgb_color=last["rgb"] if want else None,
            color_mode=("hs" if last["rgb"] else "color_temp") if want else None,
        )

    def _call_climate(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        current = self.states[entity_id]
        mode, attributes = current["s"], {}
        if service == "set_temperature" and "temperature" in data:
            attributes["temperature"] = float(data["temperature"])
        elif service == "set_hvac_mode":
            mode = str(data.get("hvac_mode", mode))
        elif service == "set_fan_mode":
            attributes["fan_mode"] = str(data.get("fan_mode"))
        elif service == "turn_off":
            mode = "off"
        elif service == "turn_on":
            mode = "auto"
        action = {"heat": "heating", "cool": "cooling", "dry": "drying", "fan_only": "fan", "auto": "idle"}
        self._update(entity_id, mode, hvac_action=action.get(mode, "off"), **attributes)

    def _call_cover(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        position = self.states[entity_id]["a"].get("current_position", 0)
        if service == "open_cover":
            position = 100
        elif service == "close_cover":
            position = 0
        elif service == "set_cover_position":
            position = max(0, min(100, int(data.get("position", position))))
        self._update(entity_id, "open" if position > 0 else "closed", current_position=position)

    def _call_script(self, entity_id: str, _service: str, _data: dict[str, Any]) -> None:
        if entity_id == "script.buenas_noches":
            for light in [e for e in self.states if e.startswith("light.")]:
                self._call_light(light, "turn_off", {})
        self._update(entity_id, "off", last_triggered=_now())

    def _call_scene(self, entity_id: str, _service: str, _data: dict[str, Any]) -> None:
        self._update(entity_id, _now())

    def _call_automation(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        if service == "trigger":
            self._update(entity_id, None, last_triggered=_now())
        else:
            self._call_onoff(entity_id, service, data)

    def _call_input_select(self, entity_id: str, _service: str, data: dict[str, Any]) -> None:
        if data.get("option") in self.states[entity_id]["a"].get("options", []):
            self._update(entity_id, str(data["option"]))

    async def history(self, entity_ids: list[str], hours: int) -> dict[str, list[list[float]]]:
        end = time.time()
        start = end - hours * 3600
        result: dict[str, list[list[float]]] = {}
        for entity_id in entity_ids:
            try:
                base = float(self.states[entity_id]["s"])
            except (KeyError, ValueError):
                result[entity_id] = []
                continue
            seed = sum(map(ord, entity_id))
            humidity = entity_id.endswith("_humedad")
            series = []
            for i in range(72):
                when = start + (i + 0.5) * (end - start) / 72
                daily = math.sin((when % 86400) / 86400 * 2 * math.pi - 2.4 + seed % 5 / 4)
                wobble = math.sin(i / 3 + seed) * 0.15
                value = base + (daily * (-4 if humidity else 1.3)) + wobble * (3 if humidity else 1)
                series.append([round(when), round(value, 1)])
            series[-1][1] = base
            result[entity_id] = series
        return result

    async def integrations(self) -> dict[str, Any]:
        def described(domain: str, name: str, iot_class: str) -> dict[str, Any]:
            return {
                "domain": domain,
                "name": name,
                "iot_class": iot_class,
                "type": "hub",
                "built_in": True,
                "docs": f"https://www.home-assistant.io/integrations/{domain}",
            }

        return {
            "installed": [
                {
                    **described(d, n, c),
                    "title": title,
                    "state": "loaded",
                    "disabled": False,
                    "devices": devices,
                    "entities": entities,
                }
                for d, n, c, devices, entities, title in _INSTALLED
            ],
            "discovered": [
                {**described(d, n, c), "title": title, "source": "zeroconf"} for d, n, c, title in _DISCOVERED
            ],
        }
