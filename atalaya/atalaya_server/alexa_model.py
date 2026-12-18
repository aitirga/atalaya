"""Spanish interaction model for the private skill and decoding for both generations of the model."""

from __future__ import annotations

import re
from typing import Any

from .alexa_titles import TITLES, short_title

INVOCATION = "atalaya"
SLOT = "frase"
MAX_WORDS = 300
FREE = "FraseLibre"
SERIES = "VerSerie"
CHECK_SERIES = "PruebaSerie"
SERIES_LIMIT = 12
TITLE = "titulo"
TITLE_TYPE = "AMAZON.TVSeries"
PROMPT = "Elicit.Slot.FraseLibre.frase"
HELLO = "Dime."
HELP = "Puedes decir pon el siguiente capítulo, apaga las luces del salón o cuánto llevamos gastado este mes."
NOT_UNDERSTOOD = "No te he entendido. Prueba con pon el siguiente capítulo o dime si me oyes."

# What an order starts with: (intent, the word put back before what the slot caught, as an order, after «que»,
# whether it is also said alone). «Alexa, dile a Atalaya que ponga Frieren» reaches the skill as «ponga Frieren»
# (2026-12-08: with only «pon» in the model Alexa answered for itself), so each verb is there in both forms.
VERBS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...], bool], ...] = (
    (
        "Pon",
        "pon",
        ("pon", "ponme", "ponnos", "poner", "reproduce", "reproducir"),
        ("ponga", "pongas", "reproduzca", "reproduzcas"),
        False,
    ),
    ("Dime", "dime", ("dime", "dinos", "dame"), ("diga", "digas", "dé"), False),
    ("Enciende", "enciende", ("enciende", "encender"), ("encienda", "enciendas"), False),
    ("Apaga", "apaga", ("apaga", "apagar"), ("apague", "apagues"), False),
    ("Sube", "sube", ("sube", "subir"), ("suba", "subas"), False),
    ("Baja", "baja", ("baja", "bajar"), ("baje", "bajes"), False),
    ("Quita", "quita", ("quita",), ("quite", "quites"), False),
    ("Pausa", "pausa", ("pausa", "para", "pausar", "detén"), ("pause", "pauses", "pare", "pares", "detenga"), True),
    (
        "Sigue",
        "sigue",
        ("sigue", "continúa", "reanuda", "reanudar", "continuar", "seguir", "retoma"),
        ("siga", "sigas", "continúe", "continúes", "reanude", "reanudes", "retome"),
        True,
    ),
    ("Adelanta", "adelanta", ("adelanta", "avanza"), ("adelante", "avance"), False),
    ("Retrocede", "retrocede", ("retrocede", "rebobina"), ("retroceda", "rebobine"), False),
    ("Busca", "busca", ("busca", "búscame", "buscar"), ("busque", "busques"), False),
    ("Anade", "añade", ("añade", "apunta", "agrega", "añadir"), ("añada", "añadas", "apunte", "agregue"), False),
    ("Avisa", "avisa", ("avisa",), ("avise", "avises"), False),
    ("Abre", "abre", ("abre", "abrir"), ("abra", "abras"), False),
    ("Cierra", "cierra", ("cierra", "cerrar"), ("cierre", "cierres"), False),
    ("Cambia", "cambia", ("cambia",), ("cambie", "cambies"), False),
    ("Activa", "activa", ("activa", "activar"), ("active", "actives"), False),
    ("Desactiva", "desactiva", ("desactiva", "desactivar"), ("desactive", "desactives"), False),
    ("Manda", "manda", ("manda", "envía"), ("mande", "envíe"), False),
    ("Limpia", "limpia", ("limpia", "aspira"), ("limpie", "aspire"), False),
    ("Revisa", "revisa", ("revisa", "mira", "comprueba"), ("revise", "mire", "compruebe"), False),
    ("Lee", "lee", ("lee", "léeme"), ("lea", "leas"), False),
    ("Cuenta", "cuéntame", ("cuéntame", "cuenta"), ("cuente", "cuentes"), False),
    ("Calienta", "precalienta", ("precalienta",), ("precaliente",), False),
    ("Programa", "programa", ("programa",), ("programe", "programes"), False),
    ("Recuerda", "recuerda", ("recuerda", "recuérdame"), ("recuerde", "recuerdes"), False),
    ("Silencia", "silencia", ("silencia",), ("silencie", "silencies"), False),
    ("Deja", "deja", ("deja",), ("deje", "dejes"), False),
    ("Calentar", "calienta", ("calienta",), ("caliente",), False),
    ("Salta", "salta", ("salta", "saltar"), ("salte", "saltes"), False),
    ("Pasa", "pasa", ("pasa", "pásame"), ("pase", "pases"), False),
    ("Vuelve", "vuelve", ("vuelve", "volver"), ("vuelva", "vuelvas"), False),
    ("Ver", "ver", ("ver",), ("vea",), False),
    ("Ve", "ve", ("ve",), ("vaya",), False),
    ("Cancela", "cancela", ("cancela",), ("cancele", "canceles"), False),
    ("Guarda", "guarda", ("guarda",), ("guarde",), False),
    ("Borra", "borra", ("borra", "elimina"), ("borre", "elimine"), False),
    ("Reduce", "reduce", ("reduce",), ("reduzca",), False),
    ("Ajusta", "ajusta", ("ajusta",), ("ajuste",), False),
    ("Haz", "haz", ("haz",), ("haga", "hagas"), False),
)
# What a question or a wish starts with: (intent, the word put back, the ways it is said).
OTHERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Que", "que", ("que", "qué")),
    ("PorQue", "por qué", ("por qué",)),
    ("AQue", "a qué", ("a qué",)),
    ("Quiero", "quiero", ("quiero", "queremos", "quiera", "queramos")),
    ("Cuanto", "cuánto", ("cuánto", "cuánta", "cuántos", "cuántas")),
    ("Como", "cómo", ("cómo",)),
    ("Donde", "dónde", ("dónde",)),
    ("Cuando", "cuándo", ("cuándo",)),
    ("Cual", "cuál", ("cuál", "cuáles")),
    ("Quien", "quién", ("quién",)),
    ("Si", "si", ("si",)),
    ("Me", "me", ("me",)),
    ("Nos", "nos", ("nos",)),
    ("Se", "se", ("se",)),
    ("Le", "le", ("le",)),
    ("Puede", "puedes", ("puedes", "puede", "podrías", "podría")),
    ("Esta", "está", ("está",)),
    ("Estan", "están", ("están",)),
    ("Falta", "falta", ("falta",)),
    ("Tiene", "tiene", ("tiene",)),
    ("Necesito", "necesito", ("necesito",)),
    ("Hay", "hay", ("hay",)),
)


