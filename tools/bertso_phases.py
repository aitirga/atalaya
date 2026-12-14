"""Find the phases, exercises and verses of a bertsolari championship session.

Three inputs:

    # a YouTube video (a full session, a TV programme, a compilation)
    apikeys run -p personal openai -- uv run --with numpy --with scipy --with soundfile --with librosa \\
        python tools/bertso_phases.py <youtube-url-or-id> --out phases.json

    # a session on bertsoa.eus (one clip per exercise; the clip titles give kind and singers)
    … python tools/bertso_phases.py --session 2026-10-24-lekunberri-n --out session.json

    # a YouTube video that shows parts of a bertsoa.eus session: matched parts take the session's
    # labels (exact), the rest (interviews, reports) goes to the AI
    … python tools/bertso_phases.py <youtube-id> --match 2026-10-24-lekunberri-n --out phases.json

Runs on the Mac or a PC (ffmpeg and yt-dlp on PATH), never on the Home Assistant box.
Python deps: numpy, scipy, soundfile, librosa. OPENAI_API_KEY in the environment for the
transcription (gpt-transcribe) and the labeller (gpt-6.1-terra). `--asr <faster-whisper model>` (for
example xezpeleta/whisper-large-v3-eu-ct2, add `--with faster-whisper --with torch`) transcribes locally
instead: as good on announcements, but slower than real time on a Mac CPU; fine on a CUDA PC.
`--session` also takes a JSON file with {"clips": [{"title", "mp3"}]} (or a dict of such by slug,
then `file.json#slug`).

Steps, each cached under `<cache>/<video id | session_<slug>>/` so a re-run redoes only what changed
(`--relabel` redoes just the labelling, a few cents):

1. audio      yt-dlp's best audio (or the session's clip MP3s, joined) -> audio16k.wav
2. features   every 10 ms: loudness, spectral flatness, pitch (YIN) -> feats.npz
3. stretches  silence / applause / voice in 0.5 s steps; voice runs joined across short pauses and
              split at applause or pauses of 1.5 s or more -> stretches.json. Each stretch gets its
              share of "notes" (>= 80 ms with the pitch steady within 0.12 semitone per 10 ms), the cue
              Sarasola et al. (2019) use to tell sung from spoken bertso audio, and its median pitch.
              A verse is usually one stretch (applause ends it); the labeller may join fragments.
4. asr        Basque transcription: spoken-looking stretches in full (<= 90 s chunks), the first
              6-10 s of the others (enough to tell a verse from talk and to hear its first line)
              -> asr/<model>/*.json, one file per request, so an interrupted run resumes.
5. match      (--match) 50 ms band-energy onset envelopes of the video against the session's;
              20 s windows, normalised cross-correlation; consistent runs = the same audio.
6. label      the stretches as a numbered timeline to an OpenAI model with a strict JSON schema; it
              answers with ids, never times, so every time in the output comes from the audio.
7. output     {"video", "title", "duration", "generated", "method", "phases": [{"start", "end",
              "kind", "label", "singers", "topic", "topic_eu", "meter", "verses": [{"start", "end",
              "singer"}]}]}; sessions add "session", "clips" and "clip" per phase; matched videos add
              "source" ("match" | "ai") per phase and "match" (the runs).

Every API call is priced into <cache>/spend.jsonl. Measured (Dec 2026): a 3.5 h full session from
YouTube about $0.5 and 3 min (most of it the labeller); a 100-min bertsoa.eus session $0.06-0.15; a
1 h TV programme matched to its session $0.1-0.2. Kinds: presentation, agurra, puntuka, binaka,
bakarka, kartzela (ganbara), lau_puntu, buruz_buru, final_agurrak, interval, scoring, interview,
report, other.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

OPENAI = "https://api.openai.com/v1"
KINDS = [
    "presentation",
    "agurra",
    "puntuka",
    "binaka",
    "bakarka",
    "kartzela",
    "lau_puntu",
    "buruz_buru",
    "final_agurrak",
    "interval",
    "scoring",
    "interview",
    "report",
    "other",
]
SR = 16000
HOP = 0.01  # feature frame
STEP = 0.5  # stretch classification step
SEGMENTER = "applause/silence/voice by flatness+loudness, sung-vs-spoken by YIN note ratio (0.5 s steps)"
PRICE_PER_MIN = {"gpt-transcribe": 0.0045, "gpt-4o-transcribe": 0.006, "gpt-4o-mini-transcribe": 0.003}
PRICE_PER_MTOK = {"gpt-6.1-terra": (1.0, 5.0), "gpt-6-luna": (0.1, 0.5)}  # (input, output) $
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def log(*a: object) -> None:
    print(*a, file=sys.stderr, flush=True)


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


class Spend:
    def __init__(self, path: Path):
        self.path = path

    def add(self, what: str, usd: float, **kw) -> None:
        with self.path.open("a") as f:
            f.write(
                json.dumps(
                    {"at": dt.datetime.now().isoformat(timespec="seconds"), "what": what, "usd": round(usd, 5), **kw}
                )
                + "\n"
            )

    def total(self) -> float:
        if not self.path.exists():
            return 0.0
        return sum(json.loads(line)["usd"] for line in self.path.read_text().splitlines() if line.strip())


SPEND: Spend | None = None


def api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY is not set (apikeys run -p personal openai -- …)")
    return key


# -- 1. audio -------------------------------------------------------------------------------


def video_id(arg: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/)([\w-]{11})", arg)
    if m:
        return m.group(1)
    if re.fullmatch(r"[\w-]{11}", arg):
        return arg
    raise SystemExit(f"not a YouTube video: {arg}")


def fetch_video(vid: str, d: Path) -> dict:
    wav = d / "audio16k.wav"
    info_path = d / "audio.info.json"
    if not wav.exists():
        if not info_path.exists() or not [p for p in d.glob("audio.*") if p.suffix not in (".json", ".wav")]:
            log("downloading audio…")
            subprocess.run(
                [
                    "yt-dlp",
                    "-q",
                    "--no-progress",
                    "--no-playlist",
                    "-f",
                    "bestaudio",
                    "--write-info-json",
                    "-o",
                    str(d / "audio.%(ext)s"),
                    f"https://www.youtube.com/watch?v={vid}",
                ],
                check=True,
            )
        src = next(p for p in d.glob("audio.*") if p.suffix not in (".json", ".wav"))
        _to_wav([src], wav)
    info = json.loads(info_path.read_text())
    return {
        "title": info.get("title") or "",
        "description": info.get("description") or "",
        "duration": info.get("duration"),
    }


def _to_wav(srcs: list[Path], wav: Path) -> list[float]:
    """Decode (and join) audio files into one 16 kHz mono WAV; returns each part's duration."""
    import numpy as np
    import soundfile as sf

    log("converting to 16 kHz mono…")
    parts, durs = [], []
    for s in srcs:
        raw = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(s), "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
            check=True,
            capture_output=True,
        ).stdout
        a = np.frombuffer(raw, dtype=np.int16)
        parts.append(a)
        durs.append(len(a) / SR)
    tmp = wav.with_suffix(".tmp.wav")
    sf.write(tmp, np.concatenate(parts), SR, subtype="PCM_16")
    tmp.rename(wav)
    return durs


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def session_clips(spec: str) -> tuple[str, list[dict]]:
    """(slug, [{"title", "mp3"}]) for a bertsoa.eus session slug/URL or a JSON file (file.json#slug)."""
    path, _, key = spec.partition("#")
    if path.endswith(".json") and Path(path).exists():
        data = json.loads(Path(path).read_text())
        if "clips" not in data:
            data = data[key]
        slug = key or Path(path).stem
        return slug, [
            {
                "title": c["title"],
                "mp3": c.get("mp3") or re.sub(r"\.mp4$", ".mp3", c["mp4"]),
                "mp4": c.get("mp4"),
                "url": c.get("bertsoa_url"),
            }
            for c in data["clips"]
        ]
    slug = spec.rstrip("/").split("/")[-1]
    page = _get(f"https://bertsoa.eus/saioak/{slug}")
    hrefs = list(dict.fromkeys(re.findall(r'href="(/bertsoak/[^"]+)"', page)))
    if not hrefs:
        raise SystemExit(f"no clips found on bertsoa.eus for {slug}")
    first = _get(f"https://bertsoa.eus{hrefs[0]}")
    media = {
        h: (u, html.unescape(t))
        for u, t, h in re.findall(r'data-src="([^"]+)"\s+data-title="([^"]*)"\s+data-href="([^"]*)"', first)
    }
    own = re.search(r'<video[^>]*?src="(https://bideoak[^"]+)"', first) or re.search(
        r'src="(https://bideoak[^"]+\.mp4)"', first
    )
    title_own = re.search(r"<title>([^<]+?)\s*-\s*bertsoa\.eus", first)
    if own and hrefs[0] not in media:
        media[hrefs[0]] = (own.group(1), html.unescape(title_own.group(1)) if title_own else "")
    clips = []
    for h in hrefs:
        if h in media:
            u, t = media[h]
            clips.append({"title": t, "mp4": u, "mp3": re.sub(r"\.mp4$", ".mp3", u), "url": "https://bertsoa.eus" + h})
    return slug, clips


