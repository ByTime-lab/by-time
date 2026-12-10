"""Read-only meal suggestions from dated targets and pinned recipe estimates."""

from functools import lru_cache
import json
import math
from pathlib import Path
from unicodedata import category, normalize

from . import diet_patterns
from .catalog_reference import REFERENCE_ID_BASE
from .dish_reference import DISH_REFERENCE_ID_BASE, load_dish_references

MACROS = ("protein", "carbs", "fat")
NUTRIENTS = ("kcal", *MACROS)
TARGET_FIELDS = ("proteinTarget", "carbsTarget", "fatTarget")
SCHEMA = """
CREATE TABLE IF NOT EXISTS meal_macro_targets(
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    protein REAL NOT NULL,
    carbs REAL NOT NULL,
    fat REAL NOT NULL,
    PRIMARY KEY(user_id,date)
);
CREATE TABLE IF NOT EXISTS meal_suggestion_preferences(
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    data TEXT NOT NULL
);
"""

EQUIPMENT = {
    "stove": "炒锅或平底锅",
    "steamer": "蒸锅",
    "rice-cooker": "电饭煲",
}
# Approximate kitchen planning ranges for the recipes we have reviewed manually.
# Recipes without an entry remain usable unless the user sets a time/equipment limit.
COOKING = {
    5: (20, 30, "stove"), 7: (20, 30, "stove"), 20: (15, 25, "stove"),
    26: (15, 25, "stove"), 27: (20, 35, "stove"), 34: (15, 25, "stove"),
    37: (10, 20, "stove"), 38: (10, 15, "stove"), 39: (10, 15, "stove"),
    40: (15, 25, "steamer"), 41: (20, 30, "steamer"), 46: (25, 40, "stove"),
    47: (25, 40, "stove"), 53: (20, 30, "stove"), 58: (10, 15, "stove"),
    59: (10, 15, "stove"), 66: (10, 15, None), 71: (15, 20, "stove"),
    72: (15, 20, "stove"), 75: (20, 30, "stove"), 77: (25, 35, "stove"),
    86: (20, 30, "stove"), 90: (20, 30, "stove"), 97: (20, 30, "stove"),
    106: (15, 25, "stove"), 111: (20, 30, "stove"), 112: (15, 25, "stove"),
    117: (35, 55, "rice-cooker"), 121: (45, 65, "rice-cooker"),
}
SYNONYMS = {
    "西红柿": "番茄", "蕃茄": "番茄", "马铃薯": "土豆", "洋芋": "土豆",
    "西蓝花": "西兰花", "包菜": "卷心菜", "高丽菜": "卷心菜",
    "全蛋": "鸡蛋", "雞蛋": "鸡蛋", "鸡卵": "鸡蛋",
    "落花生": "花生", "香菜": "芫荽", "圆葱": "洋葱",
    "青葱": "小葱", "虾仁": "虾", "白砂糖": "白糖",
    "麻油": "芝麻油", "香油": "芝麻油", "豆腐干": "豆干",
}
INGREDIENT_FAMILIES = {
    "牛肉": ("牛腩", "牛腱", "牛肩", "牛肋", "牛里脊", "牛腿", "牛排"),
    "猪肉": ("五花肉", "猪里脊", "猪腿", "猪排", "猪肋", "猪肩"),
    "鸡肉": ("鸡胸", "鸡翅", "鸡腿", "鸡高汤", "整鸡"),
    "鸡蛋": ("鸡蛋清", "鸡蛋黄", "蛋清", "蛋黄"),
}
AMOUNT_SOURCES = {"weighed", "label", "photo", "estimate", "recipe"}


def amount_source(raw, reference=False, ratio=False):
    """Validate the amount source and retain approximate composition where relevant."""
    if raw is not None and (not isinstance(raw, str) or (raw and raw not in AMOUNT_SOURCES)):
        raise ValueError("请选择有效的菜品分量来源。")
    if reference:
        return "recipe"
    if ratio:
        return "photo" if raw == "photo" else "estimate"
    return raw or None


