"""The songbook's covers: drawings of a Basque Christmas (tools/songbook_covers.py), in colour and in black ink.

A drawing keeps a calm part where the title goes. Atalaya writes it there, so it can be any title. Two more need no
drawing: the tree the PDF draws itself, and the title alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[2] / "web" / "static" / "songbook" / "covers"

Color = tuple[int, int, int]
CREAM: Color = (252, 241, 219)
NIGHT: Color = (22, 38, 66)
BLACK: Color = (0, 0, 0)


@dataclass(frozen=True)
class Art:
    """Where the title goes in a drawing, as parts of its width and height, and what it is written in."""

    middle: float  # how far down the title's middle is
    wide: float
    tall: float
    title: Color
    subtitle: Color
    scene: tuple[float, float]  # the part with the figures, for the poster of the QR


ARTS: dict[str, Art] = {
    "alaia": Art(0.17, 0.84, 0.24, NIGHT, (150, 34, 32), (0.3, 1)),
    "olentzero": Art(0.19, 0.82, 0.24, CREAM, (240, 190, 92), (0.36, 1)),
    "bikotea": Art(0.2, 0.84, 0.24, (150, 34, 32), NIGHT, (0.36, 1)),
    "baserria": Art(0.21, 0.82, 0.22, CREAM, (240, 190, 92), (0.34, 1)),
    "kantuz": Art(0.13, 0.84, 0.2, NIGHT, (128, 28, 28), (0.34, 1)),
    "koroa": Art(0.47, 0.5, 0.26, (150, 34, 32), (31, 90, 62), (0, 1)),
}
NAMES = (*ARTS, "arbola", "soila")


def picture(name: str, color: bool) -> Path:
    return FOLDER / (f"{name}.jpg" if color else f"{name}-ink.png")
