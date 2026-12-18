"""Spoken titles. The same small reference vocabulary goes to every installation.

The public model never reads the house's library. A name from this list can
only select a real show in the local library. A likely mishearing can never
start playback on its own.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Title:
    name: str
    aliases: tuple[str, ...] = ()
    # Ambiguous words are for a local question only, never Alexa synonyms.
    check: tuple[str, ...] = ()


TITLES = (
    Title(
        "Frieren",
        ("Sousou no Frieren", "Frieren más allá del final del viaje", "Frieren tras finalizar el viaje", "Frie Ren"),
        ("friren", "fríen", "free ren", "frier en", "fire", "fire en", "fiebre"),
    ),
    Title("One Piece", ("Wan Pis", "Uan Pis")),
    Title("Solo Leveling", ("Solo Levelin",)),
    Title("Ataque a los titanes", ("Attack on Titan", "Shingeki no Kyojin")),
    Title("Demon Slayer", ("Guardianes de la noche", "Kimetsu no Yaiba")),
    Title("Jujutsu Kaisen", ("Yuyutsu Kaisen", "Jujutsu Kaisen Guerra de hechiceros")),
    Title("Los diarios de la boticaria", ("The Apothecary Diaries", "Kusuriya no Hitorigoto", "La boticaria")),
    Title("Spy x Family", ("Spy Family", "Spy por Family")),
    Title("Fullmetal Alchemist Brotherhood", ("Full Metal Alchemist Brotherhood",)),
    Title("My Hero Academia", ("Boku no Hero Academia",)),
    Title("One Punch Man", ("Wan Panch Man",)),
    Title("Haikyu", ("Haikyuu",)),
    Title("Naruto Shippuden", ("Naruto Shipuden",)),
    Title("Dragon Ball", ("Bola de dragón",)),
    Title("Mazmorra trágame", ("Delicious in Dungeon", "Dungeon Meshi")),
    Title("Chainsaw Man", ("El hombre motosierra",)),
    Title("Juego de tronos", ("Game of Thrones",)),
    Title("La casa del dragón", ("House of the Dragon",)),
    Title("Separación", ("Severance",)),
    Title("La casa de papel", ("Money Heist",)),
    Title("El juego del calamar", ("Squid Game",)),
    Title("Miércoles", ("Wednesday",)),
    Title("Stranger Things", ("Estranger Zings",)),
    Title("The Last of Us", ("De Last of As",)),
    Title("Breaking Bad", ("Breikin Bad",)),
    Title("The Office", ("Di Ofis",)),
)


def _key(text: str) -> str:
    # Keep letters in non-Latin titles. Never remove an initial "Echo" or "Alexa" from a title.
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


_BY_NAME = {_key(word): entry for entry in TITLES for word in (entry.name, *entry.aliases)}
# Easy Spanish alternatives for the open speech slot. Keep these out of the Amazon model.
_BY_NAME["la elfa"] = _BY_NAME["frieren"]
_BY_NAME["de la elfa"] = _BY_NAME["frieren"]


def short_title(title: str) -> str:
    return re.split(r":|\s+[–—-]\s+", title, maxsplit=1)[0].strip()


def vocabulary(title: str) -> Title | None:
    return _BY_NAME.get(_key(title)) or _BY_NAME.get(_key(short_title(title)))


def spoken_names(title: str) -> set[str]:
    entry = vocabulary(title)
    return {name for name, known in _BY_NAME.items() if known == entry}


def same_title(words: str, title: str) -> bool:
    """Only whole names and known translations. Substring hits can point to a different series."""
    key = _key(words)
    if key and key == _key(short_title(title)):
        return True
    entry = _BY_NAME.get(key)
    return entry is not None and entry == vocabulary(title)


def possibly_title(words: str, title: str) -> bool:
    entry = vocabulary(title)
    return bool(entry and _key(words) in {_key(w) for w in entry.check})