def fetch_session(spec: str, d_root: Path) -> tuple[str, Path, dict]:
    slug, clips = session_clips(spec)
    d = d_root / f"session_{slug}"
    d.mkdir(parents=True, exist_ok=True)
    meta_path = d / "session.json"
    wav = d / "audio16k.wav"
    if not wav.exists() or not meta_path.exists():
        files = []
        for i, c in enumerate(clips):
            p = d / f"clip_{i:02d}.mp3"
            if not p.exists() or p.stat().st_size < 1000:
                log(f"downloading clip {i + 1}/{len(clips)}…")
                req = urllib.request.Request(c["mp3"], headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=300) as r:
                    p.write_bytes(r.read())
            files.append(p)
        durs = _to_wav(files, wav)
        t = 0.0
        for c, du in zip(clips, durs, strict=False):
            c["start"], c["end"] = round(t, 2), round(t + du, 2)
            t += du
        meta_path.write_text(json.dumps({"slug": slug, "clips": clips}, ensure_ascii=False, indent=1))
    meta = json.loads(meta_path.read_text())
    meta["duration"] = meta["clips"][-1]["end"]
    meta["title"] = f"bertsoa.eus {slug}"
    meta["description"] = ""
    return slug, d, meta


# -- 2. features ----------------------------------------------------------------------------


def features(d: Path):
    import numpy as np

    path = d / "feats.npz"
    if not path.exists():
        import librosa
        import soundfile as sf

        log("computing pitch and loudness…")
        x, sr = sf.read(d / "audio16k.wav", dtype="float32")
        x = librosa.resample(x, orig_sr=sr, target_sr=8000)
        sr, hop = 8000, 80
        chunk = sr * 600
        f0s, rms, flat = [], [], []
        for i in range(0, len(x), chunk):
            c = x[i : i + chunk + 1024]
            n = min(len(c), chunk) // hop
            f0 = librosa.yin(c, fmin=70, fmax=700, sr=sr, frame_length=512, hop_length=hop)
            S = np.abs(librosa.stft(c, n_fft=512, hop_length=hop))
            f0s.append(f0[:n])
            rms.append(librosa.feature.rms(S=S, frame_length=512)[0][:n])
            flat.append(librosa.feature.spectral_flatness(S=S)[0][:n])
        np.savez_compressed(
            path, f0=np.concatenate(f0s), rms=np.concatenate(rms), flat=np.concatenate(flat), hop=hop / sr
        )
    return np.load(path)


# -- 3. stretches ---------------------------------------------------------------------------


def _runs(labels: list[str]) -> list[list]:
    out: list[list] = []
    for i, lab in enumerate(labels):
        if out and out[-1][0] == lab:
            out[-1][2] = i + 1
        else:
            out.append([lab, i, i + 1])
    return out


