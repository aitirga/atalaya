"""Joining the parts of an announcement (a sound, the speech, a recording) into one WAV file.

Each play_media on an AirPlay speaker opens a session of its own and plays only once
it is set up, which takes seconds: played one after another, the parts of an
announcement had long silences between them. Joined into one file, the speaker plays
them as one, with a short pause between each. ffmpeg does the decoding (MP3, WAV,
whatever the speech engine made) and the joining.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

RATE = 24000  # what the voices speak at; plenty for a chime
GAP_SECONDS = 0.35
LEAD_SECONDS = 0.15  # AirPlay speakers may swallow the very start of what they play
TIMEOUT_SECONDS = 30


class AudioError(RuntimeError):
    """The parts could not be joined; the message says why."""


async def join_audio(parts: list[bytes]) -> bytes:
    """One mono 16-bit WAV file with the parts in order, a short pause between each."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise AudioError("ffmpeg is not installed")
    if not parts:
        raise AudioError("nothing to join")
    with tempfile.TemporaryDirectory(prefix="atalaya-audio-") as folder:
        inputs: list[str] = []
        chains: list[str] = []
        for index, audio in enumerate(parts):
            path = Path(folder, f"part{index}")
            path.write_bytes(audio)
            inputs += ["-i", str(path)]
            steps = [f"aresample={RATE}", "aformat=sample_fmts=s16:channel_layouts=mono"]
            if index == 0:
                steps.append(f"adelay={int(LEAD_SECONDS * 1000)}")
            if index < len(parts) - 1:
                steps.append(f"apad=pad_dur={GAP_SECONDS}")
            chains.append(f"[{index}:a]{','.join(steps)}[a{index}]")
        labels = "".join(f"[a{index}]" for index in range(len(parts)))
        graph = ";".join([*chains, f"{labels}concat=n={len(parts)}:v=0:a=1[out]"])
        joined = Path(folder, "joined.wav")
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            *inputs,
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-c:a",
            "pcm_s16le",
            "-y",
            str(joined),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, errors = await asyncio.wait_for(process.communicate(), TIMEOUT_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise AudioError("ffmpeg took too long") from None
        if process.returncode != 0:
            raise AudioError(f"ffmpeg could not join them: {errors.decode(errors='replace').strip()[-300:]}")
        return joined.read_bytes()