def _intents() -> dict[str, tuple[str, tuple[str, ...]]]:
    """intent -> (the word put back before what the slot caught, the ways it is said)."""
    found: dict[str, tuple[str, tuple[str, ...]]] = {}
    for key, word, orders, after_que, alone in VERBS:
        samples = [f"{form} {{frase}}" for form in (*orders, *after_que)]
        samples += [f"que {form} {{frase}}" for form in after_que]
        if key in {"Pon", "Dime", "Busca", "Lee", "Cuenta", "Avisa", "Recuerda", "Pasa", "Anade", "Manda"}:
            samples += [f"{pronoun} {form} {{frase}}" for pronoun in ("me", "nos") for form in after_que]
        if key == "Pon":
            samples += ["me pones {frase}", "nos pones {frase}", "puedes poner {frase}", "podrías poner {frase}"]
        if alone:
            samples += [*orders, *after_que, *(f"que {form}" for form in after_que)]
        found[f"Frase{key}"] = (word, tuple(samples))
    for key, word, ways in OTHERS:
        found[f"Frase{key}"] = (word, tuple(f"{way} {{frase}}" for way in ways))
    return found


INTENTS = _intents()


# Fixed utterances need no SearchQuery slot. Do not infer an action from a missing required value.
SHORT = {
    "SiguienteCapitulo": (
        "siguiente capítulo",
        [
            "siguiente",
            "siguiente capítulo",
            "siguiente episodio",
            "capítulo siguiente",
            "episodio siguiente",
            "el siguiente capítulo",
            "el siguiente episodio",
        ],
    ),
    "AnteriorCapitulo": (
        "capítulo anterior",
        [
            "anterior",
            "capítulo anterior",
            "episodio anterior",
            "anterior capítulo",
            "anterior episodio",
            "el capítulo anterior",
            "el episodio anterior",
        ],
    ),
    "PruebaVoz": (
        "prueba de voz",
        ["prueba de voz", "prueba de conexión", "me oyes", "me escuchas", "me oye", "me escucha", "estás ahí"],
    ),
}
FREE_SAMPLES = ["escucha", "una orden", "tengo una pregunta", "escucha {frase}", "por favor {frase}", "orden {frase}"]


