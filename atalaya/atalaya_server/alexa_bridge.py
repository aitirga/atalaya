"""What Alexa can ask of Atalaya, through Home Assistant: an `atalaya_alexa` event, answered aloud on the Echo.

Alexa also reaches the house through Home Assistant (its skill turns scripts into scenes), and a scene
carries no words. So each thing Atalaya can do by voice is one HA script that fires

    event: atalaya_alexa
    event_data: {accion: seguir_viendo, echo: notify.echo_studio_salon_speak, minutos: 30}

and Atalaya does it and says how it went on that Echo (`echo`: the notify entity of the Echo that was
spoken to; the living room's when it is missing or unknown), in one or two short sentences. It never
stays silent: what fails is said too.

The actions are the page's own, in the same functions: «Seguir viendo» and the sleep timer of Casa ›
TV, the checkup of Sistema, the spending of Gasto, «Mi lista» and the followed series, the day's
esports (its briefing, what is played today, the results, and the broadcast put on the TV's PC),
and «Volver al modo automático» (autopilot.py).
The custom skill also uses these actions and speaks the answer itself. It can supply a series
ID in `serie`. An esports action may carry a catalog key or game name in `juego`.
"""

from __future__ import annotations

import asyncio
import calendar
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from . import esports_brief
from . import tv as tv_mod
from .alexa_remote import fold, paused_video, tv_volume_step, visible_box
from .alexa_titles import same_title
from .esports import DEFAULT_GAMES, GAMES, EsportsError, said_game
from .hub import Hub, log

EVENT = "atalaya_alexa"
DEFAULT_ECHO = "notify.echo_studio_salon_speak"
LISTED = 5  # titles of «Mi lista» read aloud
NEW_LISTED = 3  # followed series with a new episode read aloud
CHECKUP_SAID = 3  # findings said aloud
PACE_DAYS = 7  # the days the spending's pace is taken from, as the page does

# How the checkup's findings are said (checkup.py gives codes; the page words them in strings-checkup.js):
# code -> (one, several with {n}).
FINDINGS = {
    "ha_down": ("Home Assistant no responde", None),
    "repair": ("una reparación pendiente en Home Assistant", "{n} reparaciones pendientes en Home Assistant"),
    "integration_failed": ("una integración que no arranca", "{n} integraciones que no arrancan"),
    "updates": ("una actualización disponible", "{n} actualizaciones disponibles"),
    "disk": ("el disco casi lleno", None),
    "addon_stopped": ("una app parada", "{n} apps paradas"),
    "addon_error": ("una app que terminó con error", "{n} apps que terminaron con error"),
    "backup_old": ("la última copia de seguridad antigua", None),
    "backup_failed": ("la última copia de seguridad fallida", None),
    "unhealthy": ("el sistema marcado como no saludable", None),
    "unsupported": ("la instalación no soportada", None),
    "supervisor_issue": ("un aviso del Supervisor", "{n} avisos del Supervisor"),
    "zigbee_offline": ("un dispositivo Zigbee sin señal", "{n} dispositivos Zigbee sin señal"),
    "coordinator_lost": ("el coordinador Zigbee desconectado", None),
    "z2m_offline": ("Zigbee2MQTT parado", None),
    "zigbee_silent": ("la red Zigbee callada desde hace un rato", None),
    "zigbee_incidents": ("un incidente de la red Zigbee hoy", "{n} incidentes de la red Zigbee hoy"),
    "device_offline": ("un dispositivo que no responde", "{n} dispositivos que no responden"),
    "device_off": ("un aparato apagado", "{n} aparatos apagados"),
    "entities_down": ("una entidad sin datos", "{n} entidades sin datos"),
    "battery_low": ("una pila baja", "{n} pilas bajas"),
    "sensor_stale": ("un sensor parado", "{n} sensores parados"),
    "automation_broken": ("una automatización rota", "{n} automatizaciones rotas"),
    "automation_error": ("una automatización que falló hace poco", "{n} automatizaciones que fallaron hace poco"),
    "automation_missing": (
        "una automatización que usa cosas que ya no existen",
        "{n} automatizaciones que usan cosas que ya no existen",
    ),
    "automation_off": ("una automatización desactivada", "{n} automatizaciones desactivadas"),
    "robot": ("el robot, que necesita ayuda", None),
    "unasked": ("una comprobación que no se pudo hacer", "{n} comprobaciones que no se pudieron hacer"),
}
RANK = {"bad": 0, "warn": 1}


