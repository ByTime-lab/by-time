"""Read-only estimates using exactly the meal writer's validated food IDs and grams."""
from .formulas import ingredient_ratio_total, ingredient_weights, meal_totals, number, portion_nutrients
from .store import FOOD_MAP, clean_meal, day
from . import meal_changes, next_meal, nutrition_totals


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


def for_day(store, db, uid, data):
    """Preview a replacement using the same read snapshot as the target and day totals."""
    return with_balance(store, db, uid, data, estimate(data))


def with_balance(store, db, uid, data, result):
    """The caller supplies a *server-calculated* estimate, never client totals."""
    if "date" not in data:
        return result
    selected = day(data["date"])
    rec = data.get("editId")
    if "editId" in data:
        if type(rec) is not int or not 0 < rec <= 2**63 - 1:
            raise ValueError("请核对要修改的餐食。")
        current = db.execute("SELECT revision FROM meals JOIN meal_revisions ON meal_id=id "
                             "WHERE user_id=? AND id=?", (uid, rec)).fetchone()
        if not current or data.get("revision") != current[0]:
            raise meal_changes.StaleMeal(meal_changes.STALE)
    before = store.records(db, uid, "meals", selected, selected)
    after = [m for m in before if m["id"] != rec]
    after.append(dict(totals=result["totals"], totalsKnown=result["complete"], items=bool(result["totals"]),
                      dishes=data["dishes"]))
    targets, mode, _ = next_meal.planning_targets(db, uid, selected)

    def view(meals):
        values = nutrition_totals.summarize(meals)
        return {**values, "remaining": nutrition_totals.balance(targets, values["known"])}

    result["dayPreview"] = dict(date=selected, revision=meal_changes.day_revision(db, uid, selected),
                                before=view(before), after=view(after), targets=targets, targetMode=mode)
    return result


def photo_draft(data):
    """Convert a locally chosen label into an editable recipe. No bytes or ledger writes."""
    from .catalog_reference import REFERENCE_ID_BASE
    from .dish_reference import dish_name_key
    from .next_meal import _recipes
    from .store import INGREDIENT_MAP, DISH_REFERENCES, label
    from math import ceil

    if not isinstance(data, dict) or set(data) - {"name", "grams", "basis", "referenceId"}:
        raise ValueError("请只填写菜名和分量依据。")
    name = label(data.get("name", ""), 60)
    if not name:
        raise ValueError("请填写菜名。")
    key = dish_name_key(name)
    matches = [v for v in FOOD_MAP.values() if any(dish_name_key(s) == key for s in (v["name"], *v.get("aliases", [])))]
    reference = data.get("referenceId")
    if reference is not None:
        matches = [v for v in matches if type(reference) is int and v["id"] == reference]
    elif len(matches) > 1:
        exact = [v for v in matches if dish_name_key(v["name"]) == key]
        if len(exact) == 1:
            matches = exact
    if len(matches) != 1:
        return {"matches": [{"id": v["id"], "name": v["name"], "category": v.get("category", "食材"),
                              "kcal": v["kcal"], "recipe":v.get("source",{}).get("kind")=="dish-recipe"} for v in matches]}
    found, = matches
    recipe = next((r for r in _recipes() if r["id"] == found["id"]), None)
    basis = data.get("basis", "estimate")
    grams = data.get("grams")
    response = {"name": found["name"], "id": found["id"], "kcal": found["kcal"],
                "yieldGrams": recipe["yieldGrams"] if recipe else None, "allergen_info": found["allergen_info"]}
    if grams is None:
        return response
    grams = number(grams, "实际分量", .1, 10000)
    if basis in ("portion", "recipe") and not recipe:
        raise ValueError("本菜没有标准份量，请按实际情况填写。")
    draft = dict(name=found["name"], portionGrams=grams, amountSource="photo", weightBasis=basis, items=[])
    if recipe:
        # Input weights and cooked weight differ. Scale the batch, not the
        # percentages; the usual meal writer apportions the selected serving.
        multiple = max(1, ceil(grams/recipe["yieldGrams"]))
        draft["yieldGrams"] = round(recipe["yieldGrams"]*multiple, 2)
        for part in recipe["ingredients"]:
            food = INGREDIENT_MAP[REFERENCE_ID_BASE + part["fdcId"]]
            draft["items"].append({"foodId": food["id"], "grams": round(part["grams"]*multiple, 2)})
    elif found["id"] in DISH_REFERENCES:
        draft["referenceDishId"] = found["id"]
    else:
        draft["items"].append({"foodId": found["id"], "grams": grams})
    calc = estimate({"name": "餐食", "dishes": [draft]})["dishes"][0]
    parts = [{"name": FOOD_MAP[raw["foodId"]]["name"], "grams": p["grams"], "kcal": p["kcal"]}
             for raw, p in zip(draft["items"], calc["parts"])]
    return {**response, "draft": draft, "parts": parts, "totals": calc["totals"]}
