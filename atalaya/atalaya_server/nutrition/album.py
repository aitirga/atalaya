"""Private mirror photos saved with the measurement that used them.

Only the original JPEG goes to disk. Its measurement lines belong to the journal.
"""

import asyncio
import base64
import binascii
import io
import os
import re
from datetime import datetime
from pathlib import Path

from PIL import Image

from .records import capture_key, entry, require

SIDES = ("frente", "perfil")
PREFIX = "data:image/jpeg;base64,"
LIMIT = 6_000_000  # bytes of JPEG, well above a 1920×1440 frame


def keep(folder: Path, person: str, image, side, moment: datetime, key: str) -> Path | None:
    """Return only a newly created file, so a failed retry never removes a committed photo."""
    require(capture_key(key))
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
    previous = next(album.glob(f"*_{side}-{key}.jpg"), None)
    if previous:
        require(previous.read_bytes() == data, "Identificador de foto en uso")
        return None
    path = album / (moment.strftime("%Y-%m-%d_%H%M%S") + f"_{side}-{key}.jpg")
    tmp = path.with_suffix(".part")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


async def save_scan(folder, journal, person, row, moment, draft):
    """Serialize calls under the album lock. Only accepted views may accompany a scan."""
    require(capture_key(draft) and row.get("id") in (None, "draft-" + draft))
    require(row.get("kind") == "measure" and row.get("scene") in (1, 2))
    clean = entry(row, True, moment)
    images = row["images"]
    require(clean.get("photoLines") and isinstance(images, list) and len(images) == len(clean["photos"]))
    for zone, line in clean["photoLines"][0].items():
        field = "shoulderSpan" if zone == "shoulder" else zone + "Width"
        require(clean.get(field) == line[4], "La foto no coincide con la medición")
    # The diary may be open on an earlier date. Index the files by that day too.
    stamp = datetime.combine(datetime.fromisoformat(clean["day"]).date(), moment.timetz())
    created = []
    try:
        for i, image in enumerate(images):
            side = "perfil" if i else "frente"
            path = await asyncio.to_thread(keep, folder, person, image, side, stamp, clean["photos"][i])
            if path:
                created.append(path)
        old = next((r for r in journal.rows(person) if r["id"] == "draft-" + draft), None)
        key = journal.change(person, row, moment, draft=draft)
    except (Exception, asyncio.CancelledError):
        for path in created:
            path.unlink(missing_ok=True)
        raise
    # Retaking one view in this editor replaces its previous file only. Leave
    # historical albums, undoable deletions and any shared references alone.
    if old and old.get("photoLines"):
        referenced = {k for r in journal.rows(person) for k in r.get("photos", [])}
        unused = set(old["photos"]) - referenced
        if unused:
            await asyncio.to_thread(remove_replaced, folder, person, old["day"], unused)
    return key


def remove_replaced(folder, person, day, unused):
    for item in listing(folder, person, day):
        if item["key"] in unused:
            (_album(folder, person) / item["name"]).unlink(missing_ok=True)


NAME = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})\d{2}_(frente|perfil)(?:-([0-9a-f]{32}))?(?:-\d+)?\.jpg")


def _album(folder: Path, person: str) -> Path:
    return folder / "physique" / person.removeprefix("person.")


def listing(folder: Path, person: str, day) -> list[dict]:
    """The photos of one day, oldest first: {name, side, time, key}."""
    day = datetime.strptime(str(day), "%Y-%m-%d").date().isoformat()
    album = _album(folder, person)
    if not album.is_dir():
        return []
    found = []
    for path in sorted(album.glob(f"{day}_*.jpg")):
        match = NAME.fullmatch(path.name)
        if match:
            found.append({"name": path.name, "side": match[4], "time": f"{match[2]}:{match[3]}", "key": match[5]})
    return found


def photo(folder: Path, person: str, name) -> Path | None:
    """One photo of this person's album by its exact file name, or None."""
    require(isinstance(name, str) and NAME.fullmatch(name), "Foto no válida")
    path = _album(folder, person) / name
    return path if path.is_file() else None
