"""Make the Siri shortcuts for the shopping list: «Oye Siri, apunta en la compra».

    uv run python tools/siri_shortcut.py http://homeassistant.local:8099 [--name "Apunta en la compra" ...] [--out DIR]

Siri runs a shortcut only by its exact name, and a shortcut has one name, so
every way of saying it is a shortcut of its own, all alike: "Apunta en la
compra", "Apunta en la lista de la compra", "Apunta en la lista", "Añade a la
compra"... (NAMES; --name, once or more, makes others instead).

The shortcut asks what to note down, posts it to Atalaya's /api/shopping/siri
and shows the answer, which Siri reads out. It understands more than adding:
"quita el pan", "ya he comprado la leche", "¿qué falta?".

On a Mac it is also signed with the Shortcuts app (`shortcuts sign`), so it
opens and imports on any iPhone or Mac; open the signed file to add it to
Shortcuts, and iCloud carries it to the phone. Elsewhere the unsigned file is
left for a Mac to sign.

The address goes into the shortcut as it is: use one the phone reaches wherever
it is (the Tailscale name, with Tailscale on in the phone) or the home one.
"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

# What you say to Siri. "Añade X a la lista de la compra" with the product in it still goes to Reminders:
# a shortcut cannot take words from the phrase, so it asks for them.
NAMES = (
    "Apunta en la compra",
    "Apunta en la lista de la compra",
    "Apunta en la lista",
    "Apunta a la compra",
    "Añade a la compra",
    "Añade a la lista de la compra",
    "Añade a la lista",
)
OUT = Path(__file__).resolve().parent.parent / ".data" / "siri"
OBJECT = "￼"  # where Shortcuts draws a variable inside a text


def _variable(uuid_: str, name: str) -> dict:
    return {
        "Value": {
            "string": OBJECT,
            "attachmentsByRange": {"{0, 1}": {"OutputName": name, "OutputUUID": uuid_, "Type": "ActionOutput"}},
        },
        "WFSerializationType": "WFTextTokenString",
    }


def _text(value: str) -> dict:
    return {"Value": {"string": value, "attachmentsByRange": {}}, "WFSerializationType": "WFTextTokenString"}


def endpoint(base: str) -> str:
    """http://homeassistant.local:8099 -> http://homeassistant.local:8099/api/shopping/siri"""
    parts = urlsplit(base if "://" in base else f"http://{base}")
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"not an address: {base!r}")
    path = parts.path.rstrip("/")
    if not path.endswith("/api/shopping/siri"):
        path += "/api/shopping/siri"
    return f"{parts.scheme}://{parts.netloc}{path}"


def build(url: str, *, prompt: str = "¿Qué apunto?") -> dict:
    ask, fetch = str(uuid.uuid4()).upper(), str(uuid.uuid4()).upper()
    actions = [
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.ask",
            "WFWorkflowActionParameters": {"UUID": ask, "WFAskActionPrompt": prompt, "WFInputType": "Text"},
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
            "WFWorkflowActionParameters": {
                "UUID": fetch,
                "WFURL": url,
                "WFHTTPMethod": "POST",
                "WFHTTPBodyType": "JSON",
                "ShowHeaders": False,
                "WFJSONValues": {
                    "Value": {
                        "WFDictionaryFieldValueItems": [
                            {"WFItemType": 0, "WFKey": _text("text"), "WFValue": _variable(ask, "Provided Input")}
                        ]
                    },
                    "WFSerializationType": "WFDictionaryFieldValue",
                },
            },
        },
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.showresult",
            "WFWorkflowActionParameters": {"Text": _variable(fetch, "Contents of URL")},
        },
    ]
    return workflow(actions)


def camera(base: str) -> dict:
    """Open Nutrition in the existing device session, with no Health or API token."""
    origin = urlsplit(base if "://" in base else f"http://{base}")
    if (
        origin.scheme not in ("http", "https")
        or not origin.hostname
        or origin.username is not None
        or origin.query
        or origin.fragment
        or origin.path not in ("", "/", "/foto-comida")
        or "\\" in base
        or any(c.isspace() for c in base)
    ):
        raise ValueError("Usa solo la dirección de Atalaya, sin usuario, contraseña ni parámetros.")
    url = f"{origin.scheme}://{origin.netloc}/foto-comida"
    return workflow(
        [
            {
                "WFWorkflowActionIdentifier": "is.workflow.actions.openurl",
                "WFWorkflowActionParameters": {"WFInput": _text(url)},
            }
        ]
    )


def workflow(actions: list[dict]) -> dict:
    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2607.0.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4282601983, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": ["WFStringContentItem"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": False,
        "WFQuickActionSurfaces": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("address", help="where the phone reaches Atalaya, e.g. http://homeassistant.local:8099")
    parser.add_argument(
        "--name", action="append", help="a shortcut's name, which is what you say to Siri (default: all of NAMES)"
    )
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--camera", action="store_true", help="open the Nutrition camera instead of the shopping list")
    args = parser.parse_args()
    if args.camera:
        args.out.mkdir(parents=True, exist_ok=True)
        return int(not write("Foto de comida", camera(args.address), args.out))

    url = endpoint(args.address)
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"Shortcuts for {url}")
    failed = 0
    for name in args.name or NAMES:
        failed += not make(name, url, args.out)
    print("Open each .shortcut to add it to Shortcuts (iCloud takes them to the iPhone).")
    return 1 if failed else 0


def make(name: str, url: str, out: Path) -> bool:
    return write(name, build(url), out)


def write(name: str, data: dict, out: Path) -> bool:
    """Write one shortcut, signed when this is a Mac. True when it is ready to open."""
    unsigned = out / f"{name} (sin firmar).shortcut"
    unsigned.write_bytes(plistlib.dumps(data, fmt=plistlib.FMT_BINARY))
    if not shutil.which("shortcuts"):
        print(f"  unsigned: {unsigned} (sign it on a Mac: shortcuts sign -m anyone -i <file> -o <signed>)")
        return True
    signed = out / f"{name}.shortcut"
    result = subprocess.run(  # noqa: S603 - fixed program, our own files
        ["shortcuts", "sign", "--mode", "anyone", "--input", str(unsigned), "--output", str(signed)],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not signed.exists():
        print(f"  signing failed ({result.stderr.strip() or result.returncode}): {unsigned}", file=sys.stderr)
        return False
    unsigned.unlink()
    print(f"  {signed}")
    return True


if __name__ == "__main__":
    raise SystemExit(main())
