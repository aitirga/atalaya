"""Draws the songbook's covers (atalaya/web/static/songbook/covers) with an image model, in colour and in black ink.

    OPENAI_API_KEY=... uv run python tools/songbook_covers.py draw FOLDER [name...]   # color drawings, to choose from
    OPENAI_API_KEY=... uv run python tools/songbook_covers.py ink FOLDER [name...]    # the same ones in black ink
    uv run python tools/songbook_covers.py export FOLDER                              # the files the app serves

The title is not in the drawing: Atalaya writes it over the calm part each one keeps (songs/covers.py), so so that it
can change. A cover with a picture to look like (FOLDER/<name>-like.jpg) is drawn after it.
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "atalaya" / "web" / "static" / "songbook" / "covers"
SMALL = (240, 340)
MODEL = "gpt-image-2.6-sunburst"
SIZE = "1536x2176"  # an A4's shape

STYLE = """Portrait cover illustration for a Basque family's Christmas songbook, printed on A4 paper. The look of a
mid-20th-century European picture book: gouache and screen print, flat simple shapes, visible dry-brush and paper
grain, a warm and slightly naive hand, limited palette of deep night blue, brick red, forest green, ochre yellow,
warm cream and charcoal. Cosy, dignified, joyful. Full bleed, no border, no frame.
Absolutely no text, letters, numbers, signatures, flags or logos anywhere.
Faces are friendly and simply drawn. Clothes and buildings are authentically Basque, never Santa Claus: no red suit,
no white fur trim, no pointed hat, no reindeer, no Alpine chalet."""
OLENTZERO = """Olentzero, the Basque Christmas charcoal burner: a stout, big-bellied, ruddy countryman of about sixty
with a short dark greying beard and charcoal smudges on his cheeks, a wide flat black beret (txapela), a loose black
smock, a checked neckerchief, blue trousers tucked into cream wool socks bound with crossed black laces, and
leather abarka sandals"""
MARI = """Mari Domingi: a cheerful sturdy woman of about fifty in traditional medieval Basque dress, a tall wrapped
white linen headdress, a long green wool skirt, a dark red bodice, a cream shawl, carrying a wicker basket of
red apples"""
SKY = (
    "The top 38% of the picture is only calm, nearly flat {}, left empty for a title: nothing but a few tiny {} there."
)

# After a cartoon of an old family songbook: its own look, not the others'.
COMIC = """Draw a new cover in the spirit of the attached cartoon, which was photographed from an old songbook: the same
kind of friendly comic character and the same technique, freshly drawn and clean. Bold, even black ink outlines, flat
bright colours without gradients or texture, big round eyes, a big round nose. Ignore the photo's paper, shadows and
light.
The character is Olentzero, the Basque Christmas charcoal burner: a very big round belly, a wide black beret (txapela)
with its little stalk, thick brown beard and moustache, a curved yellow pipe in his mouth, a blue-and-white checked
neckerchief, a white shirt with a row of small round buttons, an open black jacket, blue knee breeches, white socks
bound with crossed black laces and black abarka shoes. One hand holds a long wooden walking stick, the other a full
brown sack over his shoulder. He stands facing us, whole from beret to shoes, good-humoured, about 58% of the page's
height, centred in its lower part.
Around him, kept simple and in the same outlines and flat colours: he stands on a white snowy hill, with a small white
Basque farmhouse (red timber frame, low tiled roof, smoke from its chimney) and two or three round snowy mountains and
pines far behind him.
Portrait A4 cover, full bleed, no border, no frame. Absolutely no text, letters, numbers, signatures or logos."""

COVERS = {
    "alaia": f"""{COMIC}
{SKY.format("pale winter-blue sky", "white snowflakes")}""",
    "olentzero": f"""{OLENTZERO}. He strides down a snowy mountain path towards us with a full burlap sack of charcoal
and wrapped wooden toys on his shoulder and a glowing lantern in his hand. Behind and below him, a small Basque village
with a stone church tower and lit windows, beech trees and round mountains. Night.
{SKY.format("deep night-blue sky", "stars and snowflakes")}""",
    "bikotea": f"""{OLENTZERO}, walking arm in arm with {MARI}. Beside them a small grey donkey loaded with two baskets
of toys, chestnuts and firewood; a boy and a girl in berets and checked kerchiefs run ahead with a lantern. A snowy
village street of white houses with dark red timber frames and balconies. Dusk.
{SKY.format("pale warm cream sky", "snowflakes")}""",
    "baserria": f"""A big traditional Basque farmhouse (baserria) under snow: broad low-pitched gable roof of tiles,
white walls, dark green timber frame and shutters, a wide stone arch at the entrance, strings of dried red peppers on
the balcony, warm light in the windows, smoke from the chimney. In front, five long-haired latxa sheep with black
faces and a shepherd dog, a haystack around a pole; behind, one sharp limestone peak like Txindoki and dark
pines. Quiet night.
{SKY.format("deep night-blue sky", "stars and one bigger bright star")}""",
    "kantuz": f"""A joyful Christmas singing round (kalejira) in a snowy old-town street: a dozen neighbours of all ages
in berets, checked kerchiefs and wool shawls walk towards us singing with open mouths, one plays a small red diatonic
button accordion (trikitixa), one shakes a tambourine (pandero), one plays a three-hole pipe (txistu) while beating a
small drum hung from the arm, children carry paper lanterns and a star on a stick. Stone houses with wooden balconies.
{SKY.format("warm ochre-to-cream evening sky", "snowflakes")}""",
    "koroa": """A round Christmas wreath seen from the front, filling the width of the page and centred, made of Basque