def stretches(d: Path, f, bounds: list[float] | None = None) -> dict:
    """Voice stretches between applause and long pauses, with sung/spoken cues. `bounds`: hard cuts."""
    import numpy as np

    path = d / "stretches.json"
    if path.exists():
        return json.loads(path.read_text())
    log("finding applause, pauses and voice…")
    f0, rms, flat = f["f0"], f["rms"], f["flat"]
    st = 12 * np.log2(f0 / 55.0)
    db = 20 * np.log10(rms + 1e-6)
    db -= np.percentile(db, 95)
    loud = db > -32
    dst = np.abs(np.diff(st, prepend=st[0]))

    def long_runs(mask, min_len):
        e = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
        out = np.zeros(len(mask), bool)
        for a, b in zip(e[::2], e[1::2], strict=False):
            if b - a >= min_len:
                out[a:b] = True
        return out

    note = long_runs((dst < 0.12) & loud, 8)
    per = int(STEP / HOP)
    n = len(f0) // per
    half = int(1.0 / HOP)
    labels = []
    for i in range(n):
        c = i * per + per // 2
        w = slice(max(0, c - half), c + half)
        own = db[i * per : (i + 1) * per]
        if np.median(own) < -38:
            labels.append("silence")
        elif np.median(flat[w]) > 0.06 and note[w].mean() < 0.3:
            labels.append("applause")
        else:
            labels.append("voice")
    # runs shorter than 1 s take the label of their neighbours (or the longer one)
    for _ in range(2):
        runs = _runs(labels)
        for k, (lab, a, b) in enumerate(runs):
            if b - a >= 2:
                continue
            prev = runs[k - 1] if k else None
            nxt = runs[k + 1] if k + 1 < len(runs) else None
            new = (prev or nxt or [lab])[0]
            if prev and nxt and prev[0] != nxt[0]:
                new = prev[0] if prev[2] - prev[1] >= nxt[2] - nxt[1] else nxt[0]
            labels[a:b] = [new] * (b - a)
    cuts = sorted(int(round(t / STEP)) for t in (bounds or []))
    segs = [{"kind": lab, "start": a * STEP, "end": b * STEP} for lab, a, b in _runs(labels)]
    out: list[dict] = []
    for s in segs:
        if s["kind"] != "voice":
            continue
        if out:
            last = out[-1]
            gap = s["start"] - last["end"]
            between = [g["kind"] for g in segs if g["start"] >= last["end"] and g["end"] <= s["start"]]
            crosses = any(last["end"] <= c * STEP <= s["start"] for c in cuts)
            if gap < 1.5 and "applause" not in between and not crosses:
                last["end"] = s["end"]
                continue
        out.append({"start": s["start"], "end": s["end"]})
    # hard cuts inside a stretch (clip joins)
    final = []
    for s in out:
        inside = [c * STEP for c in cuts if s["start"] < c * STEP < s["end"]]
        edges = [s["start"], *inside, s["end"]]
        final += [{"start": a, "end": b} for a, b in zip(edges, edges[1:], strict=False)]
    final = [s for s in final if s["end"] - s["start"] >= 2]
    # a long stretch with no applause (puntuka exchanges, verses sung back to back) is cut at its pauses
    silences = [(g["start"], g["end"]) for g in segs if g["kind"] == "silence"]
    split: list[dict] = []
    for s in final:
        if s["end"] - s["start"] > 90:
            cand = [(a + b) / 2 for a, b in silences if s["start"] < a and b < s["end"]]
            # puntuka: answers follow each other with only a short dip between them
            q = int(0.25 / HOP)
            a0 = int(s["start"] / HOP)
            lv = [
                float(np.median(db[a0 + k * q : a0 + (k + 1) * q])) for k in range(int((s["end"] - s["start"]) / 0.25))
            ]
            floor = max(-25.0, float(np.median(lv)) - 12)  # a dip: 12 dB under the singing, or quiet
            cand += [s["start"] + (k + 0.5) * 0.25 for k, v in enumerate(lv) if v < floor]
            inner: list[float] = []
            for t in sorted(cand):
                if t - s["start"] > 6 and s["end"] - t > 6 and (not inner or t - inner[-1] > 6):
                    inner.append(t)
            edges = [s["start"], *inner, s["end"]]
            split += [{"start": a, "end": b} for a, b in zip(edges, edges[1:], strict=False)]
        else:
            split.append(s)
    # an announcement followed straight away by the first verse: cut where speech turns into song
    final = []
    for s in split:
        final += _speech_then_song(s, note, db)
    final = [s for s in final if s["end"] - s["start"] >= 2]
    for s in final:
        a, b = int(s["start"] / HOP), int(s["end"] / HOP)
        nf = note[a:b]
        voiced = loud[a:b]
        s["note"] = round(float(nf.sum() / max(1, voiced.sum())), 2)
        s["db"] = round(float(np.median(db[a:b][voiced])) if voiced.any() else -60.0, 1)
        vf = f0[a:b][nf]
        s["f0"] = round(float(np.median(vf))) if len(vf) > 20 else None
    applause = [{"start": s["start"], "end": s["end"]} for s in segs if s["kind"] == "applause"]
    res = {"segmenter": SEGMENTER, "stretches": final, "applause": applause}
    path.write_text(json.dumps(res))
    return res


def _speech_then_song(s: dict, note, db) -> list[dict]:
    """Split [speech][song] at the change point when the contrast in note ratio is clear."""
    import numpy as np

    if s["end"] - s["start"] < 30:
        return [s]
    per = int(STEP / HOP)
    a0 = int(s["start"] / HOP)
    n_steps = int((s["end"] - s["start"]) / STEP)
    nt = np.array([note[a0 + k * per : a0 + (k + 1) * per].mean() for k in range(n_steps)])
    lv = np.array([np.median(db[a0 + k * per : a0 + (k + 1) * per]) for k in range(n_steps)])
    best, at = 0.0, None
    for k in range(int(8 / STEP), n_steps - int(15 / STEP)):
        before, after = nt[:k].mean(), nt[k:].mean()
        if before > 0.3 or after - before < 0.15:
            continue
        score = after - before + 0.01 * (np.median(lv[k:]) - np.median(lv[:k]))
        if score > best:
            best, at = score, k
    if at is None:
        return [s]
    t = s["start"] + at * STEP
    return [{"start": s["start"], "end": t}, {"start": t, "end": s["end"]}]


def looks_spoken(s: dict) -> bool:
    return s["note"] < 0.42


# -- 4. asr ---------------------------------------------------------------------------------