class Unable(Exception):  # noqa: N818 - what is said when an action cannot be done
    """An action that cannot be done, with the sentence that says why."""


def join(words: list[str]) -> str:
    """«a», «a y b», «a, b y c»."""
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " y " + words[-1] if words else ""


def euros(amount: float) -> str:
    whole = round(amount)
    return "un euro" if whole == 1 else f"{whole} euros"


# -- the sentences ------------------------------------------------------------------------------------


def resumed_text(show: Any, plays: str | None) -> str:
    """What was put on, said the way the card shows it."""
    name = show.name
    if plays is None:
        return f"No sé abrir {name} en el Apple TV."
    if plays == "app":
        return f"Abro {show.app or 'la app'} con {name}; elige el episodio en la tele."
    if show.series and show.season and show.episode:
        if show.finished():
            return f"Pongo {name}, lo que sigue al episodio {show.episode} de la temporada {show.season}."
        return f"Pongo {name}, temporada {show.season}, episodio {show.episode}."
    return f"Pongo {name}."


# What automatic mode gave back (autopilot.py's `resumed`), said: in this order, each once.
AUTOMATIC_SAID = {
    "boost": "los empujones de clima",
    "climate_manual": "el clima",
    "climate_pause": "el clima",
    "aircon": "el aire",
    "lights": "las luces",
    "blind": "la persiana",
    "cinema": "el modo cine",
}


def automatic_text(result: dict[str, Any]) -> str:
    """What «modo automático» did, said: what went back to the automations, and what still holds."""
    said = list(dict.fromkeys(AUTOMATIC_SAID[k] for k in result.get("resumed") or [] if k in AUTOMATIC_SAID))
    if not said:
        return "Ya estaba todo en automático." if result.get("auto", True) else "No he podido volver a automático."
    what = said[0] if len(said) == 1 else f"{', '.join(said[:-1])} y {said[-1]}"
    text = f"Vuelve{'n' if len(said) > 1 else ''} a automático {what}."
    if not result.get("auto", True):
        text += " Algo sigue en manual; míralo en Atalaya."
    return text


def on_now_text(state: dict[str, Any], show: Any, at: float | None) -> str:
    """What plays, said: the app, the series and episode (as the list placed it), and the time left."""
    attributes = state.get("a") or {}
    app = attributes.get("app_name") or "el Apple TV"
    title = attributes.get("media_title")
    series = attributes.get("media_series_title") or (show.name if show and show.series else None)
    season = attributes.get("media_season") or (show.season if show and show.episode_title == title else None)
    episode = attributes.get("media_episode") or (show.episode if show and show.episode_title == title else None)
    if series:
        what = series
        if season and episode:
            what += f", temporada {int(season)}, episodio {int(episode)}"
        if title and title != series:
            what += f": {title}"
    else:
        what = title or "algo sin título"
    paused = " (en pausa)" if state.get("s") == "paused" else ""
    text = f"En {app} está {what}{paused}."
    try:
        left = (float(attributes.get("media_duration")) - (at or 0.0)) / 60
    except (TypeError, ValueError):
        left = None
    if left is not None and left >= 1:
        text += f" Quedan {round(left)} minutos." if round(left) != 1 else " Queda un minuto."
    return text


def wanted_text(wanted: list[dict[str, Any]]) -> str:
    titles = [str(item.get("title") or item.get("name") or "") for item in wanted]
    titles = [t for t in titles if t]
    if not titles:
        return "Tu lista está vacía."
    if len(titles) == 1:
        return f"En tu lista solo hay {titles[0]}."
    said = titles[:LISTED]
    more = len(titles) - len(said)
    tail = f", y {more} más" if more else ""
    return f"En tu lista hay {len(titles)} títulos: {join(said)}{tail}."


def news_text(tracked: list[dict[str, Any]]) -> str:
    if not tracked:
        return "No sigues ninguna serie todavía."
    fresh = [item for item in tracked if item.get("fresh")]
    if not fresh:
        return "No hay episodios nuevos de las series que sigues."

    def one(item: dict[str, Any]) -> str:
        latest = item.get("latest") or {}
        where = (
            f" (temporada {latest['season']}, episodio {latest['episode']})"
            if latest.get("season") and latest.get("episode")
            else ""
        )
        return f"{item['title']}{where}"

    said = [one(item) for item in fresh[:NEW_LISTED]]
    more = len(fresh) - len(said)
    lead = "Hay episodio nuevo de" if len(fresh) == 1 else "Hay episodios nuevos de"
    return f"{lead} {join(said)}{f', y de {more} más' if more else ''}."