winter plants: several large dried silver carline thistles like suns (eguzkilore), holly with red berries, mistletoe,
oak leaves with acorns, open chestnut husks with shiny chestnuts, small red apples and dried red peppers, and a red wool
ribbon at the bottom. Plain warm cream paper background with a few tiny snowflakes in the corners. The whole inside of
the wreath, a circle 58% of the page's width, is plain empty cream paper, left for a title.""",
}

INK = """Redraw this very picture as a black-and-white linocut and pen drawing to be printed at home on white paper: the
same scene, characters, poses and composition, in pure black ink on pure white paper. Clean confident black
outlines, carved hatching for the shadows, solid black only in small areas such as the berets. No grey washes,
no paper texture, no colour. The sky and every large empty area are plain white, with only a few small black
outlined stars or snowflakes: the part left empty for a title stays completely empty and white. Still no text,
letters, border or signature."""


# In black ink a star behind the title reads as one more dot of a letter: these parts are left white.
WHITE = {
    "alaia": (0.06, 0.05, 0.94, 0.3),
    "olentzero": (0.1, 0.08, 0.9, 0.26),
    "bikotea": (0.08, 0.09, 0.92, 0.2),
    "baserria": (0.08, 0.13, 0.92, 0.28),
    "kantuz": (0.08, 0.03, 0.92, 0.195),
}


def _ask(path: str, body: bytes, kind: str) -> bytes:
    request = urllib.request.Request(  # noqa: S310
        f"https://api.openai.com/v1/images/{path}",
        data=body,
        headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": kind},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:  # noqa: S310
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{error.code}: {error.read().decode()[:500]}") from error
    print(path, json.dumps(answer.get("usage")))
    return base64.b64decode(answer["data"][0]["b64_json"])


def _edit(picture: bytes, kind: str, prompt: str) -> bytes:
    """A drawing made from another picture."""
    edge = uuid.uuid4().hex
    fields = {"model": MODEL, "prompt": prompt, "size": SIZE, "quality": "high"}
    parts = [
        f'--{edge}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n' for key, value in fields.items()
    ]
    parts.append(f'--{edge}\r\nContent-Disposition: form-data; name="image"; filename="picture.{kind}"\r\n')
    parts.append(f"Content-Type: image/{kind}\r\n\r\n")
    body = "".join(parts).encode() + picture + f"\r\n--{edge}--\r\n".encode()
    return _ask("edits", body, f"multipart/form-data; boundary={edge}")


def draw(folder: Path, name: str) -> None:
    like = folder / f"{name}-like.jpg"
    if like.exists():
        made = _edit(like.read_bytes(), "jpeg", COVERS[name])
    else:
        body = {"model": MODEL, "prompt": f"{STYLE}\n\n{COVERS[name]}", "size": SIZE, "quality": "high"}
        made = _ask("generations", json.dumps(body).encode(), "application/json")
    (folder / f"{name}.png").write_bytes(made)


def ink(folder: Path, name: str) -> None:
    (folder / f"{name}-ink.png").write_bytes(_edit((folder / f"{name}.png").read_bytes(), "png", INK))


def export(folder: Path) -> None:
    """For each cover: the one to print, a screen's one for the page of the QR, and a small one to choose it by."""
    OUT.mkdir(exist_ok=True)
    for name in COVERS:
        color = Image.open(folder / f"{name}.png").convert("RGB")
        color.save(OUT / f"{name}.jpg", quality=80, optimize=True, progressive=True)
        color.resize((900, 1275), Image.Resampling.LANCZOS).save(OUT / f"{name}-screen.webp", quality=76, method=6)
        # Pure ink: whatever is nearly white is white, and four bits keep the edges soft.
        drawn = (
            Image.open(folder / f"{name}-ink.png").convert("L").point(lambda v: max(0, min(255, (v - 40) * 255 // 170)))
        )
        if name in WHITE:
            box = [round(part * drawn.size[i % 2]) for i, part in enumerate(WHITE[name])]
            ImageDraw.Draw(drawn).rectangle(box, fill=255)
        drawn.quantize(16, dither=Image.Dither.NONE).save(OUT / f"{name}-ink.png", optimize=True, bits=4)
        for picture, tail in ((color, ""), (drawn, "-ink")):
            picture.resize(SMALL, Image.Resampling.LANCZOS).save(OUT / f"{name}{tail}-small.webp", quality=78, method=6)
    sys.path.insert(0, str(OUT.parents[3]))
    from atalaya_server.songs import page_picture, pdf

    for name in ("arbola", "soila"):  # those the PDF draws by itself
        for color in (True, False):
            paper = pdf._Paper(pdf.A4)
            paper.add_page()
            pdf.paint(paper, pdf.cover("Kantutegia" if name == "soila" else " ", "", "one", name, color))
            made = page_picture(bytes(paper.output()), 1)
            small = Image.open(io.BytesIO(made)).convert("RGB").resize(SMALL, Image.Resampling.LANCZOS)
            small.save(OUT / f"{name}{'' if color else '-ink'}-small.webp", quality=82, method=6)


if __name__ == "__main__":
    what, folder, *names = sys.argv[1:]
    if what == "export":
        export(Path(folder))
        sys.exit()
    job = {"draw": draw, "ink": ink}[what]
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(lambda name: job(Path(folder), name), names or COVERS))
