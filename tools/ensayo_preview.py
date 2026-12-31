"""Run an isolated piano workshop. Only the arrangement of the practice exercise persists."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from aiohttp import web
from atalaya_server import __version__, checkup, songs
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.assistant_routes import ASSISTANT, TOOLBOX
from atalaya_server.demo import DemoHub
from atalaya_server.songs.arrangement import clean
from atalaya_server.songs.store import Songs
from atalaya_server.tools import Toolbox

WEB = Path(__file__).resolve().parents[1] / "atalaya" / "web"
EXERCISE = "e05a70000001"  # Stable even after a restart, so bookmarks and local drafts keep working.
PARTS = [
    ("intro", "Entrada", ["C", "C/E"], [True, False, True, True, False]),
    ("verse", "Inversiones", ["C", "C/E", "C/G", "C"], [True, True, True, False, False]),
    ("chorus", "Séptimas", ["Cmaj7", "Dm7", "G7", "C"], [True, True, True, True, False]),
    ("bridge", "Pausa", ["F", "G"], [False, False, False, True, True]),
    ("end", "Final", ["C"], [False, False, True, True, False]),
]
PROMPTS = {
    "intro": ["Marca cuatro pulsos.", "Prepara la mano izquierda."],
    "verse": ["Empieza en la tónica.", "Cambia solo el bajo.", "Sube a la quinta.", "Vuelve a la posición inicial."],
    "chorus": ["Escucha la séptima.", "Toca más suave.", "Mantén el pulso.", "Deja que suene."],
    "bridge": ["Respira.", "Prepara el final."],
    "end": ["Levanta las manos a la vez."],
}


class Workshop(Songs):
    """Keep the rehearsal across restarts without retaining demo songs, photos or lyrics."""

    snapshot: Path | None = None
    last_revision = 0

    def restore(self, snapshot: Path) -> None:
        if snapshot.exists():
            saved = json.loads(snapshot.read_text())
            if type(saved.get("rev")) is not int or saved["rev"] < 1:
                raise ValueError("Revisa la versión del ensayo guardado.")
            self.arrangements[EXERCISE] = {"rev": saved["rev"], "arrangement": clean(saved["arrangement"])}
        self.last_revision = self.rehearsal(EXERCISE)["rev"]
        self.snapshot = snapshot

    def write(self) -> None:
        if not self.snapshot:
            return
        exercise = self.rehearsal(EXERCISE)
        if exercise["rev"] <= self.last_revision:
            return
        self.snapshot.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.snapshot.parent) as scratch:
            temporary = Path(scratch) / "exercise.json"
            temporary.touch(mode=0o600)
            temporary.write_text(json.dumps(exercise))
            temporary.replace(self.snapshot)
        self.last_revision = exercise["rev"]


def preview(folder: Path, snapshot: Path | None = None) -> web.Application:
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    checkup.setup(app, checkup.Checkup(hub, None, lambda: {"zigbee": None, "robots": None, "atalaya": __version__}))
    app[TOOLBOX] = Toolbox(hub)
    app[ASSISTANT] = assistant = Assistant(app[TOOLBOX], None)
    store = Workshop.demo()
    songs.setup(app, folder, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB, demo=store)
    sections, parts = [], []
    for kind, name, chords, enabled in PARTS:
        lines = [
            {"text": text, "chords": [{"name": chord, "at": 0}]}
            for text, chord in zip(PROMPTS[kind], chords, strict=True)
        ]
        sections.append({"kind": kind, "name": name, "lines": lines})
        parts.append(
            {
                "id": kind,
                "kind": kind,
                "name": name,
                "bars": [[chord] for chord in chords],
                "rows": ["20001000", "00100010", "20101010", "20001000", "20110101", "10000000", "10000000"],
                "levels": [65, 50, 62, 46, 38],
                "on": enabled,
                "guitar": "strum" if kind == "chorus" else "pick",
            }
        )
    store.add({"title": "Taller de piano", "sections": sections}, id=EXERCISE)
    store.rehearse(EXERCISE, 0, clean({"meter": "4/4", "bpm": 96, "parts": parts}))
    if snapshot:
        store.restore(snapshot)

    async def close(_app: web.Application) -> None:
        await assistant.close()

    app.on_cleanup.append(close)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    parser.add_argument(
        "--temporary", action="store_true", help="Use a fresh exercise without reading or writing a save."
    )
    args = parser.parse_args()
    port = args.port
    state = Path.home() / ".local/share/atalaya/ensayo-preview" / f"{port}.json"
    with TemporaryDirectory(prefix="ensayo-") as directory:
        print(f"http://127.0.0.1:{port}/#/casa/tools/canciones/{EXERCISE}/ensayo", flush=True)
        web.run_app(
            preview(Path(directory), None if args.temporary else state), host="127.0.0.1", port=port, access_log=None
        )
