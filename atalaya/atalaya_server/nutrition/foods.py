"""FoodData Central SR Legacy. NDB numbers identify the Spanish shortcuts, FDC IDs the source."""

import gzip
import json
import re
import unicodedata
from functools import cache
from pathlib import Path

import aiohttp

# The default serving is an editable convenience, not part of the USDA analysis.
COMMON = {
    5064: ("Pechuga de pollo asada", 150),
    20045: ("Arroz blanco cocido", 150),
    1129: ("Huevo cocido", 50),
    4053: ("Aceite de oliva", 10),
    11529: ("Tomate", 120),
    18075: ("Pan integral", 40),
    9037: ("Aguacate", 70),
    9040: ("Plátano", 120),
    1256: ("Yogur griego desnatado", 125),
    8120: ("Copos de avena", 40),
    9003: ("Manzana", 150),
    9316: ("Fresas", 100),
    1116: ("Yogur natural", 125),
    1077: ("Leche entera", 200),
    1082: ("Leche baja en grasa", 200),
    1085: ("Leche desnatada", 200),
    14209: ("Café", 90),
    20037: ("Arroz integral cocido", 150),
    20044: ("Arroz blanco crudo", 70),
    20121: ("Pasta cocida", 180),
    20124: ("Pasta integral seca", 80),
    20137: ("Quinoa cocida", 120),
    5062: ("Pechuga de pollo cruda", 150),
    15076: ("Salmón salvaje crudo", 150),
    15015: ("Bacalao crudo", 150),
    15121: ("Atún al natural escurrido", 80),
    15151: ("Gambas cocidas", 120),
    10061: ("Solomillo de cerdo cocinado", 140),
    1123: ("Huevo crudo", 50),
    1124: ("Clara de huevo", 33),
    1130: ("Tortilla francesa", 100),
    16057: ("Garbanzos cocidos", 160),
    16070: ("Lentejas cocidas", 160),
    16015: ("Alubias negras cocidas", 160),
    16127: ("Tofu blando", 120),
    16157: ("Harina de garbanzo", 40),
    11011: ("Espárragos", 100),
    11080: ("Remolacha", 90),
    11090: ("Brócoli crudo", 100),
    11091: ("Brócoli cocido", 100),
    11124: ("Zanahoria", 80),
    11135: ("Coliflor", 100),
    11168: ("Maíz cocido", 60),
    11205: ("Pepino", 100),
    11215: ("Ajo", 5),
    11260: ("Champiñones", 80),
    11282: ("Cebolla", 60),
    11352: ("Patata cruda", 150),
    11367: ("Patata cocida", 150),
    11457: ("Espinacas", 80),
    11477: ("Calabacín", 150),
    11507: ("Boniato crudo", 150),
    11549: ("Salsa de tomate", 60),
    11821: ("Pimiento rojo", 80),
    11959: ("Rúcula", 40),
    9050: ("Arándanos", 80),
    9132: ("Uvas", 100),
    9148: ("Kiwi", 80),
    9152: ("Zumo de limón", 15),
    9200: ("Naranja", 140),
    9206: ("Zumo de naranja", 200),
    9236: ("Melocotón", 140),
    9252: ("Pera", 140),
    9266: ("Piña", 100),
    9302: ("Frambuesas", 80),
    9326: ("Sandía", 200),
    1001: ("Mantequilla", 10),
    1009: ("Queso cheddar", 30),
    1012: ("Queso cottage", 80),
    1019: ("Queso feta", 40),
    1026: ("Queso mozzarella", 60),
    1033: ("Queso parmesano", 15),
    18069: ("Pan blanco", 40),
    12006: ("Semillas de chía", 12),
    12023: ("Sésamo", 10),
    12061: ("Almendras", 25),
    12087: ("Anacardos", 25),
    12155: ("Nueces", 25),
    16098: ("Crema de cacahuete", 15),
    19296: ("Miel", 10),
    19335: ("Azúcar", 5),
    20081: ("Harina de trigo", 50),
    2047: ("Sal", 1),
    2048: ("Vinagre de manzana", 10),
    2030: ("Pimienta negra", 1),
    14003: ("Cerveza", 330),
    14096: ("Vino tinto", 125),
    14106: ("Vino blanco", 125),
}