def _post_audio(mp3: bytes, model: str, prompt: str, seconds: float) -> str:
    key = api_key()
    b = uuid.uuid4().hex
    body = (
        b"".join(
            f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            for k, v in (("model", model), ("response_format", "json"), ("prompt", prompt))
        )
        + (
            f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="a.mp3"\r\n'
            f"Content-Type: audio/mpeg\r\n\r\n"
        ).encode()
        + mp3
        + f"\r\n--{b}--\r\n".encode()
    )
    for attempt in range(5):
        req = urllib.request.Request(
            f"{OPENAI}/audio/transcriptions",
            data=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={b}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                text = json.load(r).get("text", "")
            if SPEND:
                SPEND.add(f"asr {model}", PRICE_PER_MIN.get(model, 0.006) * seconds / 60, seconds=round(seconds, 1))
            return text
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(2**attempt * 2)
                continue
            raise SystemExit(f"transcription failed: {e.code} {e.read().decode()[:300]}") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt < 4:
                time.sleep(2**attempt * 2)
                continue
            raise
    return ""


def _clip_mp3(wav: Path, a: float, b: float) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-ss",
            f"{a:.2f}",
            "-t",
            f"{b - a:.2f}",
            "-i",
            str(wav),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "48k",
            "-f",
            "mp3",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout


class LocalASR:
    """A Basque Whisper on this machine (faster-whisper / CTranslate2)."""

    def __init__(self, model: str):
        from faster_whisper import WhisperModel

        try:
            import torch

            dev = "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            dev = "cpu"
        self.m = WhisperModel(model, device=dev, compute_type="float16" if dev == "cuda" else "int8")

    def __call__(self, wav: Path, a: float, b: float, prompt: str) -> str:
        import numpy as np
        import soundfile as sf

        x, _ = sf.read(wav, start=int(a * SR), stop=int(b * SR), dtype="float32")
        segs, _ = self.m.transcribe(np.asarray(x), language="eu", beam_size=5, initial_prompt=prompt[:200])
        return " ".join(s.text.strip() for s in segs)


def asr_plan(st: list[dict], full: set[int], snippet: float) -> list[tuple[int, float, float]]:
    """(stretch index, start, end) requests: whole spoken stretches in <= 90 s chunks, else a snippet."""
    jobs = []
    for i, s in enumerate(st):
        a, b = s["start"], s["end"]
        if i in full:
            while b - a > 90:
                jobs.append((i, a, a + 90))
                a += 90
            if b - a >= 1:
                jobs.append((i, a, b))
        elif b - a >= 3:
            jobs.append((i, a, min(b, a + snippet)))
    return jobs


def transcribe(d: Path, jobs: list[tuple[int, float, float]], ctx: str, model: str, workers: int = 8) -> dict[int, str]:
    wav = d / "audio16k.wav"
    out_dir = d / "asr" / re.sub(r"[^\w.-]", "_", model)
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        "Euskara. Bertsolari txapelketa: aurkezlea, gai-jartzailea (ariketak: agurra, zortziko handia, "
        "zortziko txikia, hamarreko txikia, puntuka, bakarka, ganbara; gaiak) eta bertsoak. " + ctx
    )[:900]

    def name(a, b):
        return out_dir / f"{a:.1f}_{b:.1f}.json"

    todo = [j for j in jobs if not name(j[1], j[2]).exists()]
    if todo:
        log(f"transcribing {len(todo)} pieces ({sum(b - a for _, a, b in todo) / 60:.0f} min of audio) with {model}…")
    local = LocalASR(model) if "/" in model else None

    def run(job):
        _, a, b = job
        text = local(wav, a, b, prompt) if local else _post_audio(_clip_mp3(wav, a, b), model, prompt, b - a)
        name(a, b).write_text(json.dumps({"start": a, "end": b, "text": text}, ensure_ascii=False))

    if local:
        for k, j in enumerate(todo):
            run(j)
            if k % 20 == 0:
                log(f"  {k}/{len(todo)}")
    else:
        with concurrent.futures.ThreadPoolExecutor(workers) as ex:
            list(ex.map(run, todo))
    texts: dict[int, str] = {}
    for i, a, b in jobs:
        t = json.loads(name(a, b).read_text())["text"].strip()
        texts[i] = (texts.get(i, "") + " " + t).strip()
    return texts


# -- 5. match -------------------------------------------------------------------------------


def envelope(d: Path):
    """4-band log-energy onset envelope, 50 ms hop: robust to different mixes of the same event."""
    import numpy as np

    path = d / "env.npy"
    if not path.exists():
        import soundfile as sf
        from scipy.signal import resample_poly, stft

        x, sr = sf.read(d / "audio16k.wav", dtype="float32")
        x = resample_poly(x, 1, 2).astype("float32")
        sr = 8000
        envs = []
        for i in range(0, len(x), sr * 600):
            c = x[i : i + sr * 600]
            fr, _, Z = stft(c, sr, nperseg=512, noverlap=512 - 400, boundary=None, padded=False)
            P = np.abs(Z) ** 2
            E = np.stack(
                [
                    np.log(P[(fr >= a) & (fr < b)].sum(0) + 1e-9)
                    for a, b in ((100, 300), (300, 700), (700, 1500), (1500, 3500))
                ]
            )
            envs.append(E)
        E = np.concatenate(envs, axis=1)
        np.save(path, np.diff(E, axis=1, prepend=E[:, :1]).astype("float32"))
    return np.load(path)


