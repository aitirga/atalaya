"""Remote-only profiles for mpv-AnimeJaNai 3.13. Leave the user's manager settings alone."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import aiohttp

from .mpv import Mpv, MpvError

SLOTS = {
    "natural": "0",
    "balanced": "1010",
    "performance": "1011",
    "balanced_sharp": "21",
    "performance_sharp": "22",
    "gameup": "23",
}
CUSTOM = {
    "balanced_sharp": "2x_AnimeJaNai_HD_V3.1Sharp1_Balanced_SPANF3_b8f64_unshuffle_fp16",
    "performance_sharp": "2x_AnimeJaNai_HD_V3.1Sharp1_Performance_SPANF3_b5f48_unshuffle_fp16",
    "gameup": "2x-GameUp_TSCUNET_Atalaya_fp16io",
}
PROFILE = "atalaya-v1.conf"
# Kim2091, CC BY-NC-SA 4.0. Download on explicit selection only. See docs/modo-mpv.md.
GAMEUP_URL = (
    "https://github.com/Kim2091/Kim2091-Models/releases/download/2x-GameUp_TSCUNet/2x-GameUp_TSCUNET_fp16_op17.onnx"
)
SOURCE_HASH = "bf563a8799f375cb704567e4b0237ed9cf40a0b2f2acd7130f6f832a166250d1"
MODEL_HASH = "c9bd986b260bc77427ce4a5648d4b6c5066de7b93b98b76806bb9095361c2a2a"
MODEL_SIZE = 66_373_648


def _tensorrt(inference: Path) -> bool:
    """Match libaji's bundled and shared runtime layouts, including the 3.13 Windows installer."""
    manifest = Path(os.environ.get("AJI_RUNTIME_JSON") or inference / "aji-runtime.json")
    if not manifest.is_file():
        return (inference / "trtexec.exe").is_file()
    try:
        config = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        return False
    if not isinstance(config, dict) or config.get("format") != 1:
        return False
    folder = config.get("trt")
    return isinstance(folder, str) and bool(folder) and (manifest.parent / folder / "trtexec.exe").is_file()


def available(exe: Path | None) -> list[str]:
    if not exe:
        return []
    home = exe.parent / "animejanai"
    modes = ["performance", "balanced"]
    modes.extend(k for k, name in CUSTOM.items() if k != "gameup" and (home / "onnx" / f"{name}.onnx").is_file())
    if _tensorrt(home / "inference"):
        modes.append("gameup")
    return modes


def _write(path: Path, data: bytes | bytearray) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _convert(data: bytearray) -> None:
    """Apply the exact three-byte diff from ONNX ModelProto, only to the pinned release.

    TensorRT's temporal path requires half I/O. The original weights and inner graph are
    already half. The only changes are graph_output_cast0.to and the input and output
    tensor_type.elem_type, from FLOAT (1) to FLOAT16 (10). Check both files so the PC
    needs neither a protobuf parser nor ONNX installed.
    """
    if hashlib.sha256(data).hexdigest() != SOURCE_HASH:
        raise MpvError("GameUp download failed verification")
    for offset in (5_699_382, 64_080_194, 64_080_253):
        data[offset] = 10
    if hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise MpvError("GameUp conversion failed verification")


async def install_gameup(home: Path) -> None:
    path = home / "onnx" / (CUSTOM["gameup"] + ".onnx")
    if path.is_file() and await asyncio.to_thread(lambda: hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_HASH):
        return
    async with (
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=150)) as http,
        http.get(GAMEUP_URL) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        async for part in response.content.iter_chunked(262144):
            data.extend(part)
            if len(data) > MODEL_SIZE:
                raise MpvError("unexpected GameUp download size")
    await asyncio.to_thread(_convert, data)
    await asyncio.to_thread(_write, path, data)


async def select(mpv: Mpv, exe: Path | None, mode: str) -> None:
    """Point the running filter at a separate INI once. The Lua switch refreshes paused frames too."""
    if mode in CUSTOM:
        if not exe or mode not in available(exe):
            raise MpvError(f"{mode} unavailable")
        home = exe.parent / "animejanai"
        vf = await mpv.get("vf") or []
        aji = next((f for f in vf if f.get("label") == "aji" and f.get("name") == "animejanai"), None)
        if not aji:
            raise MpvError("missing AnimeJaNai filter")
        params = aji["params"]
        conf = "~~/../animejanai/" + PROFILE
        if params.get("conf") != conf or not (home / PROFILE).is_file():
            ini = "[global]\nconfig_version=3\nbackend=CUDA\nlogging=yes\nnative=yes\n"
            for key, name in CUSTOM.items():
                ini += f"\n[slot_{SLOTS[key]}]\nprofile_name=Atalaya {key}\nchain_1_model_1_name={name}\n"
                if key == "gameup":
                    ini += "chain_1_model_1_frames=5\n"
            _write(home / PROFILE, ini.encode())
            params.update(conf=conf, slot=SLOTS[mode])
            await mpv.call("set_property", "vf", vf)
    await mpv.call("script-message", "aji-slot", SLOTS[mode])