def normalized(text):
    return " ".join(
        re.findall("[a-z0-9]+", unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode())
    )


def food(name, grams, source, values):
    return dict(
        name=name, grams=grams, source=source, **dict(zip(("kcal", "protein", "carbs", "fat"), values, strict=True))
    )


@cache
def catalog():
    with gzip.open(Path(__file__).with_name("usda.json.gz")) as f:
        rows = json.load(f)
    names = {}
    index = []
    for fdc, ndb, en, *values in rows:
        title, grams = COMMON.get(ndb, (en[:145], 100))
        item = food(title, grams, f"USDA {fdc}", values)
        names[ndb] = item
        index.append((normalized(title + " " + en), item))
    return {i: names[i] for i in COMMON}, index


def search(query):
    common, index = catalog()
    text = normalized(query)
    matches = [f for f in common.values() if all(part in normalized(f["name"]) for part in text.split())]
    if text and len(matches) < 20:
        seen = {x["source"] for x in matches}
        for words, item in index:
            if item["source"] not in seen and all(part in words for part in text.split()):
                matches.append(item)
                if len(matches) == 20:
                    break
    return matches[:20]


def serving_grams(value):
    try:
        grams = round(float(value), 1)
    except (TypeError, ValueError):
        return None
    return grams if 1 <= grams <= 2000 else None