def match(video_env, session_env, win=20.0, hop=5.0, threshold=0.3) -> list[dict]:
    """Runs where the video plays the session's audio: [{"start", "end", "offset"}] (session = video + offset)."""
    import numpy as np
    from scipy.signal import fftconvolve

    fps = 20.0
    W, H = int(win * fps), int(hop * fps)
    S = session_env
    # local mean/std of the session envelope for every window position
    ones = np.ones(W)
    s_mean = np.stack([np.convolve(S[b], ones, "valid") / W for b in range(4)])
    s_sq = np.stack([np.convolve(S[b] ** 2, ones, "valid") / W for b in range(4)])
    s_sd = np.sqrt(np.maximum(s_sq - s_mean**2, 1e-9))
    hits = []
    for k in range(0, video_env.shape[1] - W, H):
        score = np.zeros(S.shape[1] - W + 1)
        for b in range(4):
            g = video_env[b, k : k + W]
            g = (g - g.mean()) / (g.std() + 1e-9)
            score += fftconvolve(S[b], g[::-1], mode="valid") / (s_sd[b] * W)
        score /= 4
        j = int(score.argmax())
        far = np.r_[score[: max(0, j - 100)], score[j + 100 :]]
        hits.append((k / fps, j / fps - k / fps, float(score[j]), float(far.max() if len(far) else 0)))
    runs: list[dict] = []
    for t, off, sc, second in hits:
        ok = sc >= threshold and sc > 1.5 * second
        if not ok:
            continue
        if runs and abs(runs[-1]["offset"] - off) < 1.0 and t - runs[-1]["end"] <= hop + 0.01:
            runs[-1]["end"] = t + win
            runs[-1]["scores"].append(sc)
        else:
            runs.append({"start": t, "end": t + win, "offset": off, "scores": [sc]})
    runs = [r for r in runs if len(r["scores"]) >= 2]
    # neighbouring runs overlap by up to a window: cut where the two offsets fit the audio best
    for a, b in zip(runs, runs[1:], strict=False):
        if a["end"] > b["start"]:
            a["end"], b["start"] = _cut(video_env, S, a, b, fps)
    return [
        {
            "start": round(r["start"], 1),
            "end": round(r["end"], 1),
            "offset": round(r["offset"], 2),
            "score": round(sum(r["scores"]) / len(r["scores"]), 3),
        }
        for r in runs
    ]


def _cut(V, S, a: dict, b: dict, fps: float) -> tuple[float, float]:
    """Where run a hands over to run b: the split that maximises the summed per-frame agreement."""
    import numpy as np

    lo, hi = int(b["start"] * fps), int(a["end"] * fps)

    def agree(offset):
        out = []
        for k in range(lo, hi):
            j = k + int(round(offset * fps))
            if 0 <= j < S.shape[1] and k < V.shape[1]:
                out.append(float(np.dot(V[:, k], S[:, j])))
            else:
                out.append(-1e9)
        # smooth over 1 s
        return np.convolve(out, np.ones(int(fps)) / fps, "same")

    ga, gb = agree(a["offset"]), agree(b["offset"])
    best = max(range(len(ga) + 1), key=lambda m: ga[:m].sum() + gb[m:].sum())
    t = (lo + best) / fps
    return t, t


# -- 6. label -------------------------------------------------------------------------------

VERSE_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ids", "singer", "starts_with_announcement"],
    "properties": {
        "ids": {"type": "array", "items": {"type": "string"}},
        "singer": {"type": ["string", "null"]},
        "starts_with_announcement": {"type": "boolean"},
    },
}

COMMON = """Context: a bertsolari championship (bertsolari txapelketa) session: Basque improvised sung verse. \
A presenter; a gai-jartzailea who announces each exercise: the singers, the meter (zortziko txikia, \
zortziko handia/nagusia, hamarreko txikia…), how many verses ("hiruna bertso"), who starts ("Amets \
hasita") and the topic (gaia), usually read twice, often casting the singers in roles ("Amets eta \
Gorka, lagunak zarete…"); then the bertsolariak sing, applause after each verse. Exercises: agurra \
(greeting, one verse each), binaka (two singers alternate, 3 verses each = 6), puntuka / puntua emanda \
(short verses answering a line, "puntua", given by the gai-jartzailea or by the other singer), bakarka \
(one singer, 3 verses), kartzela / ganbara (one singer alone, 3 verses on the same topic as the others, \
the rest waited in the "ganbara"), bukaerako agurra (closing greeting verse each).

The audio was cut into numbered stretches of voice (V…), split at applause and pauses. A stretch \
shows its start time, length, `note` (share of sustained pitch: sung verses are usually >= 0.45, \
speech <= 0.35, but some singers sing in a speech-like way), its median pitch (women ~180-300 Hz, men \
~100-180 Hz: use it to tell alternating singers apart) and its machine transcription (Basque; whole \
for spoken-looking stretches, only the first seconds of sung ones; names and words are often \
misspelt). A verse (bertso) is normally one stretch ending in applause and lasting 25-80 s (puntuka \
answers 8-25 s); a verse cut by a long pause shows as two or three consecutive stretches: list them \
all in its `ids`. Stretches that are speech (announcements, presenter, scores) are not verses: a \
stretch whose transcript is the gai-jartzailea talking to the singers ("…zarete", "…zara", "X hasita", \
"hiruna bertso") is never put in a verse on its own, even when its `note` is high. But when the \
announcement and the first verse ran together into one stretch (a long stretch whose transcript starts \
with the announcement, the singing being cut off), list it as the first verse with \
starts_with_announcement true (false otherwise), so its start is moved to where the singing begins.
topic: the gai in Spanish, short (max ~12 words); topic_eu: the gai as the gai-jartzailea said it in \
Basque, cleaned up (one or two sentences); empty strings when there is none (agurra, talk)."""

SESSION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["clips"],
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["clip", "topic", "topic_eu", "meter", "verses"],
                "properties": {
                    "clip": {"type": "integer"},
                    "topic": {"type": "string"},
                    "topic_eu": {"type": "string"},
                    "meter": {"type": ["string", "null"]},
                    "verses": {"type": "array", "items": VERSE_ITEM},
                },
            },
        }
    },
}

SESSION_INSTRUCTIONS = (
    COMMON
    + """

The session comes as clips, one per exercise (or per singer for agurra/ganbara/bakarka); each clip's \
title gives the exercise and the singers, so you only add, per clip: the topic, the meter (as said in \
Basque, e.g. "Zortziko handia", or null), and the verses: which stretches are verses and who sings each. \
In binaka the first-named or "X hasita" singer starts and they alternate; check against the pitch. In \
puntuka both singers alternate short answers. Answer for every clip, with its clip number."""
)

FREE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["singers_in_video", "phases"],
    "properties": {
        "singers_in_video": {"type": "array", "items": {"type": "string"}},
        "phases": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["first_id", "kind", "label", "singers", "topic", "topic_eu", "meter", "verses"],
                "properties": {
                    "first_id": {"type": "string"},
                    "kind": {"type": "string", "enum": KINDS},
                    "label": {"type": "string"},
                    "singers": {"type": "array", "items": {"type": "string"}},
                    "topic": {"type": "string"},
                    "topic_eu": {"type": "string"},
                    "meter": {"type": ["string", "null"]},
                    "verses": {"type": "array", "items": VERSE_ITEM},
                },
            },
        },
    },
}

