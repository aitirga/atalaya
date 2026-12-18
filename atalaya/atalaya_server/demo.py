"""An invented house, so the dashboard runs with no Home Assistant at all."""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from .creations import demo_creations
from .demo_robot import SLUG as ROBOT_SLUG
from .demo_robot import DemoRobot
from .hub import Hub, HubError, buckets_for, notification, resample
from .oven import PROGRAMS as OVEN_PROGRAMS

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
    ("dreame_vacuum", "Dreame Vacuum", "cloud_polling", 1, 31, "MOVA P50 Ultra"),
]

_DISCOVERED = [
    ("apple_tv", "Apple TV", "local_push", "Salón"),
    ("cast", "Google Cast", "local_polling", ""),
    ("ipp", "Internet Printing Protocol (IPP)", "local_polling", "Impresora"),
    ("home_connect", "Home Connect", "cloud_push", ""),
]


_OVEN_PROGRAMS = [
    "cooking_oven_program_heating_mode_hot_air",
    "cooking_oven_program_heating_mode_top_bottom_heating",
    "cooking_oven_program_heating_mode_pizza_setting",
    "cooking_oven_program_heating_mode_hot_air_grilling",
    "cooking_oven_program_heating_mode_pre_heating",
]
_DISH_PROGRAMS = [
    "dishcare_dishwasher_program_eco_50",
    "dishcare_dishwasher_program_auto_2",
    "dishcare_dishwasher_program_intensiv_70",
    "dishcare_dishwasher_program_quick_45",
    "dishcare_dishwasher_program_glas_40",
    "dishcare_dishwasher_program_pre_rinse",
]
_PROGRAM_MINUTES = {"eco_50": 215, "auto_2": 140, "intensiv_70": 150, "quick_45": 45, "glas_40": 110, "pre_rinse": 15}

# How the demo appliances were used: (start hour, hours, every n days, running state, idle state).
_USAGE = {
    "sensor.horno_operation_state": (20.5, 0.8, 1, "run", "ready"),
    "sensor.placa_de_induccion_operation_state": (13.6, 0.6, 1, "run", "inactive"),
    "sensor.lavavajillas_operation_state": (22.0, 3.5, 1, "run", "ready"),
    "sensor.lavadora_current_status": (10.0, 1.6, 2, "running", "power_off"),
    "media_player.tv_salon": (21.0, 2.5, 1, "on", "off"),
    f"vacuum.{ROBOT_SLUG}": (10.5, 0.8, 2, "cleaning", "docked"),
}


def _ago(**delta: float) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


def _now() -> str:
    return datetime.now(UTC).isoformat()


# The apps on the demo Apple TV, as Home Assistant lists them (alphabetical, like the real one).
DEMO_TV_APPS = ["App Store", "Crunchyroll", "Disney+", "Music", "Netflix", "Prime Video", "Search", "TV", "YouTube"]
# The demo TV's inputs and their webOS apps. A real LG lists the Apple TV's input as «Apple OTT» only
# while it shows it («HDMI 2» otherwise); com.webos.app.hdmi2 opens it either way.
_DEMO_TV_INPUTS = {
    "HDMI 1": "com.webos.app.hdmi1",
    "Apple OTT": "com.webos.app.hdmi2",
    "HDMI 2": "com.webos.app.hdmi2",
    "PS5 Game Console": "com.webos.app.hdmi3",
    "Live TV": "com.webos.app.livetv",
}
_DEMO_TV_FEATURES = 24505  # an LG on its eARC: turn on and off, inputs, play, and the volume by steps


