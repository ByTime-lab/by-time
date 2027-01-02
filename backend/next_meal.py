"""Read-only meal suggestions from dated targets and pinned recipe estimates."""

from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from unicodedata import category, normalize

from . import diet_patterns, meal_micronutrients, diary_targets, meal_budget, meal_plans, nutrition_totals
from .allergens import ALLERGENS
from .catalog_reference import REFERENCE_ID_BASE
from .dish_reference import DISH_REFERENCE_ID_BASE, load_dish_references
from .formulas import meal_totals, portion_nutrients

MACROS = ("protein", "carbs", "fat")
NUTRIENTS = ("kcal", *MACROS)
MACRO_ENERGY = {"protein": 4, "carbs": 4, "fat": 9}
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
CREATE TABLE IF NOT EXISTS meal_macro_confirmations(
    user_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    PRIMARY KEY(user_id,date),
    FOREIGN KEY(user_id,date) REFERENCES meal_macro_targets(user_id,date) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS diary_macro_changes(
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL, nutrient TEXT NOT NULL, amount REAL NOT NULL,
    PRIMARY KEY(user_id,date,nutrient)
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
    "香油": "芝麻油", "豆腐干": "豆干",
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
        return "photo" if raw == "photo" else "recipe"
    if ratio:
        return "photo" if raw == "photo" else "estimate"
    return raw or None


def write_targets(db, uid, selected, profile, *, explicit=True):
    db.execute(
        "INSERT INTO meal_macro_targets VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id,date) DO UPDATE SET "
        "protein=excluded.protein,carbs=excluded.carbs,fat=excluded.fat",
        (uid, selected, *(profile[k] for k in TARGET_FIELDS)),
    )

    if explicit:
        db.execute("DELETE FROM diary_macro_changes WHERE user_id=? AND date=?",(uid,selected))
        db.execute("INSERT OR IGNORE INTO meal_macro_confirmations VALUES(?,?)",(uid,selected))


def ensure_targets(db, uid, selected, profile):
    if db.execute("SELECT 1 FROM meal_macro_targets WHERE user_id=? LIMIT 1", (uid,)).fetchone():
        return
    write_targets(db, uid, selected, profile, explicit=False)


def explicit_macros(db, uid, row):
    """Old desktop versions distinguish edits from first-run reference values in the edit log."""
    if tuple(row[k] for k in MACROS) != (100,250,65):
        return True
    return bool(db.execute("SELECT 1 FROM meal_macro_confirmations WHERE user_id=? AND date=?",
                           (uid,row["date"])).fetchone() or db.execute(
        "SELECT 1 FROM edits WHERE user_id=? AND kind='profile' AND substr(recorded_at,1,10)=? AND "
        "(fields LIKE '%proteinTarget%' OR fields LIKE '%fatTarget%' OR fields LIKE '%carbsTarget%')",
        (uid,row["date"])).fetchone())


def dated_targets(db, uid, selected, *, with_evidence=False):
    since=diary_targets.first_exchange(db,uid)
    exchanged=bool(since and since<=selected)
    candidates=db.execute("SELECT date,protein,carbs,fat FROM meal_macro_targets WHERE user_id=? AND date<=? "
                          "ORDER BY date DESC",(uid,selected))
    row=next((r for r in candidates if not exchanged or explicit_macros(db,uid,r)),None)
    energy = db.execute(
        "SELECT kcal,date,source FROM energy_targets WHERE user_id=? AND date<=? "
        "AND (?=0 OR source NOT IN ('初始参考','升级时的目标')) ORDER BY date DESC LIMIT 1",
        (uid, selected,exchanged),
    ).fetchone()
    # A diary may specify just one nutrient. Preserve the unknowns and only carry forward
    # actual previous goals. A new full desktop target supersedes earlier partial changes.
    cutoff=row["date"] if row and explicit_macros(db, uid, row) else ""
    partial=db.execute("SELECT nutrient,amount,date FROM diary_macro_changes "
                       "WHERE user_id=? AND date>=? AND date<=? ORDER BY date",
                       (uid,cutoff,selected)).fetchall()
    result={k:row[k] if row and (cutoff or not partial) else None for k in MACROS}
    result.update({k:v for k,v,_ in partial})
    if partial and not db.execute(
        "SELECT 1 FROM energy_targets WHERE user_id=? AND date<=? AND source NOT IN ('初始参考','升级时的目标')",
        (uid,selected)).fetchone():
        energy=None
    result = {"kcal":energy[0] if energy else None, **result}
    if not with_evidence:
        return result
    # A stored macro row does not necessarily prove where it was set. Keep
    # imported free text and login/account details out of every chart.
    evidence = dict.fromkeys(result)
    if energy:
        source = energy[2] if energy[2] in {"演示目标", "初始参考", "升级时的目标", "已采纳建议",
                                         "手动设置", "私有日记"} else "已保存目标"
        evidence["kcal"] = dict(date=energy[1], source=source)
    if row and (cutoff or not partial):
        for key in MACROS:
            if row[key] is not None:
                evidence[key] = dict(date=row["date"], source="已保存目标" if cutoff else "初始参考")
    for key, value, when in partial:
        # Desktop edits and incoming values share this table without a source column.
        evidence[key] = dict(date=when, source="已保存目标") if value is not None else None
    return result, evidence


def planning_targets(db,uid,selected):
    mode=diary_targets.mode_on(db,uid,selected)
    if mode=="自动":
        if selected < date.today().isoformat():
            return dict.fromkeys(NUTRIENTS), mode, "这天没有保存固定目标，保留实际摄入。"
        values,reason=diary_targets.automatic(db,uid,selected)
        return values,mode,reason
    return dated_targets(db,uid,selected),mode,""


def _key(value):
    value = "".join(c for c in normalize("NFKC", value).casefold() if c.isalnum())
    for alias, canonical in SYNONYMS.items():
        value = value.replace(alias, canonical)
    return re.sub("(?<!芝)麻油", "芝麻油", value)


def _labels(raw, field):
    from .diary_records import ensure_safe_text
    if not isinstance(raw, list) or len(raw) > 24:
        raise ValueError(f"{field}最多可填写二十四项。")
    unique = {}
    for term in raw:
        if (not isinstance(term, str) or not 1 <= len(term.strip()) <= 40
                or any(category(c).startswith("C") for c in term) or not _key(term)):
            raise ValueError(f"{field}每项应为一至四十字的有效名称。")
        ensure_safe_text(term)
        unique.setdefault(_key(term), term.strip())
    return list(unique.values())


def _number(value, field, minimum, maximum):
    if value is None:
        return None
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{field}应在 {minimum:g} 至 {maximum:g} 之间。")
    if value != round(value, 2):
        raise ValueError(f"{field}最多保留两位小数。")
    return round(value, 2)


def preferences(db, uid):
    row = db.execute("SELECT data FROM meal_suggestion_preferences WHERE user_id=?", (uid,)).fetchone()
    return {"allergens": [], **json.loads(row[0])} if row else {
        "allergens": [], "dislikes": [], "pantry": [], "maxMinutes": None, "budget": None,
        "equipment": [], "prices": {},
    }


def _preference_version(db, uid, prefs):
    from .diary_guard import journal_version
    from .diary_sync import digest
    return digest(["meal-preferences", uid, journal_version(db, uid), prefs])


def edit_preferences(db, uid, data):
    """Guard a displayed form, independently of an unrelated meal or workout edit."""
    from .diary_guard import stamp
    from .meal_changes import StaleMeal
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if not isinstance(data, dict):
        raise ValueError("请核对饮食偏好。")
    changes = dict(data)
    if "preferenceVersion" in changes:
        stale = changes.pop("preferenceVersion") != _preference_version(db, uid, preferences(db, uid))
    else:
        # A local client with no connection history can still use the original form.
        stale = stamp(db, uid) is not None
    if stale:
        raise StaleMeal("饮食偏好或授权已变化，请先核对最新的排除项。")
    return save_preferences(db, uid, changes)


def save_preferences(db, uid, data):
    allowed = {"allergens", "dislikes", "pantry", "maxMinutes", "budget", "equipment", "prices", "addDislike", "priceUpdate"}
    if not data.keys() <= allowed:
        raise ValueError("饮食偏好字段无效。")
    old = preferences(db, uid)
    current = {**old, **data}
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
    excluded = current["allergens"]
    if not isinstance(excluded, list) or any(name not in ALLERGENS for name in excluded):
        raise ValueError("请选择已列出的过敏原。")
    result = {
        "allergens": list(dict.fromkeys(excluded)),
        "dislikes": _labels(current["dislikes"], "不喜欢的食物"),
        "pantry": _labels(current["pantry"], "现有食材"),
        "maxMinutes": max_minutes,
        "budget": _number(current["budget"], "每餐预算", 0, 10000),
        "equipment": list(dict.fromkeys(equipment)),
        "prices": parsed_prices,
    }
    if result == old:
        return result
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
    from .store import FOOD_MAP
    rows = [m for m in meals if m["date"] == selected]
    summary = nutrition_totals.summarize(rows)
    amounts = {
        name: dict.fromkeys(NUTRIENTS, 0)
        for name in ("weighed", "label", "photo", "recipe", "estimate", "reference")
    }
    pending = 0
    recorded = 0
    unknown = {source:set() for source in amounts}
    used = set()
    for meal in rows:
        groups = {}
        for dish in meal.get("dishes") or [meal]:
            if not dish.get("totalsKnown", True):
                pending += 1
            if not dish.get("items") and not dish.get("labelValues"):
                continue
            fallback = "recipe" if dish.get("referenceDishId") else "estimate" if dish.get("ingredients") else "reference"
            source = dish.get("amountSource") or fallback
            source = source if source in amounts else "reference"
            used.add(source)
            if dish.get("labelValues"):
                unknown[source].update(k for k in MACROS if k not in dish["labelValues"])
            groups.setdefault(source, []).extend(dish.get("items", []))
            recorded += 1
        # Per-dish rounding can invent a hundredth per row. Use differences of
        # cumulative subtotals, ending on the actual stored meal total.
        items, previous = [], dict.fromkeys(NUTRIENTS, 0)
        for index, (source, parts) in enumerate(groups.items(), 1):
            items.extend(parts)
            values = meal["totals"] if index == len(groups) else meal_totals(items, FOOD_MAP)
            for key in NUTRIENTS:
                current = round(values[key]*100)
                amounts[source][key] += current-previous[key]
                previous[key] = current
    return {
        "recorded": recorded, "pending": pending,
        "totals": {k: None if any(k in missing for missing in unknown.values()) else summary["known"][k]
                   for k in NUTRIENTS},
        "amountSources": {name: {k: None if k in unknown[name] else v/100 for k, v in bucket.items()}
                          for name, bucket in amounts.items() if name in used},
        **summary,
    }


def _macro_shares(amounts):
    if any(amounts[key] is None for key in MACROS):
        return None
    energy = {key: amounts[key] * MACRO_ENERGY[key] for key in MACROS}
    total = sum(energy.values())
    return {key: value / total for key, value in energy.items()} if total else None


def _share_percentages(shares):
    return {key: round(value * 100, 1) for key, value in shares.items()} if shares else None


def _best_portion(dish, targets, remaining, desired_shares, unit_price, budget):
    shares = _macro_shares(dish)
    if not shares or not dish["kcal"]:
        return None
    # Reserve especially fat-dense recipes for manual logging or browsing.
    if shares["fat"] >= .75 and dish["fat"] >= 20:
        return None
    maximum = min(250, math.floor(dish["yieldGrams"]), math.floor(100 * remaining["kcal"] / dish["kcal"]))
    if unit_price and budget is not None:
        maximum = min(maximum, math.floor(100 * budget / unit_price))
    if shares["fat"] >= .55:
        fat_limit = min(18, targets["fat"] * .25)
        maximum = min(maximum, math.floor(100 * fat_limit / dish["fat"]))
    if maximum < 60:
        return None
    portions = sorted({*range(60, maximum + 1, 10), maximum})

    # A modest tolerance accounts for mixed recipes when one daily macro is nearly filled.
    limits = {key: remaining[key] + min(4, targets[key] * .04) for key in MACROS}
    balance = 1 - sum(abs(shares[key] - desired_shares[key]) for key in MACROS) / 2
    before = sum((remaining[key] / targets[key]) ** 2 for key in NUTRIENTS)
    candidates = []
    for grams in portions:
        nutrients = portion_nutrients(dish, grams, NUTRIENTS)
        if any(nutrients[key] > limits[key] for key in MACROS):
            continue
        covered = {k: round(min(remaining[k], nutrients[k]), 2) for k in NUTRIENTS}
        after = sum(((remaining[key] - covered[key]) / targets[key]) ** 2 for key in NUTRIENTS)
        excess = sum((nutrients[key] - covered[key]) / targets[key] for key in MACROS)
        rank = (before - after) * balance ** 2 - excess
        if rank > 0:
            candidates.append((rank, grams, nutrients, covered, shares))
    return max(candidates, key=lambda choice: (choice[0], -choice[1]), default=None)


def _suggestions(prefs, targets, remaining, pattern=None, meal_name=None):
    disliked = [_key(v) for v in prefs["dislikes"]]
    pantry = [_key(v) for v in prefs["pantry"]]
    balanced_pattern = diet_patterns.select("balanced")
    target_shares, remaining_shares = _macro_shares(targets), _macro_shares(remaining)
    desired_shares = {key: .8 * remaining_shares[key] + .2 * target_shares[key] for key in MACROS}
    options = []
    for dish in _recipes():
        ingredients = dish["ingredients"]
        info = dish["allergen_info"]
        if set(prefs.get("allergens", ())).intersection(info["possible"] + info["contains"]):
            continue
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
        choice = _best_portion(dish, targets, remaining, desired_shares, unit_price, prefs["budget"])
        if not choice:
            continue
        rank, grams, nutrients, covered, shares = choice
        portion_ingredients = [
            {"fdcId": raw["fdcId"], "name": raw["name"], "grams": raw["grams"] * grams / dish["yieldGrams"]}
            for raw in ingredients
        ]
        # These food-quality signals only compare portions already within the macro limits.
        food_group_match = bool(diet_patterns.recipe_focus(balanced_pattern, dish))
        fiber = round(dish["fiber"] * grams / 100, 1)
        rank *= (1 + .05 * meal_micronutrients.variety_score(portion_ingredients)
                 + .03 * min(1, fiber / 6) + .03 * food_group_match)
        available = [raw["name"] for raw in ingredients if _matches(pantry, raw["keys"])]
        rank += .06 * len(available) / len(ingredients)
        rank += min(.06, .02 * len(pattern_focus))
        price = round(unit_price * grams / 100, 2) if unit_price is not None else None
        candidate = dict(
            id=dish["id"], name=dish["name"], grams=grams, nutrients=nutrients, covered=covered,
            macroShares=_share_percentages(shares), fiber=fiber,
            ingredients=[raw["name"] for raw in ingredients], pantryMatches=available,
            cookingMinutes=list(cooking[:2]) if cooking else None,
            equipment=EQUIPMENT.get(cooking[2]) if cooking else None,
            price=price, pricePer100g=unit_price, source=dish["source"]["name"],
            allergen_info=dish["allergen_info"], patternFocus=pattern_focus,
        )
        price_unknown = prefs["budget"] is not None and unit_price is None
        snack_at_main_meal = meal_name in {"午餐", "晚餐"} and dish["category"] == "中式点心"
        options.append((price_unknown, snack_at_main_meal, -rank, dish["id"], candidate, portion_ingredients))
    return [
        {**candidate, "micronutrients": meal_micronutrients.options(ingredients)}
        for _, _, _, _, candidate, ingredients in sorted(options)[:5]
    ]


def recommend(db, uid, selected, meals, pattern_id=None, slot=None, replace=None):
    if pattern_id is None:
        p=db.execute("SELECT data FROM user_profiles WHERE user_id=?",(uid,)).fetchone()
        pattern_id=json.loads(p[0]).get("dietPattern") if p else None
    pattern = diet_patterns.select(pattern_id)
    prefs = preferences(db, uid)
    planning = planning_targets(db, uid, selected)
    targets, mode, reason = planning
    intake = _intake(meals, selected)
    budget = meal_budget.for_day(db, uid, selected, meals, replace=replace, intake=intake, planning=planning)
    # Preserve provisional suggestions for partly entered dishes. A missing label field
    # cannot be inferred from other meals or substituted with zero.
    remaining = budget["knownRemaining"].copy() if intake["mealCount"] else targets.copy()
    for key, value in intake["totals"].items():
        if intake["mealCount"] and value is None:
            remaining[key] = None
    spendable = nutrition_totals.balance(remaining, budget["reserved"])
    slots = {meal_plans.canonical_slot(meal["name"], meal["name"]) for meal in meals if meal["date"] == selected}
    meal_name = ("加餐" if "晚餐" in slots else "晚餐" if {"午餐", "早午餐"} & slots
                 else "午餐" if "早餐" in slots else "早餐")
    if slot in meal_plans.SLOTS.values():
        meal_name = slot
    key = next(k for k, name in meal_plans.SLOTS.items() if name == meal_name)
    existing = next((plan for _, k, plan in meal_plans.entries(db, uid, selected, selected) if k == key), None)
    completed = bool(existing and existing["status"] == "done")
    exclusions = (meal_plans.exclusions(existing, prefs["allergens"])
                  if existing and existing["status"] == "planned" else [])
    if replace is not None and (replace != key or slot != meal_name):
        raise ValueError("请核对要替换的餐次。")
    version = meal_budget.version(db, uid, selected, key, replace=replace is not None,
                                  targets=targets, preferences=prefs)
    status = "ready"
    suggestions = []
    if budget["completed"]:
        status = "completed"
    elif any(value is None for value in targets.values()):
        status = "target_missing"
    elif any(v is None for v in remaining.values()) or (intake["pending"] and not intake["recorded"]):
        status = "intake_missing"
    elif remaining["kcal"] <= 0 or not any(remaining[k] > 0 for k in MACROS):
        status = "target_reached"
    elif spendable["kcal"] <= 0 or not any(spendable[k] > 0 for k in MACROS):
        status = "reserved"
    else:
        recipe_filter = pattern if pattern and pattern["recommendation_mode"] == "meal_filter" else None
        suggestions = _suggestions(prefs, targets, {k: max(0, v) for k, v in spendable.items()}, recipe_filter, meal_name)
        for row in suggestions:
            # Ranking tolerates a small macro excess. Show the signed amount including
            # existing reservations, not a claim that the user already ate those foods.
            row["afterPortion"] = nutrition_totals.balance(budget["available"], row["nutrients"])
        if not suggestions:
            status = "no_match"
    times = meal_plans.display_times(db, uid, selected, selected).get(selected) if budget["plans"] or replace else None
    return dict(date=selected, targets=targets, targetMode=mode, targetReason=reason, intake=intake, remaining=remaining,
                **({"displayTimes":times} if times else {}),
                budget=budget, reserved=budget["reserved"], available=budget["available"],
                budgetVersion=version if replace is None else None,
                replacementToken=version if replace is not None else None,
                provisional=bool(intake["pending"] and suggestions),
                incompleteIds=[m["id"] for m in meals if m["date"]==selected and "id" in m and not m.get("totalsKnown",True)],
                targetShares=_share_percentages(_macro_shares(targets)),
                preferences=prefs, preferenceVersion=_preference_version(db, uid, prefs),
                slotCompleted=completed, planExclusions=exclusions,
                allergenOptions=ALLERGENS, equipmentOptions=EQUIPMENT, suggestions=suggestions,
                status=status, mealName=meal_name, selected_pattern=None if pattern is None else {
                    key: pattern[key] for key in ("id", "title", "recommendation_mode")
                })
