"""Three carols of the public domain for the demo house: with chords, with a chorus sung again, and one to check."""

from __future__ import annotations

from typing import Any

from .music import from_text

_NIGHT = """
[C]Noche de paz, noche de amor,
[G]todo duerme en [C]derredor.
[F]Entre los astros que es[C]parcen su luz,
[F]bella anunciando al ni[C]ñito Jesús,
[G]brilla la estrella de [C]paz, [Am]
[C]brilla la es[G7]trella de [C]paz.

Noche de paz, noche de amor,
oye humilde el fiel pastor
coros celestes que anuncian salud,
gracias y glorias en gran plenitud,
por nuestro buen Redentor,
por nuestro buen Redentor.
"""

_FISH = """
[Em]La Virgen se está peinando
entre cor[B7]tina y cortina,
los cabellos son de oro
y el peine de plata [Em]fina.

Estribillo
[Em]Pero mira cómo beben
los peces en el [B7]río,
pero mira cómo beben
por ver al Dios na[Em]cido.
Beben y [Am]beben
y vuelven a be[Em]ber,
los peces en el [B7]río
por ver a Dios na[Em]cer.

La Virgen lava pañales
y los tiende en el romero,
los pajarillos cantando
y el romero floreciendo.

Estribillo
"""

_HATOR = """
Estribillo
[D]Hator, hator mu[A7]til etxe[D]ra,
gaztaina xi[A7]melak ja[D]tera,
Gabon [G]gaua ospa[D]tutzeko
aitaren [A7]ta amaren on[D]doan.

[D]Ikusiko duk [G]aita ba[D]rrezka,
amaren [A7]poz atsegi[D]nez.
"""


def demo_songs() -> list[dict[str, Any]]:
    found = []
    for title, author, text in (
        ("Noche de paz", "Franz X. Gruber", _NIGHT),
        ("Los peces en el río", "Tradicional", _FISH),
        ("Hator, hator", "Tradicional vasca", _HATOR),
    ):
        found.append({"title": title, "author": author, "capo": 0, "sections": from_text(text)})
    found[2]["sections"][1]["lines"][0]["chords"][1]["doubt"] = True
    return found