def write_targets(db, uid, selected, profile):
    db.execute(
        "INSERT INTO meal_macro_targets VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id,date) DO UPDATE SET "
        "protein=excluded.protein,carbs=excluded.carbs,fat=excluded.fat",
        (uid, selected, *(profile[k] for k in TARGET_FIELDS)),
    )


def ensure_targets(db, uid, selected, profile):
    if db.execute("SELECT 1 FROM meal_macro_targets WHERE user_id=? LIMIT 1", (uid,)).fetchone():
        return
    write_targets(db, uid, selected, profile)


def dated_targets(db, uid, selected):
    macros = db.execute(
        "SELECT protein,carbs,fat FROM meal_macro_targets WHERE user_id=? AND date<=? "
        "ORDER BY date DESC LIMIT 1", (uid, selected),
    ).fetchone()
    energy = db.execute(
        "SELECT kcal FROM energy_targets WHERE user_id=? AND date<=? "
        "ORDER BY date DESC LIMIT 1", (uid, selected),
    ).fetchone()
    return {"kcal": energy[0] if energy else None,
            **dict(zip(MACROS, macros if macros else (None, None, None)))}


def _key(value):
    value = "".join(c for c in normalize("NFKC", value).casefold() if c.isalnum())
    for alias, canonical in SYNONYMS.items():
        value = value.replace(alias, canonical)
    return value


def _labels(raw, field):
    if not isinstance(raw, list) or len(raw) > 24:
        raise ValueError(f"{field}最多可填写二十四项。")
    unique = {}
    for term in raw:
        if (not isinstance(term, str) or not 1 <= len(term.strip()) <= 40
                or any(category(c).startswith("C") for c in term) or not _key(term)):
            raise ValueError(f"{field}每项应为一至四十字的有效名称。")
        unique.setdefault(_key(term), term.strip())
    return list(unique.values())


def _number(value, field, minimum, maximum):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{field}应在 {minimum:g} 至 {maximum:g} 之间。")
    return round(value, 2)


def preferences(db, uid):
    row = db.execute("SELECT data FROM meal_suggestion_preferences WHERE user_id=?", (uid,)).fetchone()
    return json.loads(row[0]) if row else {
        "dislikes": [], "pantry": [], "maxMinutes": None, "budget": None,
        "equipment": [], "prices": {},
    }


def save_preferences(db, uid, data):
    allowed = {"dislikes", "pantry", "maxMinutes", "budget", "equipment", "prices", "addDislike", "priceUpdate"}
    if not data.keys() <= allowed:
        raise ValueError("饮食偏好字段无效。")
    current = {**preferences(db, uid), **data}
    if "addDislike" in data:
        term = _labels([data["addDislike"]], "不喜欢的食物")[0]
        dislikes = _labels(current["dislikes"], "不喜欢的食物")
        if _key(term) not in {_key(v) for v in dislikes}:
            current["dislikes"] = [*dislikes, term]
    if "priceUpdate" in data:
        update = data["priceUpdate"]
        if not isinstance(update, dict) or set(update) != {"id", "value"} or type(update["id"]) is not int:
            raise ValueError("菜品价格格式无效。")
        if not isinstance(current["prices"], dict):
            raise ValueError("菜品价格表格式无效。")
        current["prices"] = {**current["prices"], str(update["id"]): update["value"]}
    equipment = current["equipment"]
    if (not isinstance(equipment, list)
            or any(not isinstance(item, str) or item not in EQUIPMENT for item in equipment)):
        raise ValueError("请选择已有的厨具。")
    max_minutes = _number(current["maxMinutes"], "备餐时间", 5, 240)
    if max_minutes is not None and max_minutes != int(max_minutes):
        raise ValueError("备餐时间请填写整分钟。")
    prices = current["prices"]
    if not isinstance(prices, dict) or len(prices) > len(_recipes()):
        raise ValueError("菜品价格表格式无效。")
    valid_ids = {str(row["id"]) for row in _recipes()}
    if not prices.keys() <= valid_ids:
        raise ValueError("请为带有参考食材的菜品填写价格。")
    parsed_prices = {}
    for recipe_id, price in prices.items():
        if price is not None:
            parsed_prices[recipe_id] = _number(price, "每百克价格", 0, 1000)
    result = {
        "dislikes": _labels(current["dislikes"], "不喜欢的食物"),
        "pantry": _labels(current["pantry"], "现有食材"),
        "maxMinutes": max_minutes,
        "budget": _number(current["budget"], "每餐预算", 0, 10000),
        "equipment": list(dict.fromkeys(equipment)),
        "prices": parsed_prices,
    }
    db.execute(
        "INSERT INTO meal_suggestion_preferences VALUES (?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data",
        (uid, json.dumps(result, ensure_ascii=False)),
    )
    return result


