"""Evaluate the next-day predictor on synthetic sequences, with no diary or network access."""

import math
import random
from datetime import date, timedelta
from statistics import mean

from atalaya_server.nutrition import forecast

SCENARIOS = ("Estable", "Pendiente", "Ciclo semanal", "Deriva", "Actividad", "Cambios", "Huecos", "Ruido")
DAY = timedelta(days=1)


def simulate(name, seed, length=180):
    rng = random.Random(seed)
    start = date(2026, 1, 1)
    series = {}
    level, movement = rng.uniform(55, 105), 0
    phase = rng.uniform(0, math.tau)
    swing = rng.uniform(0.18, 0.48)
    for i in range(length):
        minutes = rng.choice([0, 0, 25, 50, 80])
        active = 330 + 6 * minutes + rng.gauss(0, 40)
        intake = 2200 + rng.gauss(0, 275)
        noise = 0.27 if name not in ("Deriva", "Cambios", "Actividad") else 0
        weight = level + rng.gauss(0, noise)
        if name == "Ciclo semanal":
            weight += swing * math.sin(math.tau * i / 7 + phase)
        if name == "Ruido":
            weight += rng.gauss(0, 0.34)
        day = start + i * DAY
        row = dict(minutes=minutes, active=active, intake=intake, closed=rng.random() < 0.9)
        if name != "Huecos" or rng.random() > 0.25:
            row["weight"] = round(weight, 2)
        series[day] = row
        if name in ("Pendiente", "Huecos"):
            level -= 0.03
        elif name == "Deriva":
            level += rng.gauss(-0.02, 0.22)
        elif name == "Cambios":
            movement = 0.7 * movement + rng.gauss(0, 0.18)
            level += movement
        elif name == "Actividad":
            level += 0.0004 * (intake - 2200 - active + 510) + rng.gauss(0, 0.12)
    return series


def compare(replay, name, seeds):
    errors, naive, hits = [], [], []
    for seed in seeds:
        days = simulate(name, seed)
        for row in replay(days, max(days), True):
            day = date.fromisoformat(row["day"])
            if day < min(days) + 31 * DAY or "weight" not in days.get(day, {}):
                continue
            actual = days[day]["weight"]
            errors.append(abs(actual - row["predicted"]))
            naive.append(abs(actual - row["baseline"]))
            if row["band"] is not None:
                hits.append(errors[-1] <= row["band"] + 1e-10)
    return len(errors), mean(errors), mean(naive), mean(hits)


def main():
    print("Escenarios sintéticos · 16 series de 180 días · sin datos personales")
    print("Error medio absoluto en kg tras 30 días de inicio. Cobertura de la banda histórica P80.")
    print(f"{'Escenario':18} {'Pares':>7} {'Modelo':>9} {'Último':>9} {'Cobertura':>11}")
    for name in SCENARIOS:
        n, model, base, coverage = compare(forecast.replay, name, range(130, 146))
        print(f"{name:18} {n:7d} {model:9.4f} {base:9.4f} {coverage:10.1%}")


if __name__ == "__main__":
    main()
