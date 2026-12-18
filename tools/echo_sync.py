"""Generate and measure a quiet A/B/A sync check. Never opens a microphone or speaker."""

import argparse
import wave
from pathlib import Path

import numpy as np

RATE = 16000
# The gaps give time to mute the other output. The irregular rhythm identifies each pulse.
TIMES = np.array(
    [
        4,
        5.2,
        7.1,
        8.6,
        10.9,
        12.6,
        14,
        16,
        24,
        25.7,
        27.1,
        29.4,
        30.6,
        32.6,
        34.5,
        36,
        44,
        46.3,
        47.8,
        49.8,
        51.5,
        52.7,
        54.6,
        56,
    ]
)


def pulse():
    t = np.arange(round(0.055 * RATE)) / RATE
    return np.sin(2 * np.pi * (600 * t + 26000 * t**2)) * np.hanning(len(t))


def generate(path):
    samples = np.zeros(60 * RATE)
    tone = pulse()
    for start in np.rint(TIMES * RATE).astype(int):
        samples[start : start + len(tone)] = tone
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        file.writeframes(np.rint(samples * 3000).astype("<i2").tobytes())


def measure(samples):
    if not 50 * RATE <= len(samples) <= 180 * RATE:
        raise ValueError("Graba los tres tramos completos en una toma de 50 a 180 segundos.")
    tone = pulse()
    size = 1 << (len(samples) + len(tone) - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(samples, size) * np.fft.rfft(tone, size).conj(), size)
    score = np.abs(corr[: len(samples)])
    # Keep one arrival per pulse. Match the first block before locating the others.
    peaks = []
    floor = max(1e-8, np.median(score) * 12)
    for _ in range(60):
        i = int(score.argmax())
        if score[i] <= floor:
            break
        peaks.append(i / RATE)
        score[max(0, i - RATE // 2) : i + RATE // 2] = 0
    if len(peaks) < 18:
        raise ValueError("Faltan pulsos. Revisa los silencios y el nivel de grabación.")
    offsets = np.asarray(peaks)[:, None] - TIMES
    anchors = offsets[:, :8].ravel()

    def matches(start):
        return (np.abs(offsets[:, :8] - start).min(axis=0) < 0.04).sum()

    origin = max(anchors, key=matches)
    medians = []
    for block in np.split(offsets, 3, axis=1):
        nearest = block[np.abs(block - origin).argmin(axis=0), np.arange(8)]
        valid = nearest[np.abs(nearest - origin) < 0.48]
        if len(valid) < 6 or np.ptp(valid) > 0.015:
            raise ValueError("Medición inestable o incompleta. Repite la toma sin pausar ni mover el móvil.")
        medians.append(float(np.median(valid)))
    first, echo, last = medians
    if abs(last - first) > 0.015:
        raise ValueError("La referencia se desplazó más de 15 ms. Repite antes de ajustar.")
    return round(1000 * (echo - (first + last) / 2), 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "measure"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "generate":
        generate(args.path)
        print(args.path.resolve())
        return
    try:
        with wave.open(str(args.path), "rb") as file:
            if (file.getnchannels(), file.getsampwidth(), file.getframerate()) != (1, 2, RATE):
                parser.error("Se necesita WAV mono PCM 16 bits a 16 kHz.")
            samples = np.frombuffer(file.readframes(181 * RATE), dtype="<i2")
        delta = measure(samples)
    except (OSError, EOFError, wave.Error, ValueError) as error:
        parser.error(str(error))
    print(f"Echo frente a HomePod: {delta:+.1f} ms (+ tarde, − pronto).")


if __name__ == "__main__":
    main()