def series_samples() -> list[str]:
    """The TV-specific forms can use title hints. Bare «pon …» remains open to non-TV orders."""
    return [
        "la serie {titulo}",
        "serie {titulo}",
        "seguir viendo {titulo}",
        "sigue viendo {titulo}",
        "quiero seguir viendo {titulo}",
        "ver la serie {titulo}",
        "quiero ver la serie {titulo}",
        "sigue con la serie {titulo}",
        "siga con la serie {titulo}",
        "que siga con la serie {titulo}",
        "continúa con la serie {titulo}",
        "continúe con la serie {titulo}",
        "que continúe con la serie {titulo}",
        *[
            f"{verb} {what}"
            for verb in (
                "pon",
                "ponme",
                "ponga",
                "pongas",
                "me ponga",
                "nos ponga",
                "reproduce",
                "reproduzca",
                "que ponga",
                "que me ponga",
                "que nos ponga",
                "que reproduzca",
            )
            for what in (
                "la serie {titulo}",
                "{titulo} en la tv",
                "{titulo} en la tele",
                "{titulo} en la televisión",
                "{titulo} por donde íbamos",
            )
        ],
    ]


def series_directive(titles: list[str]) -> dict[str, Any]:
    """A temporary vocabulary for this Alexa user. Only names, never show IDs or viewing progress."""
    values = []
    used: set[str] = set()
    for title in titles[:SERIES_LIMIT]:
        # Avoid punctuation in the spoken form. Include a short form before a subtitle.
        full = " ".join(re.findall(r"[^\W_]+", title))
        short = " ".join(re.findall(r"[^\W_]+", short_title(title)))
        if not full or len(full) > 90 or full.casefold() in used:
            continue
        name: dict[str, Any] = {"value": full}
        used.add(full.casefold())
        if short and short.casefold() not in used:
            name["synonyms"] = [short]
            used.add(short.casefold())
        values.append({"id": f"serie{len(values)}", "name": name})
    directive: dict[str, Any] = {"type": "Dialog.UpdateDynamicEntities", "updateBehavior": "CLEAR"}
    if values:
        directive.update(updateBehavior="REPLACE", types=[{"name": TITLE_TYPE, "values": values}])
    return directive


def elicit_order() -> dict[str, Any]:
    """Ask for a whole utterance, including after a launch without an originating intent."""
    return {
        "type": "Dialog.ElicitSlot",
        "slotToElicit": SLOT,
        "updatedIntent": {
            "name": FREE,
            "confirmationStatus": "NONE",
            "slots": {SLOT: {"name": SLOT, "confirmationStatus": "NONE"}},
        },
    }


