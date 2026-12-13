"""Read-only estimates using exactly the meal writer's validated food IDs and grams."""
from .formulas import ingredient_ratio_total, ingredient_weights, meal_totals, number, portion_nutrients
from .store import FOOD_MAP, clean_meal


def _photo_energy_range(raw, portion, ingredients, items):
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {"minGrams", "maxGrams"}:
        raise ValueError("请核对照片估计的分量范围。")
    low, high = [number(raw[k], "照片分量", .1, 10000) for k in ("minGrams", "maxGrams")]
    if not low <= portion <= high:
        raise ValueError("照片分量应在估计范围内。")
    if ingredients is None:
        if len(items) != 1 or items[0]["grams"] != portion:
            return None
        return [portion_nutrients(FOOD_MAP[items[0]["foodId"]], g, ("kcal",))["kcal"] for g in (low, high)]
    return [meal_totals(ingredient_weights(ingredients, g), FOOD_MAP)["kcal"] for g in (low, high)]


def estimate(data):
    if "dishes" not in data:
        raise ValueError("请先添加菜品。")
    _, _, prepared = clean_meal(data)
    dishes, all_items = [], []
    for raw, (_, weights, portion, ingredients, source, batch) in zip(data["dishes"], prepared):
        items = [{"foodId": fid, "grams": g} for fid, g in weights]
        all_items.extend(items)
        parts = ingredient_weights(ingredients, portion) if ingredients is not None else items
        complete = bool(items)
        coverage = None
        if ingredients is not None:
            coverage = ingredient_ratio_total([i for i in ingredients if i["foodId"] is not None]) / 100
            complete = complete and coverage == 100 and all(i["ratio"] is not None and i["foodId"] for i in ingredients)
        result = {
            "complete": complete, "matchedPercent": coverage,
            "totals": meal_totals(items, FOOD_MAP) if items else None,
            "parts": [{"grams": p["grams"], "kcal": (
                portion_nutrients(FOOD_MAP[p["foodId"]], p["grams"], ("kcal",))["kcal"]
                if p["foodId"] and p["grams"] is not None else None
            )} for p in parts],
        }
        if batch:
            result["potKcal"] = meal_totals(batch["items"], FOOD_MAP)["kcal"]
            result["sharePercent"] = round(100 * portion / batch["yieldGrams"], 2)
        if source == "photo" and complete and portion and not batch and raw.get("photoRange") is not None:
            result["kcalRange"] = _photo_energy_range(raw["photoRange"], portion, ingredients, items)
        dishes.append(result)
    return {"dishes": dishes, "complete": all(d["complete"] for d in dishes),
            "totals": meal_totals(all_items, FOOD_MAP) if all_items else None}
