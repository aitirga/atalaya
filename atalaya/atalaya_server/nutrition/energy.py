"""Published equations for body composition and energy, each with its error, and how they combine.

Everything is in kcal, kg and days. Sources:

- Hall et al., Lancet 2011;378:826 (web appendix): energy per kg of fat and lean tissue, Forbes
  partition, initial fat from Jackson et al. 2002, thermic effect of food and adaptation.
- Mifflin et al. 1990; ten Haaf & Weijs, PLoS ONE 2014;9:e108460: resting expenditure, in the
  general population and in people who train.
- Bajunaid et al., Nature Food 2025;6:58: total expenditure from 6,497 doubly labelled water
  measurements (table 1, no ethnicity, 100 m of elevation as the paper does without the site's).
- Careau et al., Current Biology 2021;31:4659: about 28 % of activity is compensated.
- Woolcott & Bergman, Sci Rep 2018;8:10980: fat from height and waist (RFM).
"""

import math

KJ = 4.184
FAT, LEAN = 39500 / KJ, 7600 / KJ  # kcal per kg of tissue
MAKE_FAT, MAKE_LEAN = 750 / KJ, 960 / KJ  # kcal spent to lay down a kg
REST_FAT, REST_LEAN = 13 / KJ, 92 / KJ  # resting kcal a day per kg
FORBES = 10.4  # kg: d lean / d fat = FORBES / fat
DIGESTION = 0.1  # share of the food burnt to digest it
ADAPTATION, ADAPTATION_DAYS = 0.14, 14  # extra change in expenditure, and how long it takes
COMPENSATED = 0.28  # share of the activity made up for by resting less intensely
SHARED = 90  # kcal: what every resting equation misses alike in one person


def combine(sources):
    """Precision-weighted mean of (name, value, sd): value, sd and each one's share."""
    weights = [1 / sd**2 for _, _, sd in sources]
    total = sum(weights)
    value = sum(w * v for w, (_, v, _) in zip(weights, sources, strict=True)) / total
    shares = [
        dict(name=n, value=round(v), share=round(w / total, 3)) for w, (n, v, _) in zip(weights, sources, strict=True)
    ]
    return value, math.sqrt(1 / total), shares


def fat_share(profile, weight, readings):
    """Body fat as a fraction of the weight, with its error. `readings`: fat %, lean kg, waist cm."""
    height, age, male = profile.get("height"), profile.get("age"), profile.get("male")
    sources = []
    if height:
        # Without sex or age, the mean of both equations at 40 and a wider error.
        bmi = weight / (height / 100) ** 2
        men, women = (0.14 * (age or 40) + a * math.log(bmi) - b for a, b in ((37.31, 103.94), (39.96, 102.01)))
        guess = (men + women) / 2 if male is None else men if male else women
        sources.append(("altura y peso", guess, 7.5 if male is None else 4.5))
        if readings.get("waist"):
            guess = 64 - 20 * height / readings["waist"] + (6 if male is None else 0 if male else 12)
            sources.append(("cintura", guess, 8 if male is None else 5))
    if readings.get("fat"):
        sources.append(("grasa medida", readings["fat"], 3.5))
    elif readings.get("lean"):
        sources.append(("masa magra medida", 100 * (1 - readings["lean"] / weight), 3.5))
    value, sd, _ = combine([s for s in sources if 3 < s[1] < 65] or [("sin datos", 25, 8)])
    return min(0.6, max(0.05, value / 100)), sd / 100


def resting(profile, weight, fat, readings):
    """Resting expenditure: every equation the data allows, the watch and the person's own figure."""
    height, age, male = profile.get("height"), profile.get("age"), profile.get("male")
    share, error = fat
    lean = weight * (1 - share)
    # From one population to the other between 60 and 240 minutes of training a week.
    trained = min(1.0, max(0.0, (readings.get("minutes", 0) - 60) / 180))
    sources = []
    if height and age and male is not None:
        everyone = 9.99 * weight + 6.25 * height - 4.92 * age + (5 if male else -161)
        athlete = 11.936 * weight + 587.728 * height / 100 - 8.129 * age + 191.027 * male + 29.279
        sources.append(("edad, altura y peso", everyone + trained * (athlete - everyone), 165))
    # The lean mass carries its own error into the equation.
    slope, rest = 19.7 + trained * 3.071, 413 + trained * 71.264
    sources.append(("masa magra", slope * lean + rest, math.hypot(150, slope * weight * error)))
    if readings.get("resting"):
        sources.append(("Apple Salud", readings["resting"], 190))
    if profile.get("basal"):
        sources.append(("tu cifra", profile["basal"], 150))
    value, sd, shares = combine(sources)
    return value, math.hypot(sd, SHARED), shares


def labelled_water(profile, weight, elevation=100):
    """Total expenditure of people of this size, sex and age (kcal/day). None without them."""
    height, age, male = profile.get("height"), profile.get("age"), profile.get("male")
    if not height or not age or male is None:
        return None
    sex, high = -1 if male else 1, math.log(elevation)
    log = (
        -0.21723930921
        + 0.41666419569 * math.log(weight)
        + 0.00656496388 * height
        - 0.02054339322 * age
        + 0.00033079019 * age**2
        - 0.00000185178 * age**3
        + 0.09126350903 * high
        - 0.04091711710 * sex
        - 0.00067594646 * height * high
        + 0.00201815477 * age * high
        - 0.00002262281 * age**2 * high
        - 0.00694699228 * sex * high
    )
    return math.exp(log) * 1000 / KJ


def tissue(fat_kg):
    """Forbes: kcal per kg of weight change, the part that is fat, and the resting kcal/day of that kg."""
    ratio = FORBES / max(3.0, fat_kg)
    density = (FAT + MAKE_FAT + ratio * (LEAN + MAKE_LEAN)) / (1 + ratio)
    return density, 1 / (1 + ratio), (REST_FAT + ratio * REST_LEAN) / (1 + ratio)