def interaction_model() -> dict[str, Any]:
    """The JSON editor expects one carrier per SearchQuery, except during slot elicitation."""
    intents: list[dict[str, Any]] = [
        {"name": name, "samples": []}
        for name in (
            "AMAZON.CancelIntent",
            "AMAZON.HelpIntent",
            "AMAZON.StopIntent",
            "AMAZON.NavigateHomeIntent",
            "AMAZON.FallbackIntent",
            "AMAZON.YesIntent",
            "AMAZON.NoIntent",
        )
    ]
    slot = {"name": SLOT, "type": "AMAZON.SearchQuery"}
    for name, (_word, samples) in INTENTS.items():
        intents.append({"name": name, "slots": [dict(slot)], "samples": list(samples)})
    for name, (_word, samples) in SHORT.items():
        intents.append({"name": name, "samples": list(samples)})
    intents.append({"name": FREE, "slots": [{**slot, "samples": ["{frase}"]}], "samples": FREE_SAMPLES})
    intents.append({"name": SERIES, "slots": [{"name": TITLE, "type": TITLE_TYPE}], "samples": series_samples()})
    intents.append(
        {
            "name": CHECK_SERIES,
            "slots": [{"name": TITLE, "type": TITLE_TYPE}],
            "samples": [
                f"{prefix} la serie {{titulo}}"
                for prefix in (
                    "reconoces",
                    "reconoce",
                    "si reconoces",
                    "si reconoce",
                    "conoces",
                    "conoce",
                    "me diga si reconoce",
                    "que me diga si reconoce",
                    "dime si reconoces",
                )
            ],
        }
    )
    dialog_slot = {
        **slot,
        "confirmationRequired": False,
        "elicitationRequired": True,
        "prompts": {"elicitation": PROMPT},
    }
    return {
        "interactionModel": {
            "languageModel": {
                "invocationName": INVOCATION,
                "intents": intents,
                "types": [
                    {
                        "name": TITLE_TYPE,
                        "values": [
                            {"name": {"value": "mi serie actual"}},
                            *[{"name": {"value": title.name, "synonyms": list(title.aliases)}} for title in TITLES],
                        ],
                    }
                ],
            },
            "dialog": {
                "delegationStrategy": "SKILL_RESPONSE",
                "intents": [{"name": FREE, "confirmationRequired": False, "prompts": {}, "slots": [dialog_slot]}],
            },
            "prompts": [{"id": PROMPT, "variations": [{"type": "PlainText", "value": HELLO}]}],
        }
    }


def words_of(request: dict[str, Any]) -> str | None:
    """Decode a simple slot without turning an empty or malformed one into a different order."""
    intent = request.get("intent") or {}
    name = str(intent.get("name") or "")
    if name in SHORT:
        return SHORT[name][0]
    found = INTENTS.get(name)
    if found is None and name not in (FREE, SERIES, CHECK_SERIES):
        return None
    slots = intent.get("slots", {})
    slot = slots.get(TITLE if name in (SERIES, CHECK_SERIES) else SLOT, {}) if isinstance(slots, dict) else None
    if not isinstance(slot, dict) or slot.get("confirmationStatus") == "DENIED":
        return None
    value = slot.get("value")
    if "slotValue" in slot:
        simple = slot["slotValue"]
        if not isinstance(simple, dict) or simple.get("type") != "Simple":
            return None
        value = simple.get("value")
    if value is not None and not isinstance(value, str):
        return None
    rest = re.sub(r"\s+", " ", value or "").strip()
    if not rest:
        return found[0] if found and found[0] in found[1] else None
    if name in (SERIES, CHECK_SERIES):
        # Keep the spoken title. Never act on the nearest suggested series just because Alexa returned one.
        prefix = "pon" if name == SERIES else "reconoces"
        return f"{prefix} la serie {rest}" if len(rest) <= 120 else None
    words = f"{found[0]} {rest}" if found else rest
    return words if len(words) <= MAX_WORDS else None
