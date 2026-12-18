"""Spanish orders from the authenticated skill. Leave conditions and compound requests to chat."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from .alexa_bridge import Bridge, Unable
from .alexa_model import SERIES_LIMIT, VERBS
from .alexa_remote import command_of, fold, number
from .alexa_titles import possibly_title, same_title, short_title
from .tools import CHAT, Context, ToolError
from .viewer import Viewer
from .watching import MAX_SHOWS

# The old model can hand us «que me ponga …» in FraseQue, the new one «pon …» in FrasePon.
_VERB = {fold(form): fold(word) for _, word, orders, after_que, _ in VERBS for form in (*orders, *after_que)}
_TEST = re.compile(
    r"(?:dime )?(?:si )?(?:me (?:oyes?|escuchas?)|estas ahi|funcionas?|estas conectado)|"
    r"prueba de (?:voz|conexion)|probando(?: (?:uno dos tres|1 2 3|123))?|esto es una prueba"
)
_TV = r"(?:la )?(?:tele|television|tv)"
_QUESTIONS = {
    "tele_estado": rf"(?:si )?(?:esta (?:encendida|apagada) {_TV}|(?:esta )?{_TV} (?:esta )?(?:encendida|apagada))",
    "que_ponen": r"(?:que (?:ponen|estamos viendo|estoy viendo|hay puesto)(?: en la tele)?|"
    r"cuanto (?:le )?queda (?:al|del) (?:capitulo|episodio))",
    "gasto": r"cuanto (?:llevamos gastado|hemos gastado|llevo gastado|he gastado)(?: este mes)?",
    "mi_lista": r"(?:lee mi lista|que tengo en mi lista)",
    "que_hay_nuevo": r"(?:que hay nuevo en mis series|hay (?:capitulos|episodios) nuevos)",
    "esports_hoy": r"que (?:partidos de )?esports hay hoy",
}
_ACTIONS = {
    "modo_automatico": r"(?:activa|pon) (?:el )?modo automatico|vuelve al modo automatico",
    "seguir_viendo": r"(?:pon )?seguir viendo|sigue viendo|pon (?:la serie )?mi serie actual|"
    r"(?:pon|sigue(?: con)?) lo que (?:estaba|estabamos) viendo",
    "revisar_casa": r"revisa la casa",
    "tele_dormir_cancelar": r"(?:cancela|quita) el temporizador de la tele",
    "tele_encender": rf"(?:enciende|prende) {_TV}",
    "tele_apagar": rf"apaga {_TV}",
    "tele_silenciar": rf"(?:silencia|quita (?:el )?sonido de|quita (?:el )?volumen de) {_TV}",
    "tele_escuchar": rf"(?:(?:activa|pon|devuelve) (?:el )?sonido de|quita (?:el )?silencio de) {_TV}",
    "tele_app": rf"(?:(?:pon|abre|enciende) (?:el )?|cambia (?:a |al ))apple tv(?: en {_TV})?",
    "tele_pc": rf"(?:pon (?:el )?|cambia (?:a |al ))(?:pc|ordenador)(?: en {_TV})?",
}
_APP = re.compile(rf"(?:abre|pon|cambia a) (?:la (?:app|aplicacion)(?: de)? )?(.+?)(?: en (?:{_TV}|el apple tv))?")
_HDMI = re.compile(rf"(?:pon|cambia a) (?:la entrada |el )?h ?d ?m ?i ?(\w+)(?: en {_TV})?")
_OUTPUTS = {
    "tv_speaker": r"(?:los )?altavoces de la (?:tele|television|tv)",
    "external_arc": r"(?:la )?barra de sonido",
    "bt_soundbar": r"(?:los )?(?:auriculares|cascos)(?: bluetooth)?",
}
_KEYS = {
    "arriba": "up",
    "abajo": "down",
    "izquierda": "left",
    "derecha": "right",
    "inicio": "home",
    "menu": "menu",
    "atras": "menu",
    "aceptar": "select",
    "ok": "select",
}
_TIMER = re.compile(r"apaga la (?:tele|television|tv) (?:en|dentro de) (.+) minutos?")
_VOLUME = re.compile(r"(?:pon|ajusta) (?:el )?volumen de la (?:tele|television|tv) (?:a|al|en) (.+?)(?: por ciento)?")
_LIGHT = re.compile(r"(enciende|apaga) (?:la luz|las luces) (?:de la |del? |en el |en la )(.+)")
_WATCH = re.compile(
    r"(?:(?:pon|quiero ver|ver|sigue con|(?:quiero )?seguir viendo|sigue viendo|sigue) "
    r"(?:la serie )?|(?:la )?serie )(.+?)"
    rf"(?: en (?:{_TV}|el apple tv)| por donde (?:ibamos|iba|lo dejamos|nos quedamos))?"
)
_CHECK = re.compile(r"(?:dime )?(?:si )?(?:re)?conoces? la serie (.+)")
_CURRENT_SERIES = re.compile(
    rf"pon (?:la serie )?(?:mi serie actual|mi serie|la serie|la ultima serie)(?: en (?:{_TV}|el apple tv))?"
)


def normalized(said: str) -> str:
    words = fold(said).removeprefix("por favor ").removesuffix(" por favor")
    words = re.sub(r"^(?:(?:dile|pidele|pide) a atalaya que |(?:pregunta|preguntale) a atalaya )", "", words)
    phrase = words.removeprefix("que ").removeprefix("me ").removeprefix("nos ")
    phrase = re.sub(r"^(?:puedes|podrias|puede|podria) (?:me |nos )?", "", phrase)
    if words.startswith(("me pones ", "nos pones ")):
        return "pon " + phrase.removeprefix("pones ")
    verb, space, rest = phrase.partition(" ")
    return _VERB[verb] + space + rest if verb in _VERB else words


def scene(words: str) -> dict[str, Any] | None:
    for action, pattern in _QUESTIONS.items():
        if re.fullmatch(pattern, words.removeprefix("dime ")):
            return {"accion": action}
    for action, pattern in _ACTIONS.items():
        if re.fullmatch(pattern, words):
            return {"accion": action}
    for output, name in _OUTPUTS.items():
        if re.fullmatch(rf"(?:pon|cambia) (?:el )?(?:sonido|audio) de {_TV} (?:a|en|por) {name}", words):
            return {"accion": "tele_sonido", "salida": output}
    keypress = re.fullmatch(rf"(?:pulsa|pulse|presiona|presione) (\w+) en (?:{_TV}|el apple tv)", words)
    if keypress and (key := _KEYS.get(keypress[1])):
        return {"accion": "tele_tecla", "tecla": key}
    if (match := _HDMI.fullmatch(words)) and (port := number(match[1])) is not None and 1 <= port <= 9:
        return {"accion": "tele_entrada", "hdmi": port}
    if (match := _TIMER.fullmatch(words)) and (minutes := number(match[1])) is not None:
        return {"accion": "tele_dormir", "minutos": minutes}
    if (match := _VOLUME.fullmatch(words)) and (percent := number(match[1])) is not None:
        return {"accion": "tele_volumen", "porcentaje": percent}
    if re.fullmatch(r"apaga la (?:tele|television|tv) en media hora", words):
        return {"accion": "tele_dormir", "minutos": 30}
    if not re.search(r"\b(musica|cancion|audio|sonido)\b", words) and (command := command_of(words)):
        action = {
            "pause": "pausa",
            "play": "reanudar",
            "next_episode": "siguiente_capitulo",
            "previous_episode": "capitulo_anterior",
        }.get(command[0])
        if action:
            return {"accion": action}
        if command[0] in ("forward", "back") and command[1]:
            return {"accion": "tele_saltar", "segundos": command[1] if command[0] == "forward" else -command[1]}
        if command[0] in ("volume_up", "volume_down"):
            return {"accion": "tele_volumen", "paso": command[0]}
    return None


def action_for(bridge: Bridge, words: str, series_id: str | None = None) -> dict[str, Any] | None:
    if series_id:
        return {"accion": "seguir_viendo", "serie": series_id}
    if data := scene(words):
        return data
    if match := _APP.fullmatch(words):
        name = match[1]
        if name == "tv" or re.search(r"\b(?:y|luego|despues|cuando|antes|si|excepto|sin|no)\b", name):
            return None
        if app := bridge.app_named(name):
            return {"accion": "tele_app", "app": app}
    return None


@dataclass(frozen=True)
class SeriesOrder:
    play: str | None = None
    confirm: str | None = None
    reply: str | None = None
    listen: bool = False


def _similar(left: str, right: str) -> bool:
    """Only for a question. Even a very close title must not be played on this evidence."""
    return (
        min(len(left), len(right)) >= 5
        and abs(len(left) - len(right)) <= 2
        and SequenceMatcher(None, left, right, autojunk=False).ratio() >= 0.80
    )


def series_order(bridge: Bridge, said: str, *, suggestions: bool) -> SeriesOrder | None:
    words = normalized(said)
    if _CURRENT_SERIES.fullmatch(words):
        candidates = bridge.daily.active_shows() if bridge.daily else bridge.toolbox.watching.recent(MAX_SHOWS)
        current = next((s for s in candidates if s.series), None)
        if current:
            return SeriesOrder(play=current.id)
        return SeriesOrder(reply="No tengo ninguna serie en Seguir viendo.")
    check = _CHECK.fullmatch(words)
    request = check or _WATCH.fullmatch(words)
    if not request or scene(words):
        return None
    title = request[1]
    # The video category in the Echo history can add another «pon» before the actual order.
    if not check and words.startswith("pon pon "):
        title = title.removeprefix("pon ").removeprefix("la serie ")
    shows = [s for s in bridge.toolbox.watching.recent(MAX_SHOWS) if s.series]
    # Prefer the full title, then the part before a subtitle. Never play a guessed substring.
    matches = [show for show in shows if fold(show.name) == title]
    if bridge.daily:
        shows = bridge.daily.active_shows()
    if not matches:
        matches = [show for show in shows if same_title(title, show.name)]
    if len(matches) > 1:
        return SeriesOrder(reply="Hay varias series con ese nombre. Dime el título completo.", listen=True)
    if check:
        return SeriesOrder(
            reply=f"Sí, reconozco {matches[0].name} en Seguir viendo."
            if matches
            else "No la encuentro en Seguir viendo."
        )
    if matches:
        return SeriesOrder(play=matches[0].id)
    if not re.search(r"\b(?:y|luego|despues|cuando|antes|si|excepto|sin|no)\b", title):
        close = [
            s
            for s in shows[:SERIES_LIMIT]
            if possibly_title(title, s.name)
            or _similar(title, fold(s.name))
            or _similar(title, fold(short_title(s.name)))
        ]
        if close and not suggestions:
            return SeriesOrder(reply="Dime el nombre completo de la serie.", listen=True)
        if len(close) == 1:
            return SeriesOrder(confirm=close[0].id, reply=f"¿Quieres ver {close[0].name}?", listen=True)
        if close:
            return SeriesOrder(reply="Hay varias series parecidas. Dime el título completo.", listen=True)
    return None


async def video_request(bridge: Bridge, words: str, area: str | None) -> str | None:
    """A passive Echo event cannot answer a clarification. Avoid a second spoken answer or a guessed search."""
    order = series_order(bridge, words, suggestions=False)
    if not order:
        if bridge.daily and bridge.daily.resolve(normalized(words)):
            return "title_unclear"
        return None
    if not order.play:
        return "title_unclear" if order.listen else None
    screens = [tv for tv in bridge.toolbox.appliances() if tv.kind == "tv" and tv.roles.get("streamer")]
    if not area or len(screens) != 1 or (bridge.hub.entities.get(screens[0].roles["media"]) or {}).get("area") != area:
        return "no_player"
    try:
        async with asyncio.timeout(45):
            await bridge.resume({"serie": order.play, "area": area})
    except (TimeoutError, Unable):
        return "error"
    return "series_play"


async def direct(bridge: Bridge | None, said: str, *, action: dict[str, Any] | None) -> str | None:
    """Return None only before any action has been attempted. Never retry a failed action via chat."""
    words = normalized(said)
    if _TEST.fullmatch(words):
        return "Sí, te oigo. Soy Atalaya."
    if bridge is None:
        return None
    if action:
        return await bridge.answer(action)
    if re.fullmatch(
        r"(?:lee |dime )?(?:la lista de la compra|que (?:hay|queda|tengo) en la lista de la compra)", words
    ):
        return bridge.toolbox.shopping.summary("es")
    if match := _LIGHT.fullmatch(words):
        hub = bridge.hub
        # Some HA installations have both an empty «Salón» and a populated «Sala de estar».
        names = {"salon", "sala de estar", "living room"}
        wanted = names if match[2] in names else {match[2]}
        areas = {
            entry.get("area")
            for key, entry in hub.entities.items()
            if key.startswith("light.") and not entry.get("hidden") and not entry.get("category")
        }
        rooms = [a for a in hub.areas if a["id"] in areas and wanted.intersection({fold(a["name"]), fold(a["id"])})]
        if len(rooms) > 1:
            return "Hay varias habitaciones con ese nombre. Dime el nombre de la luz."
        if not rooms:
            return None
        room = rooms[0]
        if not any(
            key.startswith("light.")
            and entry.get("area") == room["id"]
            and not entry.get("hidden")
            and (hub.states.get(key) or {}).get("s") in {"on", "off"}
            for key, entry in hub.entities.items()
        ):
            return "Las luces de esa habitación no están disponibles."
        on = match[1] == "enciende"
        args = {"domain": "light", "service": "turn_on" if on else "turn_off", "area_id": [room["id"]]}
        try:
            await bridge.toolbox.run("call_service", args, Context(hub, Viewer(address="alexa"), CHAT, "Alexa"))
        except ToolError:
            return "No he podido confirmar el cambio de luces."
        return f"Luces de {room['name']} {'encendidas' if on else 'apagadas'}."
    return None
