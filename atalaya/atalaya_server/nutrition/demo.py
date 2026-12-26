"""An ephemeral example for the local demo. Never seed the household journal."""

import math
from datetime import timedelta

from .foods import recipes
from .records import AITOR, GERARD


def sample(journal, now):
    dishes = recipes()
    with journal.db:
        for i in range(186, -1, -1):
            day = (now.date() - timedelta(days=i)).isoformat()
            activity = 290 + round(90 * math.sin(i)) + (310 if i % 2 == 0 else 0)
            if i % 2 == 0:
                journal.put(
                    AITOR,
                    f"run-{i}",
                    "workout",
                    dict(
                        day=day,
                        name="Carrera" if i % 4 == 0 else "Fuerza",
                        minutes=32 + i % 15,
                        kcal=310 + i,
                        source="Demo",
                    ),
                )
            journal.put(AITOR, f"active-{i}", "energy", dict(day=day, active=activity, resting=1710, source="Demo"))
            if i % 5 != 1 or i == 1:
                measures = dict(weight=76.3 + 0.035 * i + 0.26 * math.sin(i * 1.7), day=day)
                if i % 7 == 0:
                    measures.update(
                        chest=99 + i * 0.025,
                        waist=82 + i * 0.056,
                        arm=32 - i * 0.01,
                        hip=96,
                        belly=87 + i * 0.04,
                        thigh=54,
                    )
                if i in (0, 14):
                    # Two mirror sessions a fortnight apart, as the camera leaves them (front widths).
                    k = 1 if i == 0 else 0
                    measures.update(
                        scene=1,
                        paired=False,
                        torsoCm=52,
                        manualScale=False,
                        rectified=False,
                        shoulderSpan=39.2 + 0.1 * k,
                        definition=4.2 + 0.6 * k,
                        chestWidth=33.1 + 0.15 * k,
                        armWidth=10.3 + 0.6 * k,
                        waistWidth=29.2 - 0.3 * k,
                        bellyWidth=30.6 - 1.1 * k,
                        hipWidth=33.4,
                        sections=[round(33.1 - 4 * math.sin(j / 24 * math.pi) + 0.3 * j / 24, 1) for j in range(25)],
                    )
                journal.put(AITOR, f"measure-{i}", "measure", measures)
            if i in (9, 10):
                continue  # a weekend away that nobody wrote down
            if i and i != 4:
                journal.put(AITOR, f"closed-{day}", "closed", dict(day=day))
            for j, dish in enumerate(dishes if i else dishes[:2]):
                parts = [
                    {**p, "grams": round(p["grams"] * (1 + 0.11 * math.cos(i)) if i else p["grams"])}
                    for p in dish["parts"]
                ]
                journal.put(
                    AITOR,
                    f"meal-{i}-{j}",
                    "meal",
                    dict(name=dish["name"], parts=parts, day=day, slot=["Desayuno", "Comida", "Merienda", "Cena"][j]),
                )
        journal.put(
            AITOR,
            "config",
            "config",
            dict(
                height=178,
                born=1988,
                sex="male",
                target=73,
                pace=0.25,
                adaptive=True,
                autoBase=True,
                adult=True,
                minutes=140,
                fastHours=14,
            ),
        )
        end = (now - timedelta(days=1)).replace(hour=10, minute=30, second=0, microsecond=0)
        journal.change(
            AITOR,
            dict(
                kind="fast",
                start=(end - timedelta(hours=14, minutes=15)).timestamp() * 1000,
                end=end.timestamp() * 1000,
            ),
            now,
        )
        journal.put(GERARD, "config", "config", dict(fastHours=12))
