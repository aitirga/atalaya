"""Run an isolated Cancionero with a playable piano exercise. No house, model or persistent song data."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from aiohttp import web
from atalaya_server import __version__, checkup, songs
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.songs.arrangement import clean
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


def preview(folder: Path) -> web.Application:
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    checkup.setup(app, checkup.Checkup(hub, None, lambda: {"zigbee": None, "robots": None, "atalaya": __version__}))
    assistant = Assistant(Toolbox(hub), None)
    store = songs.setup(app, folder, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB, demo=True)
    sections, parts = [], []
    for kind, name, chords, enabled in PARTS:
        lines = [{"text": str(i + 1), "chords": [{"name": chord, "at": 0}]} for i, chord in enumerate(chords)]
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

    async def close(_app: web.Application) -> None:
        await assistant.close()

    app.on_cleanup.append(close)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    port = parser.parse_args().port
    with TemporaryDirectory(prefix="ensayo-") as directory:
        print(f"http://127.0.0.1:{port}/#/casa/tools/canciones/{EXERCISE}/ensayo", flush=True)
        web.run_app(preview(Path(directory)), host="127.0.0.1", port=port, access_log=None)