@lru_cache(maxsize=1)
def _recipes():
    from .store import INGREDIENT_MAP

    source = Path(__file__).resolve().parent.parent / "data/chinese_dishes_reference.json"
    dishes = load_dish_references(source, with_ingredients=True)
    result = []
    for dish in dishes.values():
        ingredients = []
        for raw in dish["ingredients"]:
            ingredient = INGREDIENT_MAP.get(REFERENCE_ID_BASE + raw["fdcId"], {})
            labels = (raw["name"], ingredient.get("name", ""),
                      *ingredient.get("aliases", ()), *ingredient.get("photoAliases", ()))
            keys = {_key(v) for v in labels if v}
            families = {family for family, cuts in INGREDIENT_FAMILIES.items() if _matches(cuts, keys)}
            ingredients.append({**raw, "keys": frozenset(keys | families)})
        result.append({**dish, "ingredients": ingredients,
                       "keys": frozenset(_key(v) for v in [dish["name"], *dish["aliases"]]),
                       "cooking": COOKING.get(dish["id"] - DISH_REFERENCE_ID_BASE)})
    return result


def _matches(terms, keys):
    return any(term in key for term in terms for key in keys)


def _intake(meals, selected):
    amounts = {
        name: dict.fromkeys(NUTRIENTS, 0.0)
        for name in ("weighed", "label", "photo", "recipe", "estimate", "reference")
    }
    pending = 0
    recorded = 0
    for meal in meals:
        if meal["date"] != selected:
            continue
        for dish in meal.get("dishes") or [meal]:
            if not dish.get("totalsKnown", True):
                pending += 1
            if not dish.get("items"):
                continue
            fallback = "recipe" if dish.get("referenceDishId") else "estimate" if dish.get("ingredients") else "reference"
            source = dish.get("amountSource") or fallback
            bucket = amounts.get(source, amounts["reference"])
            values = dish["totals"]
            for nutrient in NUTRIENTS:
                bucket[nutrient] += values[nutrient]
            recorded += 1
    return {
        "recorded": recorded, "pending": pending,
        "totals": {k: round(sum(bucket[k] for bucket in amounts.values()), 2) for k in NUTRIENTS},
        "amountSources": {name: {k: round(v, 2) for k, v in bucket.items()}
                          for name, bucket in amounts.items() if any(bucket.values())},
    }


def _best_portion(dish, targets, remaining, unit_price, budget):
    maximum = min(350, round(dish["yieldGrams"] * 1.25))
    if unit_price and budget is not None:
        maximum = min(maximum, math.floor(100 * budget / unit_price))
    if maximum < 60:
        return None
    if not dish["kcal"]:
        return None
    maximum = min(maximum, math.floor(100 * remaining["kcal"] / dish["kcal"]))
    if maximum < 60:
        return None
    portion_choices = {*range(60, maximum + 1, 20), maximum}

    # Compare the fraction filled against the scaled remaining targets; stronger
    # overshoot penalties stop a single macro-rich dish dominating the suggestions.
    def score(grams):
        nutrients = {k: round(dish[k] * grams / 100, 2) for k in NUTRIENTS}
        covered = {k: round(min(remaining[k], nutrients[k]), 2) for k in NUTRIENTS}
        gain = sum(covered[k] / max(remaining[k], targets[k] / 8) for k in MACROS)
        excess = sum(max(0, nutrients[k] - remaining[k]) / targets[k] for k in MACROS)
        return gain - 2 * excess, grams, nutrients, covered

    rank, grams, nutrients, covered = max(map(score, portion_choices), key=lambda choice: (choice[0], -choice[1]))
    if rank <= 0:
        return None
    return rank, grams, nutrients, covered


