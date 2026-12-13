"""Remote-only profiles for mpv-AnimeJaNai 3.13. Leave the user's manager settings alone."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

from .mpv import Mpv, MpvError

SLOTS = {
    "natural": "0",
    "balanced": "1010",
    "performance": "1011",
    "balanced_sharp": "21",
    "performance_sharp": "22",
    "detail": "22",  # the same ONNX, then the detail shader at output resolution
    "temporal": "24",
}
CUSTOM = {
    "balanced_sharp": "2x_AnimeJaNai_HD_V3.1Sharp1_Balanced_SPANF3_b8f64_unshuffle_fp16",
    "performance_sharp": "2x_AnimeJaNai_HD_V3.1Sharp1_Performance_SPANF3_b5f48_unshuffle_fp16",
}
PROFILE = "atalaya-v2.conf"
TEMPORAL = "temporalfix_s1_v1.1_op18_fp16"
SHADER = "atalaya-detail-v1.glsl"
# A bounded luma high-pass after 2x inference. Ease off in flat patches, near clipping and at hard edges.
DETAIL = b"""//!HOOK MAIN
//!BIND HOOKED
//!DESC Atalaya detail
vec4 hook() {
    vec4 c = HOOKED_tex(HOOKED_pos);
    const vec3 luma = vec3(0.2126, 0.7152, 0.0722);
    float y = dot(c.rgb, luma);
    vec4 n = vec4(dot(HOOKED_texOff(vec2(-1, 0)).rgb, luma),
                  dot(HOOKED_texOff(vec2( 1, 0)).rgb, luma),
                  dot(HOOKED_texOff(vec2(0, -1)).rgb, luma),
                  dot(HOOKED_texOff(vec2(0,  1)).rgb, luma));
    float low = min(min(n.x, n.y), min(n.z, n.w));
    float high = max(max(n.x, n.y), max(n.z, n.w));
    float rangeY = max(high, y) - min(low, y);
    float gain = smoothstep(0.008, 0.055, rangeY) * (1.0 - smoothstep(0.35, 0.80, rangeY));
    float lift = clamp(0.85 * (y - dot(n, vec4(0.25))), -0.045, 0.045);
    float floorY = max(low - 0.012, 0.0);
    float ceilY = min(high + 0.012, 1.0);
    c.rgb += gain * clamp(lift, min(floorY - y, 0.0), max(ceilY - y, 0.0));
    return c;
}
"""


def retire_gameup(exe: Path | None) -> None:
    """Only remove Atalaya 0.9’s own model, cache and unedited generated profile."""
    if not exe:
        return
    home = exe.parent / "animejanai"
    stem = "2x-GameUp_TSCUNET_Atalaya_fp16io"
    model = home / "onnx" / (stem + ".onnx")
    try:
        if model.is_file() and not model.is_symlink():
            with model.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if digest == "c9bd986b260bc77427ce4a5648d4b6c5066de7b93b98b76806bb9095361c2a2a":
                for suffix in (".timing.cache.lock", ".timing.cache", ".onnx"):
                    model.with_name(stem + suffix).unlink(missing_ok=True)
        old = home / "atalaya-v1.conf"
        if old.is_file() and not old.is_symlink():
            digest = hashlib.sha256(old.read_bytes()).hexdigest()
            if digest == "179755e19f1e9577f2610de8516d7d699251147d35d5c5ba5b766f0bdb08637b":
                old.unlink()
    except OSError as error:
        logging.getLogger("atalaya-pc").warning("Could not retire GameUp: %s", error)


def available(exe: Path | None) -> list[str]:
    if not exe:
        return []
    models = exe.parent / "animejanai" / "onnx"
    modes = ["performance", "balanced"]
    modes.extend(k for k, name in CUSTOM.items() if (models / f"{name}.onnx").is_file())
    if "performance_sharp" in modes:
        modes.append("detail")
        if (models / f"{TEMPORAL}.onnx").is_file():
            modes.append("temporal")
    return modes


def _write(path: Path, data: bytes | bytearray) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


async def select(mpv: Mpv, exe: Path | None, mode: str) -> None:
    """Point the running filter at a separate INI once. The Lua switch refreshes paused frames too."""
    custom = mode in (*CUSTOM, "detail", "temporal")
    if custom and mode not in available(exe):
        raise MpvError(f"{mode} unavailable")
    if exe:
        # Keep other shaders intact, including after an agent restart while mpv stays open.
        path = exe.parent / "animejanai" / SHADER
        shaders = await mpv.get("glsl-shaders")
        if isinstance(shaders, list):
            wanted = [s for s in shaders if Path(s) != path]
            if mode == "detail":
                if not path.exists() or path.read_bytes() != DETAIL:
                    _write(path, DETAIL)
                wanted.append(str(path))
            if wanted != shaders:
                await mpv.call("set_property", "glsl-shaders", wanted)
        elif mode == "detail":
            raise MpvError("mpv shader list unavailable")
    if exe and custom:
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
            ini += (
                f"\n[slot_{SLOTS['temporal']}]\nprofile_name=Atalaya temporal\n"
                f"chain_1_model_1_name={CUSTOM['performance_sharp']}\n"
                f"chain_1_temporal_fix_model={TEMPORAL}\nchain_1_temporal_fix_before_upscale=yes\n"
            )
            _write(home / PROFILE, ini.encode())
            params.update(conf=conf, slot=SLOTS[mode])
            await mpv.call("set_property", "vf", vf)
    await mpv.call("script-message", "aji-slot", SLOTS[mode])