FREE_INSTRUCTIONS = (
    COMMON
    + """

This is a video: a full session, or a TV programme/compilation made from sessions (with interviews \
and reports between bertsoaldiak). Split it into phases in time order covering every stretch you \
are given: first_id is the stretch where a phase begins (an exercise's announcement, or its first \
verse when the announcement was cut). Each announced exercise for one singer or pair is its own \
phase; agurra and bukaerako agurrak are one phase each with all their verses. Kinds: presentation \
(opening, programme intro), agurra, binaka, puntuka, bakarka, kartzela (also "ganbara"), lau_puntu, \
buruz_buru (final head-to-head), final_agurrak, interval (break, studio talk), scoring (results), \
interview (someone interviewed or talking to camera), report (narrated piece, voice-over), other. \
Lines marked MATCHED are parts already identified from the session's own recording: do not make \
phases for them; they only give you context.
label: short, like "Binaka · Zortziko handia", "Puntuka · Saioa Alkaiza eta Amets Arzallus", \
"Bakarka · Amets Arzallus", "Agurrak", "Elkarrizketa · Nahia Sasco", "Aurkezpena". singers: full \
names (use the title/description/known names to fix misspellings)."""
)


def stretch_line(sid: str, s: dict, text: str, rel: float = 0.0) -> str:
    pitch = f", {s['f0']} Hz" if s.get("f0") else ""
    return f"{sid:>5} {hms(s['start'] - rel)} {s['end'] - s['start']:.0f} s, note {s['note']:.2f}{pitch}: " + " ".join(
        text.split()
    )


