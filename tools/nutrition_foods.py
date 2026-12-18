"""Rebuild the local per-100 g index from USDA FoodData Central SR Legacy (April 2018)."""

import csv
import gzip
import io
import json
import sys
import zipfile
from pathlib import Path


def build(path):
    with zipfile.ZipFile(path) as archive:

        def rows(table):
            with archive.open(f"FoodData_Central_sr_legacy_food_csv_2018-04/{table}.csv") as stream:
                yield from csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"))

        names = {r["fdc_id"]: r["description"] for r in rows("food")}
        ndb = {r["fdc_id"]: int(r["NDB_number"]) for r in rows("sr_legacy_food")}
        nutrients = ["1008", "1003", "1005", "1004"]
        amounts = {}
        for r in rows("food_nutrient"):
            if r["nutrient_id"] in nutrients and r["amount"]:
                amounts.setdefault(r["fdc_id"], {})[r["nutrient_id"]] = float(r["amount"])
        return [
            [int(key), ndb[key], name, *(amounts[key][n] for n in nutrients)]
            for key, name in names.items()
            if all(n in amounts.get(key, {}) for n in nutrients)
        ]


if __name__ == "__main__":
    index = build(sys.argv[1])
    target = Path(__file__).resolve().parents[1] / "atalaya/atalaya_server/nutrition/usda.json.gz"
    target.write_bytes(gzip.compress(json.dumps(index, separators=(",", ":")).encode(), mtime=0))
    print(len(index), "foods")