def _suggestions(prefs, targets, remaining, pattern=None):
    disliked = [_key(v) for v in prefs["dislikes"]]
    pantry = [_key(v) for v in prefs["pantry"]]
    options = []
    for dish in _recipes():
        ingredients = dish["ingredients"]
        if _matches(disliked, dish["keys"]) or any(_matches(disliked, raw["keys"]) for raw in ingredients):
            continue
        pattern_focus = diet_patterns.recipe_focus(pattern, dish) if pattern else []
        if pattern and not pattern_focus:
            continue
        cooking = dish["cooking"]
        if prefs["maxMinutes"] is not None and (not cooking or cooking[1] > prefs["maxMinutes"]):
            continue
        if prefs["equipment"] and (not cooking or (cooking[2] and cooking[2] not in prefs["equipment"])):
            continue
        unit_price = prefs["prices"].get(str(dish["id"]))
        choice = _best_portion(dish, targets, remaining, unit_price, prefs["budget"])
        if not choice:
            continue
        rank, grams, nutrients, covered = choice
        available = [raw["name"] for raw in ingredients if _matches(pantry, raw["keys"])]
        rank += .35 * len(available) / len(ingredients)
        rank += min(.24, .08 * len(pattern_focus))
        price = round(unit_price * grams / 100, 2) if unit_price is not None else None
        candidate = dict(
            id=dish["id"], name=dish["name"], grams=grams, nutrients=nutrients, covered=covered,
            ingredients=[raw["name"] for raw in ingredients], pantryMatches=available,
            cookingMinutes=list(cooking[:2]) if cooking else None,
            equipment=EQUIPMENT.get(cooking[2]) if cooking else None,
            price=price, pricePer100g=unit_price, source=dish["source"]["name"],
            allergen_info=dish["allergen_info"], patternFocus=pattern_focus,
        )
        price_unknown = prefs["budget"] is not None and unit_price is None
        options.append((price_unknown, -rank, dish["id"], candidate))
    return [candidate for _, _, _, candidate in sorted(options)[:5]]


def recommend(db, uid, selected, meals, pattern_id=None):
    pattern = diet_patterns.select(pattern_id)
    prefs = preferences(db, uid)
    targets = dated_targets(db, uid, selected)
    intake = _intake(meals, selected)
    remaining = {k: None if target is None else round(max(0, target - intake["totals"][k]), 2)
                 for k, target in targets.items()}
    completed = db.execute("SELECT 1 FROM meal_days WHERE user_id=? AND date=?", (uid, selected)).fetchone()
    status = "ready"
    suggestions = []
    if completed:
        status = "completed"
    elif any(value is None for value in targets.values()):
        status = "target_missing"
    elif remaining["kcal"] <= 0 or not any(remaining[k] for k in MACROS):
        status = "target_reached"
    else:
        recipe_filter = pattern if pattern and pattern["recommendation_mode"] == "meal_filter" else None
        suggestions = _suggestions(prefs, targets, remaining, recipe_filter)
        if not suggestions:
            status = "no_match"
    slots = {meal["name"] for meal in meals if meal["date"] == selected}
    meal_name = ("加餐" if "晚餐" in slots else "晚餐" if {"午餐", "中餐", "早午餐"} & slots
                 else "午餐" if {"早餐", "早饭"} & slots else "早餐")
    return dict(date=selected, targets=targets, intake=intake, remaining=remaining,
                preferences=prefs, equipmentOptions=EQUIPMENT, suggestions=suggestions,
                status=status, mealName=meal_name, selected_pattern=None if pattern is None else {
                    key: pattern[key] for key in ("id", "title", "recommendation_mode")
                })