async def barcode(code):
    if not re.fullmatch(r"[0-9]{8,14}", code):
        raise ValueError("Revisa el código de barras")
    url = f"https://world.openfoodfacts.org/api/v2/product/{code}.json"
    try:
        async with (
            aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=7), headers={"User-Agent": "Atalaya-Nutrition/1.0 (Home Assistant)"}
            ) as session,
            session.get(
                url,
                params={"fields": "product_name_es,product_name,nutriments,serving_quantity"},
                allow_redirects=False,
            ) as response,
        ):
            if response.status == 404:
                return []
            response.raise_for_status()
            product = (await response.json()).get("product", {})
            values = product.get("nutriments", {})
            if "energy-kcal_100g" not in values:
                return []
            item = food(
                str(product.get("product_name_es") or product.get("product_name") or code)[:145],
                100,
                "Open Food Facts " + code,
                [
                    float(values[k + "_100g"]) if k + "_100g" in values else None
                    for k in ("energy-kcal", "proteins", "carbohydrates", "fat")
                ],
            )
            # The label's serving, when it has one, is the amount people eat: a bar, a can, a yogurt.
            serving = serving_grams(product.get("serving_quantity"))
            if serving:
                item.update(grams=serving, serving=serving)
            return [item]
    except (TimeoutError, aiohttp.ClientError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Open Food Facts no responde. Prueba la etiqueta manual.") from exc


def template(name, steps, *ingredients):
    return dict(name=name, steps=steps, parts=[{**catalog()[0][i], "grams": g} for i, g in ingredients])


def recipes():
    return [
        template(
            "Bol de frutos rojos",
            "Mezcla el yogur con los copos. Añade fruta lavada, nueces y un hilo de miel.",
            (1256, 200),
            (8120, 45),
            (9050, 60),
            (9316, 90),
            (12155, 15),
            (19296, 8),
        ),
        template(
            "Arroz con pollo y aguacate",
            "Sirve el arroz y la pechuga ya cocinados. Corta el tomate y el aguacate. Aliña con limón y aceite.",
            (20045, 180),
            (5064, 150),
            (9037, 70),
            (11529, 110),
            (4053, 8),
            (9152, 15),
        ),
        template(
            "Hummus de limón",
            "Tritura el garbanzo cocido con el ajo, el limón, el aceite y un poquito de agua. "
            "Ajusta la textura y sirve con bastones de zanahoria.",
            (16057, 125),
            (11215, 3),
            (9152, 15),
            (4053, 10),
            (11124, 100),
        ),
        template(
            "Ensalada de quinoa",
            "Mezcla la quinoa ya cocida con pepino en dados y rúcula. Desmenuza el queso por encima y aliña.",
            (20137, 170),
            (11205, 120),
            (11959, 40),
            (1019, 50),
            (4053, 8),
            (9152, 15),
        ),
    ]


def ideas():
    """Everyday dishes the page proposes for the rest of the day, with the moments each one suits."""

    def idea(slots, name, steps, *ingredients):
        return {**template(name, steps, *ingredients), "slots": slots}

    moments = (["Desayuno", "Merienda"], ["Comida"], ["Merienda"], ["Comida", "Cena"])
    return [
        *({**dish, "slots": slots} for dish, slots in zip(recipes(), moments, strict=True)),
        idea(
            ["Desayuno"],
            "Tostadas con huevo y tomate",
            "Tuesta el pan. Reparte el tomate en rodajas y el huevo cocido, y termina con el aceite.",
            (18075, 80),
            (1129, 100),
            (11529, 120),
            (4053, 5),
        ),
        idea(
            ["Desayuno", "Merienda"],
            "Yogur con avena y plátano",
            "Mezcla el yogur con la avena y añade el plátano en rodajas y las nueces.",
            (1256, 250),
            (8120, 40),
            (9040, 120),
            (12155, 10),
        ),
        idea(
            ["Merienda"],
            "Queso cottage con fresas",
            "Lava y corta las fresas. Sirve con el queso y las almendras.",
            (1012, 160),
            (9316, 150),
            (12061, 10),
        ),
        idea(
            ["Merienda"], "Manzana con nueces", "Lava la manzana y acompáñala con las nueces.", (9003, 150), (12155, 20)
        ),
        idea(
            ["Comida"],
            "Lentejas con verduras",
            "Sofríe la cebolla, la zanahoria y el pimiento en el aceite. Añade las lentejas y calienta 10 minutos.",
            (16070, 300),
            (11124, 80),
            (11282, 60),
            (11821, 80),
            (4053, 10),
        ),
        idea(
            ["Comida"],
            "Pasta con atún y tomate",
            "Mezcla la pasta cocida con la salsa caliente y el atún escurrido. Sirve con la rúcula y el aceite.",
            (20121, 230),
            (15121, 112),
            (11549, 120),
            (11959, 40),
            (4053, 7),
        ),
        idea(
            ["Comida", "Cena"],
            "Salmón con patata y brócoli",
            "Haz el salmón a la plancha hasta que se separe en lascas. Sirve con la patata, el brócoli y el aceite.",
            (15076, 180),
            (11367, 200),
            (11091, 180),
            (4053, 10),
        ),
        idea(
            ["Comida", "Cena"],
            "Solomillo con champiñones y arroz",
            "Saltea los champiñones en el aceite. Sirve con el solomillo cocinado en filetes y el arroz.",
            (10061, 150),
            (11260, 150),
            (20045, 150),
            (4053, 10),
        ),
        idea(
            ["Cena"],
            "Tortilla francesa con ensalada",
            "Prepara la tortilla. Aliña el tomate y el pepino con el aceite y acompaña con el pan.",
            (1130, 150),
            (11529, 120),
            (11205, 120),
            (18075, 40),
            (4053, 7),
        ),
        idea(
            ["Cena"],
            "Bacalao con calabacín y patata",
            "Asa el calabacín y el bacalao con el aceite, hasta que se separe en lascas. Sirve con la patata cocida.",
            (15015, 220),
            (11477, 200),
            (11367, 180),
            (4053, 12),
        ),
    ]
