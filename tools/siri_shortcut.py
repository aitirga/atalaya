"""Make the Siri shortcut for the shopping list: «Oye Siri, apunta en la compra».

    uv run python tools/siri_shortcut.py http://homeassistant.local:8099 [--name "Apunta en la compra"] [--out DIR]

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

DEFAULT_NAME = "Apunta en la compra"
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
    parser.add_argument("--name", default=DEFAULT_NAME, help="the shortcut's name, which is also what you say to Siri")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    url = endpoint(args.address)
    args.out.mkdir(parents=True, exist_ok=True)
    unsigned = args.out / f"{args.name} (sin firmar).shortcut"
    unsigned.write_bytes(plistlib.dumps(build(url), fmt=plistlib.FMT_BINARY))
    print(f"Shortcut for {url}")
    if not shutil.which("shortcuts"):
        print(f"Unsigned: {unsigned}\nSign it on a Mac: shortcuts sign -m anyone -i <file> -o <signed>")
        return 0
    signed = args.out / f"{args.name}.shortcut"
    result = subprocess.run(  # noqa: S603 - fixed program, our own files
        ["shortcuts", "sign", "--mode", "anyone", "--input", str(unsigned), "--output", str(signed)],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not signed.exists():
        print(f"Signing failed ({result.stderr.strip() or result.returncode}). Unsigned: {unsigned}", file=sys.stderr)
        return 1
    unsigned.unlink()
    print(f"Signed: {signed}\nOpen it to add it to Shortcuts (iCloud takes it to the iPhone).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