def ask(d: Path, name: str, model: str, effort: str, instructions: str, text: str, schema: dict, force: bool) -> dict:
    path = d / f"{name}_{re.sub(r'[^\w.-]', '_', model)}.json"
    (d / f"{name}_input.txt").write_text(text)
    if path.exists() and not force:
        return json.loads(path.read_text())
    log(f"labelling with {model} ({len(text) // 1000} k characters)…")
    body = json.dumps(
        {
            "model": model,
            "instructions": instructions,
            "input": text,
            "store": False,
            "reasoning": {"effort": effort},
            "text": {"format": {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}},
        }
    ).encode()
    for attempt in range(4):
        req = urllib.request.Request(
            f"{OPENAI}/responses",
            data=body,
            headers={"Authorization": f"Bearer {api_key()}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=1200) as r:
                resp = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise SystemExit(f"labeller failed: {e.code} {e.read().decode()[:500]}") from None
    u = resp.get("usage") or {}
    pin, pout = PRICE_PER_MTOK.get(model, (1.0, 5.0))
    cached = (u.get("input_tokens_details") or {}).get("cached_tokens", 0)
    usd = ((u.get("input_tokens", 0) - cached) * pin + cached * pin / 20 + u.get("output_tokens", 0) * pout) / 1e6
    if SPEND:
        SPEND.add(f"label {model}", usd, input=u.get("input_tokens"), output=u.get("output_tokens"))
    raw = "".join(
        p.get("text", "")
        for it in resp.get("output") or []
        if it.get("type") == "message"
        for p in it.get("content") or []
        if p.get("type") == "output_text"
    )
    answer = json.loads(raw)
    answer["_usage"] = u
    path.write_text(json.dumps(answer, ensure_ascii=False, indent=1))
    return answer


# -- clip titles -> kind, singers, meter ----------------------------------------------------

METERS = [
    "zortziko handia",
    "zortziko nagusia",
    "zortziko txikia",
    "hamarreko handia",
    "hamarreko txikia",
    "seiko motza",
    "seiko handia",
    "hamaikako",
    "zazpiko",
]


def parse_title(title: str) -> dict:
    t = " ".join(title.split())
    head, _, rest = t.partition(". ")
    h = head.lower()
    singers = [s.strip() for s in re.split(r"\s+eta\s+|,\s*", rest) if s.strip()] if rest else []
    meter = next((m.capitalize() for m in METERS if m in h), None)
    if "bukaera" in h or "txapel" in h:
        kind, lab = "final_agurrak", "Bukaerako agurra"
    elif "agur" in h:
        kind, lab = "agurra", "Agurra"
    elif meter or "binaka" in h:
        kind, lab = "binaka", f"Binaka · {meter or head}"
    elif "puntu" in h and "lau" in h:
        kind, lab = "lau_puntu", "Lau puntu"
    elif "puntu" in h:
        kind, lab = "puntuka", "Puntuka" if "puntuka" in h or "puntuak" in h else "Puntua emanda"
    elif "bakarka" in h:
        kind, lab = "bakarka", "Bakarka"
        if not singers and len(head.split()) > 1:  # "Bakarka Miren Artetxe"
            singers = [" ".join(head.split()[1:])]
    elif "ganbara" in h or "kartzela" in h:
        kind, lab = "kartzela", "Ganbara" if "ganbara" in h else "Kartzela"
    elif "buruz" in h:
        kind, lab = "buruz_buru", "Buruz buru"
    else:
        kind, lab = "other", head
    if kind != "binaka" and singers:
        lab += " · " + " eta ".join(singers)
    return {"kind": kind, "label": lab, "singers": singers, "meter": meter}


# -- pipelines ------------------------------------------------------------------------------


def run_session(spec: str, args) -> dict:
    slug, d, meta = fetch_session(spec, args.cache)
    global SPEND
    SPEND = Spend(args.cache / "spend.jsonl")
    f = features(d)
    clips = meta["clips"]
    st = stretches(d, f, [c["start"] for c in clips[1:]])["stretches"]
    for s in st:
        mid = (s["start"] + s["end"]) / 2
        s["clip"] = next(i for i, c in enumerate(clips) if c["start"] <= mid < c["end"] + 0.01)
    # whole: spoken-looking stretches and each clip's first stretch (the announcement)
    first = {}
    for i, s in enumerate(st):
        first.setdefault(s["clip"], i)
    full = {i for i, s in enumerate(st) if looks_spoken(s)} | set(first.values())
    texts = transcribe(d, asr_plan(st, full, 6.0), "", args.asr)
    lines = []
    for ci, c in enumerate(clips):
        info = parse_title(c["title"])
        lines.append(f"\nCLIP {ci}: «{c['title']}» (kind {info['kind']}; {hms(c['end'] - c['start'])} long)")
        for i, s in enumerate(st):
            if s["clip"] == ci:
                lines.append(stretch_line(f"V{i}", s, texts.get(i, ""), rel=c["start"]))
    ans = ask(
        d,
        "label_session",
        args.model,
        args.effort,
        SESSION_INSTRUCTIONS,
        "\n".join(lines).strip(),
        SESSION_SCHEMA,
        args.relabel,
    )
    by_clip = {a["clip"]: a for a in ans["clips"]}
    phases = []
    for ci, c in enumerate(clips):
        info = parse_title(c["title"])
        a = by_clip.get(ci, {"topic": "", "topic_eu": "", "meter": None, "verses": []})
        verses = _verses(a["verses"], st, lambda s, ci=ci: s["clip"] == ci, f)
        phases.append(
            {
                "start": c["start"],
                "end": c["end"],
                "kind": info["kind"],
                "label": info["label"],
                "singers": info["singers"],
                "topic": a["topic"],
                "topic_eu": a["topic_eu"],
                "meter": info["meter"] or a["meter"],
                "verses": verses,
                "clip": ci,
            }
        )
    return {
        "video": None,
        "session": slug,
        "title": meta["title"],
        "duration": round(meta["duration"], 1),
        "generated": now(),
        "method": method(args),
        "phases": phases,
        "clips": [
            {
                "title": c["title"],
                "start": c["start"],
                "end": c["end"],
                "mp3": c["mp3"],
                "mp4": c.get("mp4"),
                "url": c.get("url"),
            }
            for c in clips
        ],
    }


def note_and_level(f):
    """Per 10 ms frame: is it part of a sung note, and its loudness (dB under the file's loud level)."""
    import numpy as np

    st = 12 * np.log2(f["f0"] / 55.0)
    db = 20 * np.log10(f["rms"] + 1e-6)
    db -= np.percentile(db, 95)
    m = (np.abs(np.diff(st, prepend=st[0])) < 0.12) & (db > -32)
    e = np.flatnonzero(np.diff(np.r_[0, m.astype(np.int8), 0]))
    note = np.zeros(len(m), bool)
    for a, b in zip(e[::2], e[1::2], strict=False):
        if b - a >= 8:
            note[a:b] = True
    return note, db


def song_start(s: dict, note, db) -> float | None:
    """Where singing starts inside a stretch that begins with speech (looser than _speech_then_song)."""
    import numpy as np

    per = int(STEP / HOP)
    a0 = int(s["start"] / HOP)
    n = int((s["end"] - s["start"]) / STEP)
    nt = np.array([note[a0 + k * per : a0 + (k + 1) * per].mean() for k in range(n)])
    lv = np.array([np.median(db[a0 + k * per : a0 + (k + 1) * per]) for k in range(n)])
    best, at = 0.08, None
    for k in range(int(5 / STEP), n - int(25 / STEP)):  # a verse lasts 25 s or more
        if nt[:k].mean() > 0.32:
            continue
        score = nt[k:].mean() - nt[:k].mean() + 0.01 * (np.median(lv[k:]) - np.median(lv[:k]))
        if score > best:
            best, at = score, k
    return None if at is None else s["start"] + at * STEP


def _verses(items: list[dict], st: list[dict], ok, f=None) -> list[dict]:
    out = []
    nl = None
    for v in items:
        idx = [int(i[1:]) for i in v["ids"] if re.fullmatch(r"V\d+", i) and int(i[1:]) < len(st)]
        idx = [i for i in idx if ok(st[i])]
        if idx:
            start = min(st[i]["start"] for i in idx)
            first = min(idx, key=lambda i: st[i]["start"])
            if v.get("starts_with_announcement") and len(idx) > 1 and st[first]["end"] - st[first]["start"] < 35:
                start = min(st[i]["start"] for i in idx if i != first)  # the first piece is the announcement
            elif v.get("starts_with_announcement") and f is not None and st[first]["end"] - st[first]["start"] >= 35:
                nl = nl or note_and_level(f)
                start = song_start(st[first], *nl) or start
            out.append(
                {"start": round(start, 1), "end": round(max(st[i]["end"] for i in idx), 1), "singer": v["singer"]}
            )
    out.sort(key=lambda v: v["start"])
    return out


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def method(args) -> dict:
    return {"asr": args.asr, "segmenter": SEGMENTER, "labeller": f"{args.model} (reasoning {args.effort})"}


def run_video(vid: str, args) -> dict:
    d = args.cache / vid
    d.mkdir(parents=True, exist_ok=True)
    global SPEND
    SPEND = Spend(args.cache / "spend.jsonl")
    meta = fetch_video(vid, d)
    f = features(d)
    st = stretches(d, f)["stretches"]
    duration = float(meta["duration"] or st[-1]["end"])
    runs, session = [], None
    if args.match:
        session = run_session(args.match, args)
        sd = args.cache / f"session_{session['session']}"
        mpath = d / f"match_{session['session']}.json"
        if not mpath.exists():
            log("matching against the session's audio…")
            mpath.write_text(json.dumps(match(envelope(d), envelope(sd))))
        runs = json.loads(mpath.read_text())
        log(
            f"matched {sum(r['end'] - r['start'] for r in runs) / 60:.1f} of {duration / 60:.0f} min "
            f"in {len(runs)} runs"
        )

    def matched(s):
        mid = (s["start"] + s["end"]) / 2
        return any(r["start"] <= mid < r["end"] for r in runs)

    free = [i for i, s in enumerate(st) if not matched(s)]
    phases: list[dict] = []
    # matched runs: the session's phases and verses, moved to the video's time
    for r in runs:
        off = r["offset"]
        for p in session["phases"]:
            a, b = max(r["start"], p["start"] - off), min(r["end"], p["end"] - off)
            vs = [
                {
                    "start": round(max(a, v["start"] - off), 1),
                    "end": round(min(b, v["end"] - off), 1),
                    "singer": v["singer"],
                    "_key": v["start"],
                }
                for v in p["verses"]
                if v["end"] - off > a + 3 and v["start"] - off < b - 3
            ]
            if b - a < 20 and not any(v["end"] - v["start"] >= 10 for v in vs):
                continue  # a sliver at a run's edge (the window overlaps a cut in the programme)
            phases.append(
                {
                    **{k: p[k] for k in ("kind", "label", "singers", "topic", "topic_eu", "meter")},
                    "start": round(a, 1),
                    "end": round(b, 1),
                    "verses": vs,
                    "source": "match",
                    "clip": p["clip"],
                    "session_start": round(a + off, 1),
                }
            )
    if free:
        full = {i for i in free if looks_spoken(st[i])}
        ctx = " ".join((meta["title"] + ". " + meta["description"][:400]).split())
        texts = transcribe(
            d,
            asr_plan([st[i] if i in free else {**st[i], "end": st[i]["start"]} for i in range(len(st))], full, 10.0),
            ctx,
            args.asr,
        )
        items = [(s["start"], stretch_line(f"V{i}", s, texts.get(i, ""))) for i, s in enumerate(st) if i in set(free)]
        for p in phases:
            items.append(
                (
                    p["start"],
                    f"      {hms(p['start'])}–{hms(p['end'])} MATCHED: {p['label']}"
                    + (f" ({', '.join(p['singers'])})" if p["singers"] else ""),
                )
            )
        items.sort(key=lambda x: x[0])
        names = sorted({n for p in (session["phases"] if session else []) for n in p["singers"]})
        head = (
            f"Video title: {meta['title']}\nDescription: {meta['description'][:1500]}\n"
            + (f"Bertsolaris of the session it shows: {', '.join(names)}\n" if names else "")
            + f"Duration: {hms(duration)}\n\nTimeline:\n"
        )
        ans = ask(
            d,
            "label_video" + (f"_match_{session['session']}" if session else ""),
            args.model,
            args.effort,
            FREE_INSTRUCTIONS,
            head + "\n".join(x[1] for x in items),
            FREE_SCHEMA,
            args.relabel,
        )
        for p in ans["phases"]:
            m = re.fullmatch(r"V(\d+)", p["first_id"])
            if not m or int(m.group(1)) >= len(st):
                continue
            verses = _verses(p["verses"], st, lambda s: not matched(s), f)
            start = st[int(m.group(1))]["start"]
            if verses:
                start = min(start, verses[0]["start"])
            phases.append(
                {
                    **{k: p[k] for k in ("kind", "label", "singers", "topic", "topic_eu", "meter")},
                    "start": round(start, 1),
                    "end": None,
                    "verses": verses,
                    "source": "ai",
                }
            )
    phases = _tidy(phases, duration)
    out = {
        "video": vid,
        "title": meta["title"],
        "duration": duration,
        "generated": now(),
        "method": method(args),
        "phases": phases,
    }
    if args.match:
        out["method"]["match"] = f"band-envelope cross-correlation against bertsoa.eus session {session['session']}"
        out["match"] = {"session": session["session"], "runs": runs}
    return out


def _tidy(phases: list[dict], duration: float) -> list[dict]:
    """Time order, no overlaps, contiguous: an AI phase ends where the next phase starts."""
    phases.sort(key=lambda p: p["start"])
    out: list[dict] = []
    for p in phases:
        last = out[-1] if out else None
        if (
            last
            and p.get("source") == last.get("source") == "match"
            and p["clip"] == last["clip"]
            and p["start"] - last["end"] < 3
        ):
            last["end"] = max(last["end"], p["end"])  # one exercise matched in pieces (the edit cut pauses)
            for v in p["verses"]:
                prev = last["verses"][-1] if last["verses"] else None
                if prev and (prev.get("_key") == v.get("_key") or v["start"] < prev["end"] - 1):
                    prev["end"] = max(prev["end"], v["end"])  # the same verse, cut by the edit
                else:
                    last["verses"].append(v)
            continue
        if (
            out
            and p.get("source") != "match"
            and out[-1].get("source") != "match"
            and p["kind"] == out[-1]["kind"]
            and p["kind"] in ("presentation", "interval", "other", "interview", "report")
            and p["label"] == out[-1]["label"]
        ):
            continue
        out.append(p)
    if out and out[0]["start"] > 0 and out[0].get("source") != "match":
        out[0]["start"] = 0.0
    for a, b in zip(out, out[1:], strict=False):
        if a.get("end") is None or a["end"] > b["start"] or (a.get("source") != "match"):
            a["end"] = b["start"]
    if out and out[-1].get("end") is None:
        out[-1]["end"] = round(duration, 1)
    out = [p for p in out if p["end"] - p["start"] >= 3]  # an AI phase squeezed out by a matched one
    for p in out:
        p["verses"] = [v for v in p["verses"] if v["start"] < p["end"]]
        for v in p["verses"]:
            v["end"] = min(v["end"], p["end"])
            v.pop("_key", None)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video", nargs="?", help="YouTube URL or id")
    ap.add_argument("--session", help="bertsoa.eus session slug/URL, or clips JSON (file.json#slug)")
    ap.add_argument("--match", help="with a video: a bertsoa.eus session it shows parts of")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--cache", type=Path, default=Path(os.environ.get("BERTSO_CACHE", "~/.cache/bertso_phases")))
    ap.add_argument(
        "--asr",
        default="gpt-transcribe",
        help="OpenAI transcription model, or a faster-whisper model id (has a /) to run locally",
    )
    ap.add_argument("--model", default="gpt-6.1-terra", help="labeller model (OpenAI Responses API)")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    ap.add_argument("--relabel", action="store_true", help="redo the labelling step")
    args = ap.parse_args()
    args.cache = args.cache.expanduser()
    args.cache.mkdir(parents=True, exist_ok=True)
    before = Spend(args.cache / "spend.jsonl").total()
    if args.session and not args.video:
        out = run_session(args.session, args)
    elif args.video:
        out = run_video(video_id(args.video), args)
    else:
        raise SystemExit("give a YouTube video or --session")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    n = sum(len(p["verses"]) for p in out["phases"])
    spent = Spend(args.cache / "spend.jsonl").total()
    log(
        f"{len(out['phases'])} phases, {n} verses -> {args.out} · "
        f"API ${spent - before:.3f} this run, ${spent:.2f} in all"
    )


if __name__ == "__main__":
    main()