def finding_text(finding: dict[str, Any]) -> str:
    n = int(finding.get("n") or len(finding.get("items") or []) or 1)
    one, several = FINDINGS.get(str(finding.get("code")), (None, None))
    if one is None:
        return str(finding.get("code") or "algo")
    text = several.format(n=n) if n > 1 and several else one
    names = [str(item.get("name")) for item in (finding.get("items") or []) if item.get("name")]
    if names and n <= 2:
        text += f" ({join(names[:2])})"
    return text


def checkup_text(report: dict[str, Any]) -> str:
    findings = [
        finding
        for area in report.get("areas") or []
        for finding in area.get("findings") or []
        if finding.get("level") in RANK
    ]
    if not findings:
        return "Todo en orden en casa: no hay nada que arreglar."
    findings.sort(key=lambda f: RANK[f["level"]])
    said = [finding_text(f) for f in findings[:CHECKUP_SAID]]
    more = len(findings) - len(said)
    if len(findings) == 1:
        return f"La revisión encuentra una cosa: {said[0]}."
    tail = f", y {more} más" if more else ""
    urgent = " Lo primero es urgente." if findings[0]["level"] == "bad" else ""
    return f"La revisión encuentra {len(findings)} cosas: {join(said)}{tail}.{urgent}"


def spending_text(report: dict[str, Any], gas: dict[str, Any] | None, now: datetime) -> str:
    """This month's electricity and gas so far, and where they are heading, as the Gasto page works it out."""
    days = report.get("days") or []
    if not days:
        return "Todavía no tengo datos de gasto."
    n = len(days)
    totals = [sum((c.get("kwh") or [0.0] * n)[i] or 0.0 for c in report.get("consumers") or []) for i in range(n)]
    this_month = days[-1][:7]
    month_idx = [i for i, day in enumerate(days) if day[:7] == this_month]
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    done_today = (now.hour * 3600 + now.minute * 60 + now.second) / 86400
    elapsed = now.day - 1 + done_today
    left = max(0.0, days_in_month - elapsed)

    def pace(values: list[float]) -> float:
        full = values[max(0, n - 1 - PACE_DAYS) : n - 1]
        return sum(full) / len(full) if full else (values[-1] if values else 0.0)

    month_kwh = sum(totals[i] for i in month_idx)
    terms = report.get("power_terms") or {}
    parts = []
    house = (report.get("house") or {}).get("power")
    if terms.get("price") and house:
        # The whole house: what Atalaya does not count is what the model of the bills says (energy_model.py).
        price, fixed = float(terms["price"]), float(terms.get("fixed_per_day") or 0.0)
        rest = [*house["rest"], house["rest_day"] * done_today]
        whole = month_kwh + sum(rest[i] for i in month_idx)
        so_far = whole * price + fixed * elapsed
        heading = (whole + house["day"] * left) * price + fixed * days_in_month
        parts.append(f"Este mes llevas unos {euros(so_far)} de luz; a este ritmo, unos {euros(heading)} a fin de mes.")
    elif month_kwh > 0 and report.get("price_per_kwh"):
        price = float(report["price_per_kwh"])
        so_far, heading = month_kwh * price, (month_kwh + pace(totals) * left) * price
        parts.append(f"Este mes, lo que mide Atalaya va por unos {euros(so_far)} de luz, camino de {euros(heading)}.")
    if gas and gas.get("price_per_kwh") and (gas.get("rate") is not None or any(gas.get("measured") or [])):
        kwh = [float(v or 0.0) for v in gas.get("kwh") or []]
        if len(kwh) == n:
            price, fixed = float(gas["price_per_kwh"]), float(gas.get("fixed_per_day") or 0.0)
            used = sum(kwh[i] for i in month_idx)
            so_far = used * price + fixed * elapsed
            heading = (used + pace(kwh) * left) * price + fixed * days_in_month
            parts.append(f"De gas, unos {euros(so_far)}, camino de {euros(heading)}.")
    return " ".join(parts) or "Todavía no tengo datos de gasto de este mes."


# -- the bridge ---------------------------------------------------------------------------------------


