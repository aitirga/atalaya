"""Judge the weight forecasts on real people, and the invented ones against them.

Invented people flatter a model that learned from people like them. In December 2026 they had twice
the noise of a real scale, and the network that won among them lost to repeating the last weight
among real people. So: never train or tune with these, only look.

PMData (Thambawita et al., MMSys 2020, CC BY 4.0) has 16 people for five months. Four wrote their
weight with decimals nearly every day; the rest rounded to the kilo and say nothing about a day.
The target for the noise is NoHoW's smart scales: a missing weigh-in is filled in with an error of
0.62-0.64 % of the weight (Turicchi et al., JMIR mHealth 2020;8:e17977).
"""

import csv
import io
import math
import os
import statistics
import urllib.request
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta

import people
from atalaya_server.nutrition import course, forecast
from tune import crps

DAY = timedelta(days=1)
SOURCE = "https://huggingface.co/datasets/aai530-group6/pmdata/resolve/main/{}/googledocs/reporting.csv"
PEOPLE = ("p06", "p09", "p12", "p13")
AHEAD = (7, 14, 30)


def diary(name):
    with urllib.request.urlopen(SOURCE.format(name), timeout=60) as answer:  # noqa: S310
        text = answer.read().decode()
    rows = {}
    for row in csv.DictReader(io.StringIO(text)):
        try:
            day = datetime.strptime(row["date"], "%d/%m/%Y").date()
            rows[day] = {"weight": float(row["weight"].replace(",", "."))}
        except ValueError:
            continue
        if row["alcohol_consumed"] == "Yes":
            rows[day]["events"] = ["drinks"]
    return rows


def noise(rows):
    """Error of guessing each weigh-in from the six days either side, in % of the weight, and the daily jump in kg."""
    kg = {d: r["weight"] for d, r in rows.items() if "weight" in r}
    misses = []
    for day, weight in kg.items():
        near = [(k, kg[day + DAY * k]) for k in range(-6, 7) if k and day + DAY * k in kg]
        if len(near) >= 4 and near[0][0] < 0 < near[-1][0]:
            shares = [0.7 ** abs(k) for k, _ in near]
            misses.append(sum(s * w for s, (_, w) in zip(shares, near, strict=True)) / sum(shares) - weight)
    jumps = [abs(kg[d + DAY] - w) for d, w in kg.items() if d + DAY in kg]
    if len(misses) < 15 or not jumps:
        return None
    share = 100 * math.sqrt(statistics.mean(m * m for m in misses)) / statistics.mean(kg.values())
    return share, statistics.mean(jumps)


def invented(seed):
    return noise(people.person(seed, 150)[1])


def judge(name):
    rows = diary(name)
    kg = lambda day: rows.get(day, {}).get("weight")  # noqa: E731
    who = lambda _: {}  # noqa: E731
    first, last = min(rows), max(rows)
    out = defaultdict(list)
    for given in forecast.replay(rows, last, who)[0]:
        day = datetime.strptime(given["day"], "%Y-%m-%d").date()
        if kg(day) is None or (day - first).days < 4:
            continue
        error = kg(day) - given["predicted"]
        out["next last"].append(abs(kg(day) - given["baseline"]))
        out["next v6"].append(abs(error))
        out["next v6 crps"].append(crps(error, given["band"] / 1.2816))
        out["next v6 in80"].append(abs(error) <= given["band"])
    for i in range(14, (last - first).days, 5):
        today = first + DAY * i
        week = [kg(today - DAY * k) for k in range(7) if kg(today - DAY * k) is not None]
        if not week:
            continue
        _, state, steps, answers = forecast.replay({d: r for d, r in rows.items() if d <= today}, today, who)
        record = course.Course(state, steps, answers)
        for h in AHEAD:
            near = [kg(today + DAY * (h + k)) for k in range(-3, 4) if kg(today + DAY * (h + k)) is not None]
            if len(near) < 3:
                continue
            fact = statistics.mean(near)
            mid, margin = record.at(h)
            out[f"+{h} last week"].append(abs(statistics.mean(week) - fact))
            out[f"+{h} v6"].append(abs(mid - fact))
            out[f"+{h} v6 in80"].append(abs(mid - fact) <= margin)
    return noise(rows), {k: statistics.mean(v) for k, v in out.items()}


def main():
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        real = list(pool.map(judge, PEOPLE))
        crowd = [n for n in pool.map(invented, range(50_000_000, 50_000_200), chunksize=10) if n]
    print("Noise of the scale: % of the weight, kg from one day to the next (medians; NoHoW 0.62-0.64 %)")
    for label, group in (("real", [n for n, _ in real]), ("invented", crowd)):
        print(f"  {label:10}" + "".join(f"{statistics.median(column):8.2f}" for column in zip(*group, strict=True)))
    print(f"\n{'Errors in kg':20}{'mean':>9}" + "".join(f"{p:>9}" for p in PEOPLE))
    for k in real[0][1]:
        cells = [scores[k] for _, scores in real]
        text = [f"{100 * c:.0f} %" if "in80" in k else f"{c:.3f}" for c in (statistics.mean(cells), *cells)]
        print(f"{k:20}" + "".join(f"{t:>9}" for t in text))


if __name__ == "__main__":
    main()
