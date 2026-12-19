"""Mirror photos of the body, kept for a progress video later and never served back by Atalaya.

Each Frente or Perfil photo taken in Nutrition's body scan arrives here as it is taken and is written to
`<data>/nutrition/physique/<person>/<date>_<time>_<side>.jpg`. Nothing lists, shows or downloads them:
they leave the add-on only with a Home Assistant backup or by copying the folder.
"""

import base64
import binascii
import io
import os
from datetime import datetime
from pathlib import Path

from PIL import Image

from .records import require

SIDES = ("frente", "perfil")
PREFIX = "data:image/jpeg;base64,"
LIMIT = 6_000_000  # bytes of JPEG, well above a 1920×1440 frame


def keep(folder: Path, person: str, image, side, moment: datetime) -> Path:
    """Check one JPEG data URL and write it as a private file named after the moment it was taken."""
    require(side in SIDES and isinstance(image, str) and image.startswith(PREFIX), "Foto no válida")
    require(len(image) - len(PREFIX) <= LIMIT * 4 // 3 + 4, "Foto demasiado grande")
    try:
        data = base64.b64decode(image[len(PREFIX) :], validate=True)
    except binascii.Error as exc:
        raise ValueError("Foto no válida") from exc
    with Image.open(io.BytesIO(data)) as picture:
        require(picture.format == "JPEG" and min(picture.size) >= 200, "Foto no válida")
        picture.verify()
    album = folder / "physique" / person.removeprefix("person.")
    album.mkdir(parents=True, exist_ok=True, mode=0o700)
    stem = moment.strftime("%Y-%m-%d_%H%M%S") + "_" + side
    path, n = album / f"{stem}.jpg", 1
    while path.exists():
        n += 1
        path = album / f"{stem}-{n}.jpg"
    tmp = path.with_suffix(".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    tmp.replace(path)
    return path