class Bridge:
    """Answers the `atalaya_alexa` events of Home Assistant (see the module's docstring)."""

    def __init__(
        self,
        hub: Hub,
        toolbox: Any,
        *,
        checkup: Any = None,
        spending: Any = None,
        pcs: Any = None,
        esports: Any = None,
        briefing: Any = None,
        autopilot: Any = None,
    ) -> None:
        self.hub = hub
        self.toolbox = toolbox
        self.checkup = checkup
        self.spending = spending
        self.pcs = pcs
        self.esports = esports
        self.briefing = briefing
        self.daily: Any = None
        self.autopilot = autopilot
        self._running: set[asyncio.Task[Any]] = set()
        self.recent: deque[dict[str, Any]] = deque(maxlen=20)
        self.actions: dict[str, Callable[[dict[str, Any]], Awaitable[str]]] = {
            "seguir_viendo": self.resume,
            "serie_activa": self.active_series,
            "tele_dormir": self.sleep,
            "tele_dormir_cancelar": self.sleep_cancel,
            "tele_volumen": self.volume,
            "tele_estado": self.tv_state,
            "tele_entrada": self.hdmi,
            "tele_encender": self.power,
            "tele_apagar": self.power,
            "tele_silenciar": self.mute,
            "tele_escuchar": self.mute,
            "tele_app": self.open_app,
            "tele_pc": self.show_pc,
            "tele_sonido": self.output,
            "tele_tecla": self.press,
            "tele_saltar": self.skip,
            "revisar_casa": self.check,
            "gasto": self.spent,
            "mi_lista": self.wanted,
            "que_hay_nuevo": self.news,
            "esports": self.esports_on,
            "esports_briefing": self.esports_briefing,
            "esports_hoy": self.esports_today,
            "esports_resultados": self.esports_results,
            "esports_repeticion": self.esports_replay,
            "pc_volver": self.pc_back,
            "siguiente_capitulo": self.next_episode,
            "capitulo_anterior": self.previous_episode,
            "pausa": self.pause,
            "reanudar": self.play,
            "que_ponen": self.on_now,
            "modo_automatico": self.automatic,
        }
        hub.on_alexa = self.from_event

    def from_event(self, data: dict[str, Any]) -> None:
        task = asyncio.create_task(self.handle(data))
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def stop(self) -> None:
        self.hub.on_alexa = None
        for task in self._running:
            task.cancel()
        await asyncio.gather(*self._running, return_exceptions=True)

    def echo_of(self, data: dict[str, Any]) -> str:
        echo = str(data.get("echo") or "")
        return echo if echo.startswith("notify.") and echo in self.hub.states else DEFAULT_ECHO

    async def handle(self, data: dict[str, Any]) -> str:
        echo = self.echo_of(data)
        trace: dict[str, Any] = {"at": time.time(), "status": "working"}
        self.recent.append(trace)
        text = await self.answer(data)
        trace["status"] = "answered"
        trace["ms"] = round((time.time() - trace["at"]) * 1000)
        log.info("Alexa asked for %r on %s", data.get("accion"), echo)
        try:
            await self.hub.call_service("notify", "send_message", {"entity_id": [echo]}, {"message": text})
            trace["delivery"] = "notify"
        except Exception as error:  # noqa: BLE001 - nothing else can be told
            trace["delivery"] = "failed"
            log.warning("could not answer an Alexa scene (%s)", type(error).__name__)
        return text

    async def answer(self, data: dict[str, Any]) -> str:
        """Run the same action for an HA scene or the private skill. Only the caller speaks."""
        action = str(data.get("accion") or "").strip()
        work = self.actions.get(action)
        if work is None:
            text = "No sé hacer eso todavía."
        else:
            try:
                text = await work(data)
            except Unable as why:
                text = str(why)
            except Exception:  # noqa: BLE001 - said aloud rather than left in silence
                log.exception("Alexa's %s failed", action)
                text = "No he podido hacerlo: algo ha fallado en Atalaya."
        return text

    # -- the TV -------------------------------------------------------------------------------------

    def _tv(self, prefer: str | None = None) -> Any:
        """The TV to use: the one asked for, else the one with an Apple TV (the living room's)."""
        tvs = [item for item in self.toolbox.appliances() if item.kind == "tv"]
        chosen = next((item for item in tvs if prefer and item.id == prefer), None)
        chosen = chosen or next((item for item in tvs if item.roles.get("streamer")), None) or (tvs[0] if tvs else None)
        if chosen is None:
            raise Unable("No encuentro la tele.")
        return chosen

    async def active_series(self, data: dict[str, Any]) -> str:
        """Resolve the scene at activation time. Never redirect a pinned scene to a different show."""
        if self.daily is None:
            raise Unable("No está disponible la lista de series activas.")
        shows = self.daily.active_shows()
        if "titulo" in data:
            title = fold(data["titulo"]) if isinstance(data["titulo"], str) else ""
            if not title:
                raise Unable("Falta el título de la serie.")
            # A changing daily AI alias must never take over an existing shortcut.
            shows = [s for s in shows if fold(s.name) == title or same_title(title, s.name)]
            if len(shows) > 1:
                raise Unable("Hay varias series con ese nombre. Abre Atalaya y dime el título completo.")
        if not shows:
            raise Unable("No encuentro la serie en Seguir viendo.")
        return await self.resume({**data, "serie": shows[0].id})

    async def resume(self, data: dict[str, Any]) -> str:
        watching = self.toolbox.watching
        focus = paused_video(self.hub, self.toolbox.appliances(), time.time(), data.get("area"))
        if focus:
            player = focus.roles["streamer"]
            current = watching.playing_on(player)
            if not data.get("serie") or (current and current.id == data["serie"]):
                return await self._play(player)
        if data.get("serie"):
            show = watching.shows.get(str(data["serie"]))
            if not show:
                raise Unable("No encuentro esa serie en Seguir viendo.")
        else:
            shows = watching.recent(1)
            if not shows:
                raise Unable("No tengo nada en Seguir viendo.")
            show = shows[0]
        item = self._tv(show.tv)
        if not item.roles.get("streamer"):
            raise Unable("La tele no tiene un Apple TV con el que seguir viendo.")
        result = await watching.resume(item, show, "Alexa")
        if result.get("superseded"):
            raise Unable("Has cambiado de fuente.")
        if result.get("tv_on") is False:
            raise Unable("La tele aún no se ha encendido.")
        if result.get("box_shown") is False:
            raise Unable("La tele no recibe imagen del Apple TV.")
        return resumed_text(show, result.get("plays"))

    async def sleep(self, data: dict[str, Any]) -> str:
        try:
            minutes = int(float(data.get("minutos")))
        except (TypeError, ValueError):
            raise Unable("Dime en cuántos minutos apago la tele.") from None
        if not 1 <= minutes <= tv_mod.MAX_SLEEP_MINUTES:
            raise Unable(f"El temporizador va de 1 a {tv_mod.MAX_SLEEP_MINUTES} minutos.")
        item = self._tv()
        if (self.hub.states.get(item.roles["media"]) or {}).get("s") not in tv_mod.TV_ON_STATES:
            raise Unable("La tele ya está apagada.")  # a timer on a TV that is off is dropped at once
        timer = self.toolbox.sleep.set(item, minutes=minutes, actor="Alexa")
        when = datetime.fromtimestamp(timer["until"], self.toolbox.time_zone()).strftime("%H:%M")
        return f"La tele se apagará a las {when}."

    async def sleep_cancel(self, _data: dict[str, Any]) -> str:
        if self.toolbox.sleep.cancel(self._tv().id):
            return "Quito el temporizador: la tele se queda encendida."
        return "La tele no tenía temporizador."

    async def tv_state(self, _data: dict[str, Any]) -> str:
        state = (self.hub.states.get(self._tv().roles["media"]) or {}).get("s")
        if state in tv_mod.TV_ON_STATES:
            return "La tele está encendida."
        if state in {"off", "standby"}:
            return "La tele está apagada."
        return "No sé si la tele está encendida."

    async def hdmi(self, data: dict[str, Any]) -> str:
        media = self._tv().roles["media"]
        state = self.hub.states.get(media) or {}
        if state.get("s") not in tv_mod.TV_ON_STATES:
            raise Unable("La tele está apagada.")
        port = data.get("hdmi")
        listed = (state.get("a") or {}).get("source_list") or []
        matches = [s for s in listed if fold(s).replace(" ", "") == f"hdmi{port}"]
        if type(port) is not int or not 1 <= port <= 9 or len(matches) != 1:
            raise Unable("No veo esa entrada en la tele. Prueba con el nombre del dispositivo.")
        tv_mod.release_source(self.hub, media)
        await self.hub.call_service("media_player", "select_source", {"entity_id": [media]}, {"source": matches[0]})
        return f"Pongo HDMI {port}."

    async def power(self, data: dict[str, Any]) -> str:
        media = self._tv().roles["media"]
        on = data["accion"] == "tele_encender"
        if not on:
            tv_mod.release_source(self.hub, media)
        service = "turn_on" if on else "turn_off"
        await self.hub.call_service("media_player", service, {"entity_id": [media]}, {})
        return "Enciendo la tele." if on else "Apago la tele."

    async def mute(self, data: dict[str, Any]) -> str:
        media = self._tv().roles["media"]
        if (self.hub.states.get(media) or {}).get("s") not in tv_mod.TV_ON_STATES:
            raise Unable("La tele está apagada.")
        muted = data["accion"] == "tele_silenciar"
        await self.hub.call_service("media_player", "volume_mute", {"entity_id": [media]}, {"is_volume_muted": muted})
        return "Silencio la tele." if muted else "Activo el sonido de la tele."

    def app_named(self, name: str) -> str | None:
        """Only an unambiguous installed name, including a spoken «plus» or a split brand."""
        try:
            item, _ = self._box()
        except Unable:
            return None
        wanted = fold(name).replace(" ", "")
        matches = [
            app
            for app in tv_mod.apps(self.hub, item)
            if wanted in {fold(app).replace(" ", ""), fold(app.replace("+", " plus ")).replace(" ", "")}
        ]
        return matches[0] if wanted and len(matches) == 1 else None

    async def open_app(self, data: dict[str, Any]) -> str:
        item, _ = self._box()
        app = data.get("app")
        result = await tv_mod.open_app(self.hub, item, app, "Alexa")
        if result.get("superseded"):
            return "Has cambiado de fuente."
        if not result["tv_on"]:
            return "La tele aún no se ha encendido."
        if not result["box_shown"]:
            return "La tele no recibe imagen del Apple TV."
        if not app:
            return "Pongo el Apple TV."
        return f"Abro {app}." if result["app_open"] else f"He pedido al Apple TV que abra {app}."

    async def show_pc(self, _data: dict[str, Any]) -> str:
        pc = self._pc()
        if len(self.pcs.paired) > 1:
            raise Unable("Hay varios ordenadores. Elige uno en Atalaya.")
        result = await self.pcs.show(pc)
        if result.get("superseded"):
            return "Has cambiado de fuente."
        if result.get("wake_failed"):
            return "No he podido encender el ordenador."
        if not result.get("shown"):
            return "No he podido confirmar la entrada del ordenador."
        return "Pongo el ordenador en la tele."

    async def output(self, data: dict[str, Any]) -> str:
        output = str(data.get("salida") or "")
        result = await tv_mod.sound_output(self.hub, self._tv(), output, "Alexa")
        if not result["took"]:
            raise Unable("La tele no ha confirmado el cambio de sonido.")
        return "Sonido cambiado."

    async def press(self, data: dict[str, Any]) -> str:
        item, _ = self._box()
        await tv_mod.press(self.hub, item, str(data.get("tecla") or ""), "Alexa")
        return "Vale."

    async def volume(self, data: dict[str, Any]) -> str:
        media = self._tv().roles["media"]
        if (self.hub.states.get(media) or {}).get("s") not in tv_mod.TV_ON_STATES:
            raise Unable("La tele está apagada.")
        target = {"entity_id": [media]}
        step = data.get("paso")
        if step in ("volume_up", "volume_down"):
            await tv_volume_step(self.hub, media, step)
            return "Subo el volumen." if step == "volume_up" else "Bajo el volumen."
        percent = data.get("porcentaje")
        if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= 100:
            raise Unable("Dime un volumen entre cero y cien.")
        await self.hub.call_service("media_player", "volume_set", target, {"volume_level": percent / 100})
        return f"Ajusto el volumen de la tele al {percent} por ciento."

    async def skip(self, data: dict[str, Any]) -> str:
        seconds = data.get("segundos")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or not 0 < abs(seconds) <= 3600:
            raise Unable("Dime cuánto quieres adelantar o retroceder, hasta una hora.")
        item, streamer = self._box()
        position = tv_mod._position_now(self.hub.states.get(streamer))  # noqa: SLF001
        if position is None:
            raise Unable("No sé por dónde va el vídeo.")
        try:
            await tv_mod.seek(self.hub, item, position + seconds, "Alexa")
        except tv_mod.TvError as error:
            raise Unable("No se puede avanzar ni retroceder en este vídeo.") from error
        return "Adelanto." if seconds > 0 else "Retrocedo."

    def _box(self) -> tuple[Any, str]:
        item = self._tv()
        streamer = item.roles.get("streamer")
        if not streamer:
            raise Unable("La tele no tiene un Apple TV.")
        return item, streamer

    async def _episode(self, direction: str) -> str:
        item, streamer = self._box()
        if (self.hub.states.get(streamer) or {}).get("s") not in tv_mod.BOX_PLAYING:
            raise Unable("No hay nada puesto en el Apple TV.")
        if tv_mod.episode_changed_recently(item):
            return "Ya está puesto."
        result = await self.toolbox.watching.change_episode(item, direction, "Alexa")
        if result.get("how") == "already":
            return "Ya está puesto."
        if result.get("how") == "page":
            return "Abro la serie en el siguiente capítulo."
        if not result.get("changed"):
            raise Unable(
                "La app no ha pasado al siguiente capítulo."
                if direction == "next"
                else "La app no deja volver al capítulo anterior; lo dejo donde estaba."
            )
        return "Pongo el siguiente capítulo." if direction == "next" else "Pongo el capítulo anterior."

    async def next_episode(self, _data: dict[str, Any]) -> str:
        return await self._episode("next")

    async def previous_episode(self, _data: dict[str, Any]) -> str:
        return await self._episode("previous")

    async def pause(self, _data: dict[str, Any]) -> str:
        _item, streamer = self._box()
        if (self.hub.states.get(streamer) or {}).get("s") != "playing":
            raise Unable("No hay nada reproduciéndose en el Apple TV.")
        await self.hub.call_service("media_player", "media_pause", {"entity_id": [streamer]}, {})
        return "En pausa."

    async def _play(self, streamer: str) -> str:
        if (self.hub.states.get(streamer) or {}).get("s") != "paused":
            raise Unable("No hay nada en pausa en el Apple TV.")
        await self.hub.call_service("media_player", "media_play", {"entity_id": [streamer]}, {})
        return "Sigo."

    async def play(self, data: dict[str, Any]) -> str:
        focus = paused_video(self.hub, self.toolbox.appliances(), time.time(), data.get("area"))
        if focus:
            return await self._play(focus.roles["streamer"])
        item, streamer = self._box()
        if not visible_box(self.hub, item):
            raise Unable("El Apple TV no está en pantalla.")
        return await self._play(streamer)

    async def on_now(self, _data: dict[str, Any]) -> str:
        item, streamer = self._box()
        state = self.hub.states.get(streamer) or {}
        if state.get("s") not in tv_mod.BOX_PLAYING:
            raise Unable("No hay nada puesto en la tele.")
        return on_now_text(state, self.toolbox.watching.playing_on(streamer), tv_mod._position_now(state))  # noqa: SLF001

    async def wanted(self, _data: dict[str, Any]) -> str:
        return wanted_text(self.toolbox.watching.describe_wanted())

    async def news(self, _data: dict[str, Any]) -> str:
        return news_text(self.toolbox.watching.describe_tracked())

    # -- the house ----------------------------------------------------------------------------------

    async def check(self, _data: dict[str, Any]) -> str:
        if self.checkup is None:
            raise Unable("La revisión de la casa no está disponible.")
        return checkup_text(await self.checkup.run(fresh=True))

    async def spent(self, _data: dict[str, Any]) -> str:
        if self.spending is None:
            raise Unable("El gasto no está disponible.")
        report = await self.spending.report()
        return spending_text(report, report.get("gas"), datetime.now(self.toolbox.time_zone()))

    async def automatic(self, _data: dict[str, Any]) -> str:
        """Everything held by hand back to the house's automations (the page's «Volver al modo automático»)."""
        if self.autopilot is None:
            raise Unable("El modo automático no está disponible.")
        return automatic_text(await self.autopilot.resume("Alexa"))

    # -- the PC of the TV ---------------------------------------------------------------------------

    def _pc(self) -> str:
        paired = list(getattr(self.pcs, "paired", {}) or {})
        if self.pcs is None or not paired:
            raise Unable("No hay ningún PC conectado a la tele.")
        return paired[0]

    def _requested(self, data: dict[str, Any]) -> list[str] | None:
        try:
            return said_game(data.get("juego"), getattr(self.briefing, "catalog", GAMES))
        except EsportsError:
            raise Unable("No conozco ese juego. Puedes buscarlo en Esports en Atalaya.") from None

    def _briefs(self, data: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """The day's briefings asked for: of `juego`, or of every game followed."""
        if self.briefing is None:
            raise Unable("Los esports no están disponibles.")
        keys = self._requested(data)
        briefs = self.briefing.current(keys)
        if not briefs:
            raise Unable(
                f"Todavía no tengo el resumen de {self.briefing.catalog[keys[0]].name}."
                if keys
                else "Todavía no tengo el resumen de esports de hoy."
            )
        return briefs

    async def esports_briefing(self, data: dict[str, Any]) -> str:
        briefs = self._briefs(data)
        if not any(brief.get("spoken") for brief in briefs.values()):
            return esports_brief.today_said(briefs, self.briefing.clock(), self.briefing.zone())
        return esports_brief.briefing_said(briefs, self.briefing.clock())

    async def esports_today(self, data: dict[str, Any]) -> str:
        return esports_brief.today_said(self._briefs(data), self.briefing.clock(), self.briefing.zone())

    async def esports_results(self, data: dict[str, Any]) -> str:
        return esports_brief.results_said(self._briefs(data))

    async def esports_on(self, data: dict[str, Any]) -> str:
        """The broadcast of the match being played (as the briefing knows it), else the first stream live."""
        pc_id = self._pc()
        if self.esports is None:
            raise Unable("Los esports no están disponibles.")
        asked = self._requested(data)
        keys = asked or list(getattr(self.briefing, "games", None) or DEFAULT_GAMES)
        stream, key = None, keys[0]
        # The game with a match on comes first; then any with something live, in the house's order.
        playing = {k: self.briefing.on_air(k) for k in keys} if self.briefing is not None else {}
        for key in sorted(keys, key=lambda k: playing.get(k) is None):
            stream = await self.esports.pick(key, playing.get(key))
            if stream:
                break
        if not stream:
            what = getattr(self.briefing, "catalog", GAMES)[asked[0]].name if asked else "esports"
            raise Unable(f"Ahora no hay nada de {what} en directo.")
        try:
            await self.pcs.watch(pc_id, str(stream["url"]), "Alexa", shield=True)
        except Exception as error:  # noqa: BLE001 - the PC off or not answering
            log.info("Alexa could not put %s on: %s", stream.get("url"), error)
            raise Unable("No he podido ponerlo: el PC no responde.") from None
        if stream.get("match"):
            return f"Pongo en la tele {stream['name']}."
        name = stream.get("name") or getattr(self.briefing, "catalog", GAMES)[key].name
        return f"Pongo en la tele el directo de {name}."

    async def esports_replay(self, data: dict[str, Any]) -> str:
        """The last broadcast the official channels archived (of `juego`, or of any game followed), said
        without what happened in it."""
        pc_id = self._pc()
        if self.esports is None:
            raise Unable("Los esports no están disponibles.")
        asked = self._requested(data)
        keys = asked or list(getattr(self.briefing, "games", None) or DEFAULT_GAMES)
        found = []
        for key in keys:
            try:
                found += [(item, key) for item in (await self.esports.past(key)).get("items") or []]
            except Exception as error:  # noqa: BLE001 - a channel that does not answer leaves the others
                log.info("Alexa could not look %s's broadcasts up: %s", key, error)
        if not found:
            what = getattr(self.briefing, "catalog", GAMES)[asked[0]].name if asked else "esports"
            raise Unable(f"No encuentro emisiones anteriores de {what}.")
        item, key = max(found, key=lambda pair: pair[0]["start"])
        try:
            await self.pcs.watch(pc_id, str(item["url"]), "Alexa", shield=True)
        except Exception as error:  # noqa: BLE001 - the PC off or not answering
            log.info("Alexa could not put %s on: %s", item.get("url"), error)
            raise Unable("No he podido ponerlo: el PC no responde.") from None
        name = item.get("name") or getattr(self.briefing, "catalog", GAMES)[key].name
        return f"Pongo en la tele la última emisión de {name}."

    async def pc_back(self, _data: dict[str, Any]) -> str:
        pc_id = self._pc()
        try:
            await self.pcs.back(pc_id)
        except Exception as error:  # noqa: BLE001
            log.info("Alexa could not put the TV back: %s", error)
            raise Unable("No he podido dejar la tele como estaba.") from None
        return "Dejo la tele como estaba."
