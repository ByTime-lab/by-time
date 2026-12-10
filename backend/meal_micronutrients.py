"""FoodData Central matches for the ingredients in a proposed portion."""

import csv
from functools import lru_cache
from pathlib import Path


# FoodData Central nutrient ID, CSV field, display name and unit, and a general
# label reference for ordering the values. The last column is not a personal target.
NUTRIENTS = (
    (1087, "calcium_mg", "钙", "毫克", 1300),
    (1089, "iron_mg", "铁", "毫克", 18),
    (1090, "magnesium_mg", "镁", "毫克", 420),
    (1092, "potassium_mg", "钾", "毫克", 4700),
    (1095, "zinc_mg", "锌", "毫克", 11),
    (1098, "copper_mg", "铜", "毫克", .9),
    (1101, "manganese_mg", "锰", "毫克", 2.3),
    (1103, "selenium_ug", "硒", "微克", 55),
    (1106, "vitamin_a_ug", "维生素A", "微克视黄醇当量", 900),
    (1114, "vitamin_d_ug", "维生素D", "微克", 20),
    (1162, "vitamin_c_mg", "维生素C", "毫克", 90),
    (1178, "vitamin_b12_ug", "维生素B12", "微克", 2.4),
    (1185, "vitamin_k_ug", "维生素K", "微克", 120),
    (1190, "folate_dfe_ug", "叶酸当量", "微克", 400),
)
REFERENCE = Path(__file__).resolve().parent.parent / "data" / "micronutrient_reference.csv"


@lru_cache(maxsize=1)
def _reference():
    with REFERENCE.open(encoding="utf-8", newline="") as source:
        return {
            int(row["fdc_id"]): {field: float(row[field]) for _, field, _, _, _ in NUTRIENTS if row[field]}
            for row in csv.DictReader(source)
        }


def _contributions(ingredient_portions):
    reference = _reference()
    combined = {}
    for ingredient in ingredient_portions:
        fdc_id = ingredient["fdcId"]
        if fdc_id not in reference:
            continue
        if fdc_id not in combined:
            combined[fdc_id] = {"name": ingredient["name"], "grams": 0}
        combined[fdc_id]["grams"] += ingredient["grams"]
    for fdc_id, ingredient in combined.items():
        amounts = {field: per_100g * ingredient["grams"] / 100 for field, per_100g in reference[fdc_id].items()}
        yield fdc_id, ingredient["name"], amounts


def variety_score(ingredient_portions):
    """Bounded secondary signal from matched foods, with no personal target or coverage claim."""
    totals = dict.fromkeys((field for _, field, _, _, _ in NUTRIENTS), 0.0)
    for _, _, amounts in _contributions(ingredient_portions):
        for field, amount in amounts.items():
            totals[field] += amount
    return sum(min(1, totals[field] / (reference * .2))
               for _, field, _, _, reference in NUTRIENTS) / len(NUTRIENTS)


def options(ingredient_portions):
    sources = []
    for fdc_id, name, amounts in _contributions(ingredient_portions):
        url = f"https://fdc.nal.usda.gov/food-details/{fdc_id}/nutrients"
        highlights = []
        for _, field, label, unit, reference in NUTRIENTS:
            amount = amounts.get(field)
            if amount is not None and amount / reference >= .05:
                highlights.append((amount / reference, {
                    "label": label, "amount": round(amount, 2), "unit": unit, "sourceUrl": url,
                }))
        highlights.sort(key=lambda item: -item[0])
        if highlights:
            sources.append((highlights[0][0], {"name": name, "nutrients": [row for _, row in highlights[:3]]}))
    sources.sort(key=lambda item: -item[0])
    return {"sources": [row for _, row in sources[:3]]}
