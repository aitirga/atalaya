"""Judge the deduced meals on people whose food was really weighed: hide some days and guess them.

Two inpatient trials of the NIH where everything eaten was measured and everybody was weighed every
morning, 28 days each: Hall et al., Cell Metab 2019;30:67 (20 people, osf.io/rx6vm) and Hall et al.,
Nat Med 2021;27:344 (16 people, osf.io/fjykq). Only to look, never to train or tune.
"""

import io
import random
import statistics
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from atalaya_server.nutrition import body, evolution, forecast

DAY = timedelta(days=1)
START = date(2026, 1, 5)
FILES = "https://api.osf.io/v2/nodes/{}/files/osfstorage/"
INSIDE = 1.2816


def tables(node, name):
    """The tables of a trial's zip, kept in memory."""
    with urllib.request.urlopen(FILES.format(node), timeout=60) as answer:  # noqa: S310
        listed = pd.read_json(io.StringIO(answer.read().decode()), typ="series")["data"]
    link = next(f["links"]["download"] for f in listed if f["attributes"]["name"] == name)
    with urllib.request.urlopen(link, timeout=120) as answer:  # noqa: S310
        archive = zipfile.ZipFile(io.BytesIO(answer.read()))
    paths = {Path(p).name: p for p in archive.namelist()}

    def table(key):
        return pd.read_sas(io.BytesIO(archive.read(paths[key + ".sas7bdat"])), format="sas7bdat", encoding="latin1")

    return table


def ward():
    """{person: (profile, {day: row})}, everything written down."""
    people = {}
    first = tables("khqug", "ADLDataSAScode2.zip")
    weight = first("deltabw").set_index(["StudyID", "Day"])["BW"]
    supper = first("intakebymeal").query("Meal == 'Dinner'").set_index(["StudyID", "Day"])["EI"]
    who = first("baseline").set_index("subjectID")
    for (name, day), r in first("dailyintake").set_index(["StudyID", "Day"]).sort_index().iterrows():
        one = who.loc[name]
        profile = dict(height=100 * one["height"], age=one["Age"], male=one["Sex"] == "Male")
        _, rows = people.setdefault(name, (profile, {}))
        row = dict(intake=r["EI"], carbs=r["CHO_Kcal"] / 4, supper=supper.get((name, day), 0.0), closed=True)
        if pd.notna(weight.get((name, day))):
            row["weight"] = float(weight[name, day])
        rows[START + DAY * (int(day) - 1)] = row
    second = tables("zdwqb", "LCLF4SubjectsExcluded.zip")
    who = second("baseline").set_index("SubjectID")
    change = second("deltabw").dropna(subset=["DeltaBW"]).set_index(["SubjectID", "Day"])["DeltaBW"].sort_index()
    for (name, day), r in second("foodsnackday").set_index(["SubjectID", "Day"]).sort_index().iterrows():
        one = who.loc[name]
        profile = dict(height=100 * one["Height"], age=one["Age"], male=one["Sex"] == "Male")
        _, rows = people.setdefault(name, (profile, {}))
        row = dict(intake=r["EI"], carbs=r["CHOKcal"] / 4, closed=True)
        if (name, day) in change.index:
            # Each diet's change starts from its own first day, so the second goes on from the end of the first.
            base = float(one["Weight"]) + (0.0 if day < 15 else float(change[name].loc[:14].iloc[-1]))
            row["weight"] = base + float(change[name, day])
        rows[START + DAY * (int(day) - 1)] = row
    return people


def hide(rows, seed):
    """Three loose days and four in a row, after the first ten."""
    rng = random.Random(seed)
    days = sorted(rows)[10:-1]
    at = rng.randrange(len(days) - 4)
    gone = {*days[at : at + 4], *rng.sample(days, 3)}
    kept = ("weight",)
    return {d: {k: v for k, v in r.items() if d not in gone or k in kept} for d, r in rows.items()}, gone


def judge(people, noise, masks=6):
    miss = {"deduced": [], "filter alone": [], "maintenance": [], "usual day": []}
    inside, stretch = [], {k: [] for k in miss}
    for name, (profile, rows) in people.items():
        for n in range(masks):
            seen, gone = hide(rows, f"{name}-{n}")
            _, steps = body.run(seen, max(seen), lambda _, known=profile: known, noise=noise)
            past = body.smooth(steps)
            told = evolution.unwritten(seen, steps, past, forecast.LEARNED.get("fill"))
            plain = evolution.unwritten(seen, steps, past)
            usual = statistics.mean(r["intake"] for r in seen.values() if "intake" in r)
            upkeep = {s["day"]: 1000 * p["maintenance"][0] for s, p in zip(steps, past, strict=True)}
            off = {k: [] for k in miss}
            for day in gone:
                if day.isoformat() not in told:
                    continue
                kcal, margin = told[day.isoformat()]
                for k, v in (
                    ("deduced", kcal),
                    ("filter alone", plain[day.isoformat()][0]),
                    ("maintenance", upkeep[day]),
                    ("usual day", usual),
                ):
                    off[k].append(v - rows[day]["intake"])
                inside.append(abs(off["deduced"][-1]) <= margin)
            for k, v in off.items():
                miss[k] += map(abs, v)
                stretch[k].append(abs(statistics.mean(v)))
    return miss, stretch, inside


def main():
    people = ward()
    noise = forecast.FILTER
    miss, stretch, inside = judge(people, noise)
    print(f"{len(people)} people, {len(inside)} hidden days. Error in kcal: one day, and the mean of each person's")
    for k in miss:
        print(f"  {k:14}{statistics.mean(miss[k]):7.0f}{statistics.mean(stretch[k]):7.0f}")
    print(f"  the margin holds {100 * statistics.mean(inside):.0f} %")


if __name__ == "__main__":
    main()
