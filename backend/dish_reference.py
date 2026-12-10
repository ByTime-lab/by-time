"""Load the reviewed whole-dish estimates used by manual meal entry."""

import json
import math
from unicodedata import normalize

from .allergens import classify_allergens
from .catalog_reference import MAX_FOOD_ID
from .formulas import NUTRIENTS


DISH_REFERENCE_ID_BASE = 2_000_000_000
SOURCE_URL = "https://github.com/ByTime-lab/nutrition-data/blob/main/docs/chinese-dishes.md"
RESEARCH_URL = "https://doi.org/10.6084/m9.figshare.32721765.v2"
RESEARCH_ID_BASE = 2_050_000_000


def dish_name_key(name):
    return "".join(normalize("NFKC", name).split()).lower()


def _recipe_details(row):
    yld = row["yieldGrams"]
    raw = row["ingredients"]
    if (type(yld) not in (int, float) or not math.isfinite(yld) or yld <= 0
            or not isinstance(raw, list) or not raw):
        raise ValueError("菜品参考配方缺少分量或食材。")
    for ingredient in raw:
        fid, grams = ingredient["fdcId"], ingredient["grams"]
        if (type(fid) is not int or not 0 < fid < MAX_FOOD_ID
                or type(grams) not in (int, float) or not math.isfinite(grams) or grams <= 0
                or not isinstance(ingredient["name"], str) or not ingredient["name"].strip()
                or ingredient["sourceUrl"] != f"https://fdc.nal.usda.gov/food-details/{fid}/nutrients"):
            raise ValueError("菜品参考配方的食材无效。")
    return {"yieldGrams": yld, "ingredients": raw}


def load_dish_references(path, *, research=False, with_ingredients=False):
    document = json.loads(path.read_text(encoding="utf-8"))
    source = document["source"]
    expected_url = RESEARCH_URL if research else SOURCE_URL
    if source.get("url") != expected_url or not source.get("name") or not source.get("method"):
        raise ValueError("菜品快照来源无效。")

    foods, names = {}, set()
    first_id = RESEARCH_ID_BASE if research else DISH_REFERENCE_ID_BASE
    last_id = MAX_FOOD_ID if research else RESEARCH_ID_BASE - 1
    for row in document["dishes"]:
        raw_id = row["id"]
        if type(raw_id) is not int or not 0 < raw_id <= last_id - first_id:
            raise ValueError("菜品编号无效。")
        identifier = first_id + raw_id
        name = row["name"]
        aliases = row["aliases"]
        if identifier in foods or not isinstance(aliases, list):
            raise ValueError("菜品编号重复或别名无效。")
        for label in [name, *aliases]:
            if not isinstance(label, str) or not dish_name_key(label) or len(label) > 60:
                raise ValueError("菜品名称无效。")
            key = dish_name_key(label)
            if not research and key in names:
                raise ValueError("菜品名称或别名重复。")
            names.add(key)

        values = {nutrient: row[nutrient] for nutrient in NUTRIENTS}
        for nutrient, value in values.items():
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= (1000 if nutrient == "kcal" else 100):
                raise ValueError("菜品参考数值无效。")
        context = {field: row[field] for field in ("preparation", "note") if row.get(field)}
        recipe = _recipe_details(row) if not research else {}
        if with_ingredients:
            context.update(recipe)
        context["allergen_info"] = classify_allergens(name, recipe.get("ingredients"), recipe_reference=True)
        foods[identifier] = dict(id=identifier, name=name, aliases=aliases, category=row["category"],
                                 source=dict(source, kind="research-recipe" if research else "dish-recipe"),
                                 **context, **values)
    if not foods:
        raise ValueError("菜品参考快照为空。")
    return foods