def _poster(title: str) -> bytes:
    """An invented cover for the demo's series: a dusk gradient and the title."""
    safe = "".join(c for c in title if c.isalnum() or c in " -·")[:28]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#0f2a44"/><stop offset=".55" stop-color="#3b5b8c"/>'
        '<stop offset="1" stop-color="#d9a066"/></linearGradient></defs>'
        '<rect width="600" height="600" fill="url(#g)"/>'
        '<circle cx="430" cy="190" r="90" fill="#f4d7a1" opacity=".55"/>'
        f'<text x="40" y="540" font-family="Georgia, serif" font-size="64" fill="#fff">{safe}</text>'
        "</svg>"
    ).encode()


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
        self._moving: dict[str, asyncio.Task[None]] = {}
        self._random = random.Random(7)
        self._base_temperature: dict[str, float] = {}
        self._light_memory: dict[str, dict[str, Any]] = {}
        self._configs: dict[str, dict[str, Any]] = {}
        self.played: list[tuple[str, str]] = []  # (speaker, media) of every announcement, for the tests
        self.typed: list[tuple[str, str]] = []  # (Apple TV, text) of everything typed on it, for the tests
        self.pressed: list[tuple[str, str]] = []  # (remote, key) of every key sent to the Apple TV, for the tests
        self.saved_speech: dict[str, str] = {}  # media id -> the speech it holds
        self.saved_audio: dict[str, bytes] = {}  # media id -> a recorded message
        self.robot = DemoRobot(self._put, self._update, self.states)
        self._build()

    # -- the house ---------------------------------------------------------

    def _put(self, entity_id: str, state: str, name: str, area: str | None = None, **attributes: Any) -> None:
        category = attributes.pop("_category", None)
        platform = attributes.pop("_platform", "demo")
        device = attributes.pop("_device", name)
        model = attributes.pop("_model", None)
        self.entities[entity_id] = {
            "area": area,
            "name": name,
            "device": device,
            "model": model,
            "hidden": False,
            "category": category,
            "platform": platform,
            "entry": None,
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
            "sun_at": {"latitude": 40.4, "longitude": -3.7},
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
            # What the unit draws and has used, as an air conditioner's integration reports it.
            self._put(
                f"sensor.aire_{area}_potencia",
                "640" if mode == "heat" else "0",
                f"{name} potencia",
                area,
                _device=name,
                device_class="power",
                unit_of_measurement="W",
                state_class="measurement",
            )
            self._put(
                f"sensor.aire_{area}_energia_total",
                str({"salon": 412.6, "dormitorio": 96.3, "estudio": 138.9}[area]),
                f"{name} energía total",
                area,
                _device=name,
                device_class="energy",
                unit_of_measurement="kWh",
                state_class="total_increasing",
            )
        # A boiler's thermostat (a tado° X over Matter): it says what it wants, never whether the boiler runs.
        self._put(
            "climate.calefaccion",
            "heat",
            "Calefacción",
            "salon",
            hvac_modes=["off", "heat"],
            current_temperature=self._base_temperature["salon"],
            temperature=21.0,
            min_temp=5,
            max_temp=30,
            supported_features=385,
        )
        for entity_id, name, state, kind, unit, state_class in (
            ("sensor.enchufe_estudio_potencia", "Enchufe Estudio potencia", "38", "power", "W", "measurement"),
            ("sensor.enchufe_estudio_energia", "Enchufe Estudio energía", "51.2", "energy", "kWh", "total_increasing"),
        ):
            self._put(
                entity_id,
                state,
                name,
                "estudio",
                _device="Enchufe Estudio",
                device_class=kind,
                unit_of_measurement=unit,
                state_class=state_class,
            )
        self._put(
            "cover.salon_persiana",
            "open",
            "Persiana Salón",
            "salon",
            current_position=65,
            supported_features=15,
            device_class="shade",
        )
        self._put(
            "cover.dormitorio_estor",
            "closed",
            "Estor del dormitorio, ventana grande",
            "dormitorio",
            current_position=0,
            supported_features=15,
            device_class="blind",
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

        # Ana is home: the router sees her phone. Leo is out: his phone's app placed him 12 km away
        # six minutes ago. A visitor's phone is on the Wi-Fi; Ana's watch is too, and is no phone.
        self._put("zone.home", "1", "Casa", latitude=40.4168, longitude=-3.7038, radius=100)
        self._put(
            "device_tracker.ana_iphone",
            "home",
            "iPhone de Ana",
            source_type="router",
            mac="ca:12:34:56:78:9a",
            host_name="iPhone",
            _platform="asuswrt",
        )
        self._put(
            "device_tracker.ana_app",
            "home",
            "Ana (app)",
            source_type="gps",
            latitude=40.4169,
            longitude=-3.7037,
            gps_accuracy=12,
            _platform="mobile_app",
        )
        self._put(
            "device_tracker.leo_app",
            "not_home",
            "Leo (app)",
            source_type="gps",
            latitude=40.5249,
            longitude=-3.7038,
            gps_accuracy=20,
            _platform="mobile_app",
        )
        self.states["device_tracker.leo_app"]["lu"] = _ago(minutes=6)
        self._put(
            "device_tracker.galaxy_s24",
            "home",
            "Galaxy-S24",
            source_type="router",
            mac="de:ad:be:ef:00:01",
            host_name="Galaxy-S24",
            _platform="asuswrt",
        )
        self._put(
            "device_tracker.watch",
            "home",
            "Watch",
            source_type="router",
            mac="f6:00:00:00:00:02",
            host_name="Watch",
            _platform="asuswrt",
        )
        self._put("person.ana", "home", "Ana", device_trackers=["device_tracker.ana_iphone", "device_tracker.ana_app"])
        self._put("person.leo", "not_home", "Leo", device_trackers=["device_tracker.leo_app"])
        self.presence.sweep.available = False  # the demo does not sweep whatever network it runs on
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
        # Speakers for announcements, a voice and a folder of sounds (see announce.py).
        for area, name in (
            ("salon", "HomePod Salón"),
            ("dormitorio", "HomePod Dormitorio"),
            ("estudio", "HomePod Estudio"),
        ):
            self._put(
                f"media_player.homepod_{area}",
                "idle",
                name,
                area,
                volume_level=0.4,
                supported_features=448439,
                _platform="apple_tv",
            )
        self._put("tts.demo_voz", "unknown", "Voz demo", _platform="demo")
        self._put("script.buenas_noches", "off", "Buenas noches")
        self._put("script.modo_cine", "off", "Modo cine")
        self._put("scene.cena", "unknown", "Cena")
        self._put("input_select.clima_modo", "Auto", "Clima · modo", options=["Auto", "Invierno", "Verano", "Manual"])
        # The helpers "Clima · controlador" works with, so the climate page shows its plan.
        for slug, name, value, low, high in (
            ("confort_invierno", "confort invierno", "21.0", 16, 25),
            ("noche_invierno", "noche invierno", "16.0", 5, 21),
            ("ausente_invierno", "ausente invierno", "16.0", 5, 21),
            ("confort_verano", "confort verano", "25.0", 22, 29),
        ):
            self._put(
                f"input_number.clima_{slug}",
                value,
                f"Clima · {name}",
                unit_of_measurement="°C",
                min=low,
                max=high,
                step=0.5,
            )
        # The automatic lights' warmth and intensity (light_levels.py).
        self._put(
            "input_number.luces_calidez", "0.0", "Luces · calidez", unit_of_measurement="K", min=-500, max=1000, step=50
        )
        self._put(
            "input_number.luces_intensidad",
            "85.0",
            "Luces · intensidad",
            unit_of_measurement="%",
            min=20,
            max=100,
            step=5,
        )
        for lamp, level in (("sofa", 60), ("cocina", 100), ("luna", 100), ("mesa", 100)):
            self._put(
                f"input_number.luces_presencia_{lamp}",
                str(float(level)),
                f"Luces · presencia {lamp}",
                unit_of_measurement="%",
                min=1,
                max=100,
                step=1,
            )
        self._put("input_boolean.luces_atardecer", "on", "Luces · atardecer")
        self._put(
            "input_text.luces_atardecer_nivel",
            json.dumps({"fase": "tarde", "salon": 50, "cocina": 85, "t": int(time.time())}),
            "Luces · atardecer nivel",
        )
        # The living room's evening light: on/off, brightness, its hours and which lights (evening-light.js).
        self._put("input_boolean.luces_basal", "on", "Luces · basal")
        for slug, name, value, low, high, unit in (
            ("brillo", "brillo", "18.0", 3, 40, "%"),
            ("desde", "desde", "14.0", 10, 22, "h"),
            ("hasta", "hasta", "23.0", 16, 24, "h"),
        ):
            self._put(
                f"input_number.luces_basal_{slug}",
                value,
                f"Luces · basal {name}",
                unit_of_measurement=unit,
                min=low,
                max=high,
                step=1,
            )
        for lamp in ("cocina", "sofa", "luna", "mesa"):
            self._put(f"input_boolean.luces_basal_{lamp}", "off" if lamp == "sofa" else "on", f"Luces · basal {lamp}")
        for slug, name, value, has_date in (
            ("despertar_laborable", "despertar laborable", "07:00:00", False),
            ("despertar_fin_de_semana", "despertar fin de semana", "08:30:00", False),
            ("hora_de_dormir", "hora de dormir", "23:30:00", False),
            ("pausa_hasta", "pausa hasta", "2020-01-01 00:00:00", True),
        ):
            self._put(f"input_datetime.clima_{slug}", value, f"Clima · {name}", has_date=has_date, has_time=True)
        hour = datetime.now().hour + datetime.now().minute / 60  # noqa: DTZ005 - the house's own clock
        night = "on" if hour >= 23.5 or hour < 6.5 else "off"
        self._put("input_boolean.clima_modo_noche", night, "Clima · modo noche")
        self._put("input_boolean.casa_modo_vacaciones", "off", "Casa · modo vacaciones")
        for slug, name, hours_ago in _AUTOMATIONS:
            triggered = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
            self._put(f"automation.{slug}", "on", name, last_triggered=triggered, mode="single")
        for made in demo_creations().items:  # the two the assistant "wrote" (creations.py)
            triggered = (datetime.now(UTC) - timedelta(hours=5)).isoformat()
            self._put(f"automation.{made['id']}", "on", made["alias"], id=made["id"], last_triggered=triggered)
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

        created = datetime.now(UTC)
        for minutes, notification_id, title, message in (
            (
                12,
                "nuevo_dispositivo",
                "Nuevo dispositivo encontrado",
                "Se ha encontrado **Apple TV (Salón)** en la red. Puedes configurarlo en "
                "[Integraciones](/config/integrations/dashboard).",
            ),
            (
                95,
                "persiana_bateria",
                "Batería baja en la persiana",
                "La persiana del salón está al 17 %. Cárgala pronto para que siga respondiendo a las automatizaciones.",
            ),
        ):
            self.notifications[notification_id] = notification(
                {
                    "notification_id": notification_id,
                    "title": title,
                    "message": message,
                    "created_at": (created - timedelta(minutes=minutes)).isoformat(),
                }
            )
        self._build_appliances()
        self.robot.build()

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

    def _build_appliances(self) -> None:
        """The kitchen, the laundry and the TV, shaped like Home Connect, LG ThinQ, webOS and Cookidoo entities."""

        def put(device: str, platform: str, area: str | None, entity_id: str, state: str, name: str, **attributes: Any):
            self._put(entity_id, state, name, area, _platform=platform, _device=device, **attributes)

        hc_states = ["inactive", "ready", "delayedstart", "run", "pause", "actionrequired", "finished", "error"]
        finish = (datetime.now(UTC) + timedelta(minutes=26)).isoformat()
        oven = ("Horno", "home_connect", "cocina")
        put(*oven, "sensor.horno_operation_state", "run", "Estado", device_class="enum", options=hc_states)
        put(
            *oven,
            "select.horno_selected_program",
            "cooking_oven_program_heating_mode_hot_air",
            "Programa seleccionado",
            options=_OVEN_PROGRAMS,
        )
        put(
            *oven,
            "select.horno_active_program",
            "cooking_oven_program_heating_mode_hot_air",
            "Programa activo",
            options=_OVEN_PROGRAMS,
        )
        put(*oven, "sensor.horno_program_finish_time", finish, "Fin del programa", device_class="timestamp")
        put(*oven, "sensor.horno_program_progress", "38", "Progreso", unit_of_measurement="%")
        put(
            *oven,
            "sensor.horno_current_oven_cavity_temperature",
            "176",
            "Temperatura",
            device_class="temperature",
            unit_of_measurement="°C",
        )
        put(
            *oven,
            "number.horno_setpoint_temperature",
            "180",
            "Temperatura objetivo",
            min=30,
            max=275,
            step=5,
            unit_of_measurement="°C",
        )
        put(*oven, "switch.horno_power", "on", "Encendido")
        put(*oven, "binary_sensor.horno_door", "off", "Puerta", device_class="door")
        put(*oven, "binary_sensor.horno_remote_start", "on", "Arranque remoto")
        put(*oven, "button.horno_stop_program", "unknown", "Detener programa")
        put(*oven, "button.horno_pause_program", "unknown", "Pausar programa")
        put(*oven, "button.horno_resume_program", "unknown", "Reanudar programa")
        put(*oven, "number.horno_duration", "2700", "Duración", unit_of_measurement="s")
        put(*oven, "number.horno_alarm_clock", "0", "Avisador", unit_of_measurement="s", device_class="duration")
        # The house's oven scripts (atalaya-backups/horno.py): the oven page runs it through them (oven.py).
        for script, name in (
            ("encender", "encender"),
            ("temperatura", "temperatura"),
            ("mas_tiempo", "más tiempo"),
            ("pausar", "pausar"),
            ("reanudar", "reanudar"),
            ("parar", "parar"),
            ("apagar", "apagar"),
            ("temporizador", "temporizador"),
        ):
            self._put(f"script.horno_{script}", "off", f"Horno · {name}")

        hob = ("Placa de inducción", "home_connect", "cocina")
        put(
            *hob,
            "sensor.placa_de_induccion_operation_state",
            "inactive",
            "Estado",
            device_class="enum",
            options=hc_states,
        )
        put(*hob, "switch.placa_de_induccion_power", "off", "Encendido")

        dish = ("Lavavajillas", "home_connect", "cocina")
        put(*dish, "sensor.lavavajillas_operation_state", "ready", "Estado", device_class="enum", options=hc_states)
        put(
            *dish,
            "select.lavavajillas_selected_program",
            "dishcare_dishwasher_program_eco_50",
            "Programa seleccionado",
            options=_DISH_PROGRAMS,
        )
        put(*dish, "select.lavavajillas_active_program", "unknown", "Programa activo", options=_DISH_PROGRAMS)
        put(*dish, "sensor.lavavajillas_program_finish_time", "unknown", "Fin del programa", device_class="timestamp")
        put(*dish, "sensor.lavavajillas_program_progress", "0", "Progreso", unit_of_measurement="%")
        put(*dish, "sensor.lavavajillas_energy_forecast", "62", "Previsión de energía", unit_of_measurement="%")
        put(*dish, "sensor.lavavajillas_water_forecast", "48", "Previsión de agua", unit_of_measurement="%")
        put(*dish, "switch.lavavajillas_power", "on", "Encendido")
        put(*dish, "binary_sensor.lavavajillas_door", "off", "Puerta", device_class="door")
        put(*dish, "binary_sensor.lavavajillas_remote_start", "on", "Arranque remoto")
        put(*dish, "button.lavavajillas_stop_program", "unknown", "Detener programa")
        put(*dish, "button.lavavajillas_pause_program", "unknown", "Pausar programa")

        washer = ("Lavadora", "lg_thinq", "lavadero")
        put(*washer, "sensor.lavadora_current_status", "power_off", "Estado", device_class="enum")
        # As LG ThinQ gives them: the time left is the time it finishes; the total, minutes.
        put(*washer, "sensor.lavadora_remaining_time", "unknown", "Tiempo restante", device_class="timestamp")
        put(
            *washer,
            "sensor.lavadora_total_time",
            "unknown",
            "Tiempo total",
            device_class="duration",
            unit_of_measurement="min",
        )
        put(
            *washer,
            "select.lavadora_operation",
            "unknown",
            "Operación",
            options=["start", "stop", "power_off", "wake_up"],
        )
        put(*washer, "binary_sensor.lavadora_remote_start", "on", "Arranque remoto")
        put(
            *washer,
            "sensor.lavadora_energy_today",
            "0.0",
            "Energía hoy",
            device_class="energy",
            unit_of_measurement="Wh",
            state_class="total_increasing",
        )
        put(
            *washer,
            "sensor.lavadora_energy_this_month",
            "4514.0",
            "Energía este mes",
            device_class="energy",
            unit_of_measurement="Wh",
            state_class="total_increasing",
        )
        put(
            *washer,
            "sensor.lavadora_energy_last_month",
            "4026.0",
            "Energía mes pasado",
            device_class="energy",
            unit_of_measurement="Wh",
        )

        put(
            "TV Salón",
            "webostv",
            "salon",
            "media_player.tv_salon",
            "off",
            "TV Salón",
            device_class="tv",
            # «Apple OTT» is the HDMI input an Apple TV is on; «Apple TV» is LG's own app of Apple TV+.
            source_list=["Live TV", "Netflix", "YouTube", "HDMI 1", "Apple OTT", "Apple TV", "PS5 Game Console"],
            volume_level=0.18,
            is_volume_muted=False,
            # Like an LG on a soundbar: the volume goes up and down by steps, it cannot be set.
            supported_features=_DEMO_TV_FEATURES,
            sound_output="external_arc",
        )
        # The Apple TV on the TV (the apple_tv integration, like the HomePods, but a model that plays on a screen).
        apple_tv = ("Apple TV Salón", "apple_tv", "salon")
        put(
            *apple_tv,
            "media_player.apple_tv_salon",
            "paused",
            "Apple TV",
            source_list=DEMO_TV_APPS,
            app_name="TV",
            app_id="com.apple.TVWatchList",
            media_content_type="tvshow",
            media_title="Hacia la luz",
            media_series_title="Separación",
            media_season=2,
            media_episode=5,
            media_duration=3120,
            media_position=1415,
            media_position_updated_at=_now(),
            supported_features=450487,
            _model="Apple TV 4K (gen 2)",
        )
        self.states["media_player.apple_tv_salon"]["a"]["picture"] = "demo-separacion"
        put(*apple_tv, "remote.apple_tv_salon", "on", "Apple TV", _model="Apple TV 4K (gen 2)")

        thermomix = ("Cookidoo", "cookidoo", "cocina")
        put(*thermomix, "todo.cookidoo_shopping_list", "4", "Lista de la compra")
        put(*thermomix, "todo.cookidoo_additional_purchases", "1", "Compras adicionales")
        self.areas.append({"id": "lavadero", "name": "Lavadero", "floor": "principal"})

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

    async def _call_service(
        self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]
    ) -> None:
        if domain == "script" and service.startswith("horno_") and f"script.{service}" in self.states:
            self._oven_script(service.removeprefix("horno_"), data)
            return
        entity_ids = self._targets(domain, target)
        if not entity_ids:
            raise HubError("no such entity")
        handler = getattr(self, f"_call_{domain}", self._call_onoff)
        for entity_id in entity_ids:
            handler(entity_id, service, data)

    def _call_notify(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        self.played.append((entity_id, f"{service}:{data.get('message')}"))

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
        """A blind takes its time: it travels about 10 % a second, as real ones do."""
        position = self.states[entity_id]["a"].get("current_position", 0)
        moving = self._moving.pop(entity_id, None)
        if moving:
            moving.cancel()
        if service == "stop_cover":
            self._update(entity_id, "open" if position > 0 else "closed")
            return
        goal = {"open_cover": 100, "close_cover": 0}.get(service)
        if goal is None:
            goal = max(0, min(100, int(data.get("position", position))))
        if goal != position:
            self._moving[entity_id] = asyncio.get_running_loop().create_task(self._travel(entity_id, position, goal))

    async def _travel(self, entity_id: str, position: int, goal: int) -> None:
        step = 5 if goal > position else -5
        self._update(entity_id, "opening" if step > 0 else "closing")
        while position != goal:
            await asyncio.sleep(0.5)
            position = min(goal, position + step) if step > 0 else max(goal, position + step)
            self._update(entity_id, None, current_position=position)
        self._update(entity_id, "open" if position > 0 else "closed")
        self._moving.pop(entity_id, None)

    def _call_script(self, entity_id: str, _service: str, _data: dict[str, Any]) -> None:
        if entity_id == "script.buenas_noches":
            for light in [e for e in self.states if e.startswith("light.")]:
                self._call_light(light, "turn_off", {})
        self._update(entity_id, "off", last_triggered=_now())

    def _oven_script(self, action: str, data: dict[str, Any]) -> None:
        """The house's oven scripts, as the real oven answers them (see oven.py and atalaya-backups/horno.py)."""
        now = datetime.now(UTC)
        state = self.states["sensor.horno_operation_state"]["s"]
        finish = self.states["sensor.horno_program_finish_time"]["s"]
        if action == "encender":
            program = OVEN_PROGRAMS.get(str(data.get("programa")), _OVEN_PROGRAMS[0])
            minutes = int(data.get("minutos") or 0)
            self._update("switch.horno_power", "on")
            self._update("select.horno_active_program", program)
            self._update("number.horno_setpoint_temperature", str(data.get("temperatura", 180)))
            self._update("sensor.horno_operation_state", "delayedstart" if data.get("empezar_en") else "run")
            self._update("number.horno_duration", str(minutes * 60) if minutes else "unknown")
            end = (
                (now + timedelta(minutes=minutes + int(data.get("empezar_en") or 0))).isoformat()
                if minutes
                else "unknown"
            )
            self._update("sensor.horno_program_finish_time", end)
            self._update("sensor.horno_program_progress", "0" if minutes else "unknown")
        elif action == "temperatura":
            self._update("number.horno_setpoint_temperature", str(data.get("temperatura")))
        elif action == "mas_tiempo":
            minutes = int(data.get("minutos") or 5)
            try:
                end = datetime.fromisoformat(finish) + timedelta(minutes=minutes)
                total = float(self.states["number.horno_duration"]["s"]) + minutes * 60
            except ValueError:
                end, total = now + timedelta(minutes=minutes), minutes * 60
            self._update("sensor.horno_program_finish_time", end.isoformat())
            self._update("number.horno_duration", str(round(total)))
        elif action in ("pausar", "reanudar"):
            if state in ("run", "pause"):
                self._update("sensor.horno_operation_state", "pause" if action == "pausar" else "run")
        elif action in ("parar", "apagar"):
            self._call_button("button.horno_stop_program", "press", {})
            if action == "apagar":
                self._call_switch("switch.horno_power", "turn_off", {})
        elif action == "temporizador":
            self._update("number.horno_alarm_clock", str(int(data.get("minutos") or 0) * 60))
        self._update(f"script.horno_{action}", "off", last_triggered=_now())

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

    def _call_input_number(self, entity_id: str, _service: str, data: dict[str, Any]) -> None:
        attributes = self.states[entity_id]["a"]
        value = float(data.get("value", self.states[entity_id]["s"]))
        if not attributes.get("min", value) <= value <= attributes.get("max", value):
            raise HubError(f"{value} is outside {entity_id}'s range")
        self._update(entity_id, str(value))

    def _call_input_datetime(self, entity_id: str, _service: str, data: dict[str, Any]) -> None:
        if "datetime" in data:
            self._update(entity_id, str(data["datetime"]))
        elif "time" in data:
            self._update(entity_id, str(data["time"]))

    def _call_select(self, entity_id: str, _service: str, data: dict[str, Any]) -> None:
        option = str(data.get("option"))
        if option not in self.states[entity_id]["a"].get("options", []):
            raise HubError(f"{option!r} is not an option of {entity_id}")
        device = entity_id.split(".", 1)[1].rsplit("_", 2)[0]
        if entity_id.endswith("_active_program"):
            minutes = next((m for key, m in _PROGRAM_MINUTES.items() if option.endswith(key)), 40)
            finish = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()
            self._update(entity_id, option)
            self._update(f"sensor.{device}_operation_state", "run")
            self._update(f"sensor.{device}_program_finish_time", finish)
            self._update(f"sensor.{device}_program_progress", "1")
        elif entity_id == "select.lavadora_operation":
            running = option == "start"
            self._update(
                "sensor.lavadora_current_status",
                "running" if running else "power_off" if option == "power_off" else "end",
            )
            finish = (datetime.now(UTC) + timedelta(minutes=59)).isoformat(timespec="seconds")
            self._update("sensor.lavadora_remaining_time", finish if running else "unknown")
            self._update("sensor.lavadora_total_time", "59" if running else "unknown")
        else:
            self._update(entity_id, option)

    def _call_button(self, entity_id: str, _service: str, _data: dict[str, Any]) -> None:
        device = entity_id.split(".", 1)[1].rsplit("_", 2)[0]
        state = "pause" if entity_id.endswith("_pause_program") else "ready"
        self._update(f"sensor.{device}_operation_state", state)
        if state == "ready":
            self._update(f"select.{device}_active_program", "unknown")
            self._update(f"sensor.{device}_program_finish_time", "unknown")
            self._update(f"sensor.{device}_program_progress", "0")

    def _call_number(self, entity_id: str, _service: str, data: dict[str, Any]) -> None:
        self._update(entity_id, str(data.get("value")))

    def _call_switch(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        self._call_onoff(entity_id, service, data)
        if entity_id.endswith("_power") and self.states[entity_id]["s"] == "off":
            device = entity_id.split(".", 1)[1].removesuffix("_power")
            if f"sensor.{device}_operation_state" in self.states:
                self._update(f"sensor.{device}_operation_state", "inactive")

    def _call_media_player(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        current = self.states[entity_id]
        if service in ("turn_on", "turn_off"):
            self._update(entity_id, "on" if service == "turn_on" else "off")
        elif service == "select_source" and self.entities[entity_id]["platform"] == "apple_tv":
            # Opening an app on the Apple TV: it shows the app's home, nothing playing yet.
            attributes = {k: v for k, v in current["a"].items() if not k.startswith("media_") and k != "picture"}
            self.set_state(entity_id, {"s": "idle", "a": {**attributes, "app_name": data.get("source")}, "lc": _now()})
        elif service == "select_source":
            source = data.get("source")
            if source not in (current["a"].get("source_list") or []):
                raise HubError(f"Source {source} not found in the sources list for {entity_id}")
            self._update(entity_id, "on", source=source, app_id=_DEMO_TV_INPUTS.get(source, "com.webos.app.other"))
        elif service == "volume_set":
            self._update(entity_id, None, volume_level=float(data.get("volume_level", 0.2)))
        elif service in ("volume_up", "volume_down"):
            level = current["a"].get("volume_level") or 0.0
            self._update(
                entity_id,
                None,
                volume_level=round(min(1, max(0, level + (0.01 if service == "volume_up" else -0.01))), 2),
            )
        elif service == "volume_mute":
            self._update(entity_id, None, is_volume_muted=bool(data.get("is_volume_muted")))
        elif service == "play_media":
            self.played.append((entity_id, str(data.get("media_content_id"))))
        elif service in ("media_play", "media_pause", "media_play_pause", "media_stop"):
            self._update(entity_id, "paused" if current["s"] == "playing" or service == "media_pause" else "playing")
        elif service == "media_seek":
            position = float(data.get("seek_position") or 0)
            self._update(entity_id, None, media_position=position, media_position_updated_at=_now())

    def _call_webostv(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        if service == "select_sound_output":
            # Like an LG: on its eARC the volume goes by steps; on its speakers or Bluetooth it takes a level.
            output = str(data.get("sound_output") or "")
            features = _DEMO_TV_FEATURES if output == "external_arc" else _DEMO_TV_FEATURES | 4
            self._update(entity_id, None, sound_output=output, supported_features=features)
            return
        # Like an LG: an input opens by its webOS app even when the list names it otherwise.
        payload = data.get("payload") or {}
        if (
            service == "command"
            and data.get("command") == "system.launcher/launch"
            and self.states[entity_id]["s"] == "on"
        ):
            app_id = str(payload.get("id") or "")
            source = next((name for name, known in _DEMO_TV_INPUTS.items() if known == app_id), None)
            self._update(entity_id, "on", source=source, app_id=app_id)

    def _call_remote(self, entity_id: str, service: str, data: dict[str, Any]) -> None:
        if service in ("turn_on", "turn_off"):
            self._update(entity_id, "on" if service == "turn_on" else "off")
        elif service == "send_command":
            self.pressed.append((entity_id, str(data.get("command"))))

    def _call_vacuum(self, _entity_id: str, service: str, data: dict[str, Any]) -> None:
        self.robot.call("vacuum", service, data)

    def _call_dreame_vacuum(self, _entity_id: str, service: str, data: dict[str, Any]) -> None:
        self.robot.call("dreame_vacuum", service, data)

    async def type_text(self, entity_id: str, text: str) -> None:
        # Like the real one: there is a text field only on the Apple TV's search screen.
        if (self.states.get(entity_id) or {}).get("a", {}).get("app_name") != "Search":
            raise HubError("the Apple TV has no text field on screen")
        self.typed.append((entity_id, text))

    async def media_image(self, entity_id: str) -> tuple[bytes, str]:
        attributes = (self.states.get(entity_id) or {}).get("a") or {}
        if not attributes.get("picture"):
            raise HubError("no cover art")
        return _poster(
            str(attributes.get("media_series_title") or attributes.get("media_title") or "")
        ), "image/svg+xml"

    async def camera_image(self, entity_id: str) -> tuple[bytes, str]:
        if entity_id != f"camera.{ROBOT_SLUG}_map":
            raise HubError("no such camera")
        return self.robot.map_svg(), "image/svg+xml"

    def _call_todo(self, entity_id: str, _service: str, _data: dict[str, Any]) -> None:
        self._update(entity_id, str(int(self.states[entity_id]["s"] or 0) + 1))

    async def state_changes(self, entity_ids: list[str], hours: float) -> dict[str, list[tuple[float, str]]]:
        end = time.time()
        start = end - hours * 3600
        result: dict[str, list[tuple[float, str]]] = {}
        for entity_id in entity_ids:
            if ((self.states.get(entity_id) or {}).get("a") or {}).get("device_class") == "energy":
                result[entity_id] = self._meter_history(entity_id, start, end)
                continue
            usage = _USAGE.get(entity_id)
            if usage is None:
                current = self.states.get(entity_id)
                result[entity_id] = [(start, current["s"])] if current else []
                continue
            hour, length, every, running, idle = usage
            changes = [(start, idle)]
            midnight = datetime.fromtimestamp(start).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            day = 0
            while midnight + day * 86400 < end:
                if day % every == 0:
                    begin = midnight + day * 86400 + hour * 3600
                    if start < begin < end:
                        changes += [(begin, running), (min(begin + length * 3600, end), idle)]
                day += 1
            result[entity_id] = changes
        return result

    def _meter_history(self, entity_id: str, start: float, end: float) -> list[tuple[float, str]]:
        """An energy counter going up hour by hour to its reading now: the living room's air most, on winter
        evenings; the plug is a computer, used less at weekends."""
        seed = sum(map(ord, entity_id))
        base = 3.2 if "salon" in entity_id else 0.6 if "aire" in entity_id else 0.45
        steps: list[tuple[float, float]] = []
        when = start
        while when < end:
            moment = datetime.fromtimestamp(when)
            cold = 1.0 + 0.5 * math.cos((moment.timetuple().tm_yday - 15) / 365 * 2 * math.pi)
            weekend = 0.6 if moment.weekday() >= 5 and "enchufe" in entity_id else 1.0
            wobble = 0.75 + ((seed * 31 + moment.toordinal() * 17) % 50) / 100
            evening = 2.2 if 18 <= moment.hour < 23 else 0.4 if moment.hour < 7 else 1.0
            steps.append((when, base * cold * weekend * wobble * evening / 24 / 1.04))
            when += 3600
        total = float(self.states[entity_id]["s"])
        used = sum(step for _, step in steps)
        changes, reading = [], total - used
        for when, step in steps:
            changes.append((when, f"{reading:.3f}"))
            reading += step
        return changes

    async def climate_history(
        self, entity_id: str, start: float, end: float
    ) -> list[tuple[float, str, float | None, float | None, str | None]]:
        state = self.states.get(entity_id)
        if not state:
            return []
        end = min(end, time.time())
        when = start - start % 900
        rows: list[tuple[float, str, float | None, float | None, str | None]] = []
        while when < end:
            moment = datetime.fromtimestamp(when)  # noqa: DTZ006 - the house's own clock
            hour = moment.hour + moment.minute / 60
            wake = 8.0 if moment.weekday() >= 5 else 6.5  # half an hour before the alarm, as the schedule has it
            target = 21.0 if wake <= hour < 23.5 else 16.0
            # Off the schedule: a warmer morning by hand, and nobody home mid-morning.
            if 7.5 <= hour < 8.0:
                target = 22.5
            elif 9.25 <= hour < 10.75:
                target = 16.0
            # The room lags behind the set point: cold in the morning, a little over it by the evening.
            current = round(target - 1.4 * math.exp(-((hour - 6.5) % 24) / 2.5) + 0.3 * math.sin(when / 5400), 1)
            if target == 16.0:
                current = round(max(16.4, 20.6 - (hour - 23) % 24 * 0.5), 1)
            rows.append((when, str(state["s"]), current, target, None))
            when += 900
        return rows

    async def write_state(self, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
        self.set_state(entity_id, {"s": state, "a": attributes, "lc": _now()})

    async def rename_person(self, person: str, name: str | None) -> None:
        state = self.states.get(person)
        if state is None:
            raise HubError(f"{person} does not exist")
        friendly = name or self.entities[person]["name"]
        self.set_state(person, {**state, "a": {**state["a"], "friendly_name": friendly}})

    async def add_person(self, name: str) -> str:
        stem = re.sub(
            r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        )
        stem = stem.strip("_") or "persona"
        entity_id, n = f"person.{stem}", 2
        while entity_id in self.states:
            entity_id, n = f"person.{stem}_{n}", n + 1
        self._put(entity_id, "unknown", name, id=entity_id.removeprefix("person."), device_trackers=[])
        self.set_state(entity_id, self.states[entity_id])
        return entity_id

    async def get_config(self, kind: str, entity_id: str) -> dict[str, Any]:
        stored = self._configs.get(entity_id)
        if stored is not None:
            return stored
        if entity_id not in self.states:
            raise HubError(f"no such {kind}")
        return {"alias": self.states[entity_id]["a"].get("friendly_name"), "description": "Demo"}

    async def save_config(self, kind: str, object_id: str, config: dict[str, Any]) -> None:
        alias = str(config.get("alias") or object_id)
        slug = (
            "".join(c if c.isalnum() else "_" for c in alias.lower()).strip("_") if kind == "automation" else object_id
        )
        entity_id = f"{kind}.{slug}"
        self._configs[entity_id] = config
        self.entities[entity_id] = {
            "area": None,
            "name": alias,
            "device": None,
            "hidden": False,
            "category": None,
            "platform": kind,
        }
        attributes = {"friendly_name": alias, "id": object_id}
        if kind == "automation":
            attributes.update(last_triggered=None, mode=config.get("mode", "single"))
        self.set_state(entity_id, {"s": "on" if kind == "automation" else "off", "a": attributes, "lc": _now()})

    async def delete_config(self, kind: str, object_id: str) -> None:
        for entity_id, state in list(self.states.items()):
            if entity_id.startswith(f"{kind}.") and object_id in (state["a"].get("id"), entity_id.split(".", 1)[1]):
                self._configs.pop(entity_id, None)
                self.entities.pop(entity_id, None)
                self.set_state(entity_id, None)

    async def save_speech(self, content_id: str, folder: str, stem: str) -> str:
        media = f"{folder}/{stem}.mp3"
        self.saved_speech[media] = content_id
        return media

    async def save_audio(self, audio: bytes, folder: str, name: str, content_type: str) -> str:
        media = f"{folder}/{name}"
        self.saved_audio[media] = audio
        return media

    async def remove_media(self, content_id: str) -> None:
        self.saved_audio.pop(content_id, None)
        self.saved_speech.pop(content_id, None)

    async def browse_media(self, content_id: str) -> list[dict[str, Any]]:
        if content_id.rstrip("/") == "media-source://media_source/local/avisos/voz":
            kept = [*self.saved_speech, *self.saved_audio]
            return [{"id": media, "title": media.rsplit("/", 1)[1], "folder": False} for media in kept]
        if content_id.rstrip("/") != "media-source://media_source/local/avisos":
            return []
        folder = [{"id": f"{content_id.rstrip('/')}/voz", "title": "voz", "folder": True}]
        return folder + [
            {"id": f"{content_id.rstrip('/')}/{name}.mp3", "title": f"{name}.mp3", "folder": False}
            for name in ("aviso", "timbre", "alarma", "lavadora")
        ]

    async def notify_services(self) -> list[str]:
        return ["notify.mobile_app_telefono_de_ana", "notify.mobile_app_telefono_de_leo", "notify.notify"]

    async def history(self, entity_ids: list[str], start: float, end: float) -> dict[str, list[list[float]]]:
        end = min(end, time.time())
        hours = max(1, math.ceil((end - start) / 3600))
        result: dict[str, list[list[float]]] = {}
        for entity_id in entity_ids:
            state = self.states.get(entity_id)
            attribute = {"climate": "current_temperature", "weather": "temperature"}.get(entity_id.split(".")[0])
            try:
                base = float(state["a"][attribute] if attribute else state["s"])  # type: ignore[index]
            except (KeyError, TypeError, ValueError):
                result[entity_id] = []
                continue
            seed = sum(map(ord, entity_id))
            humidity = entity_id.endswith("_humedad")
            outdoor = entity_id.startswith("weather.")
            swing = -4.0 if humidity else 5.0 if outdoor else 1.3
            changes: list[tuple[float, float | None]] = []
            when = start - 600
            while when < end:
                daily = math.sin((when % 86400) / 86400 * 2 * math.pi - 2.4 + seed % 5 / 4)
                wobble = math.sin(when / 2400 + seed) * 0.15 * (3 if humidity else 1)
                changes.append((when, round(base + daily * swing + wobble, 1)))
                when += 600 + (seed % 7) * 60
            if end > time.time() - 300:
                changes.append((end - 60, base))
            result[entity_id] = resample(changes, start, end, buckets_for(hours))
        return result

    async def dismiss(self, notification_id: str) -> None:
        if self.notifications.pop(notification_id, None) is None:
            raise HubError("no such notification")
        self.broadcast_notifications()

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
