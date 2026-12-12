"""Local meal and ingredient-list recognition. Parse whole names, never fragments."""

import re
from unicodedata import category, normalize

from .dish_reference import dish_name_key
from .formulas import number


_UNITS = {"克": 1, "公克": 1, "g": 1, "千克": 1000, "公斤": 1000, "kg": 1000, "斤": 500, "两": 50}
_HOUSEHOLD = {
    "米饭": {"碗": 150}, "白米饭": {"碗": 150}, "鸡蛋": {"个": 50}, "水煮蛋": {"个": 50},
    "水煮鸡蛋": {"个": 50}, "香蕉": {"根": 100}, "牛奶": {"杯": 250, "毫升": 1, "ml": 1},
    "豆浆": {"杯": 250, "毫升": 1, "ml": 1}, "全麦面包": {"片": 30}, "苹果": {"个": 160},
}
# These are ingredient-list aliases only. They must never map an ambiguous
# ingredient in a photograph to its raw weight.
_RAW_NAMES = {
    "番茄": "生红番茄", "西红柿": "生红番茄", "蕃茄": "生红番茄", "鸡蛋": "生全蛋",
    "鸡胸肉": "生鸡胸肉", "去皮鸡胸肉": "生鸡胸肉", "西兰花": "生西兰花", "西蓝花": "生西兰花",
    "葱": "生小葱", "小葱": "生小葱", "洋葱": "生洋葱", "大蒜": "生大蒜", "蒜": "生大蒜",
    "姜": "生姜", "青甜椒": "生青甜椒", "甜椒": "生红甜椒", "盐": "食盐", "水": "无味瓶装水",
    "酱油": "酱油（大豆与小麦）", "生抽": "酱油（大豆与小麦）",
}
_TRANSFORMS = str.maketrans({"雞": "鸡", "飯": "饭", "燒": "烧", "魚": "鱼", "紅": "红",
                            "蘭": "兰", "麵": "面", "豬": "猪", "蝦": "虾", "蔥": "葱"})
_DIGITS = dict(zip("零一二三四五六七八九两", (*range(10), 2)))
_AMOUNT = r"(?P<amount>\d{1,6}(?:\.\d{1,2})?|半|[零一二三四五六七八九两十百千]{1,9}?)\s*(?P<unit>公斤|千克|公克|毫升|kg|ml|克|斤|两|个|碗|杯|片|根|g)"
_PREFIX = re.compile(r"^" + _AMOUNT + r"\s*(?:的)?(?P<label>.+)$", re.I)
_SUFFIX = re.compile(r"^(?P<label>.+?)\s*(?:约|共|[:×*])?\s*" + _AMOUNT + "$", re.I)
_BARE = re.compile(_AMOUNT, re.I)
_SPACE = re.compile(r"\s*(?:还有|以及|和|与)\s*|\s+")
_SLOTS = re.compile(r"^(?:今天)?(早餐|午餐|晚餐|加餐|早午餐|早饭|午饭|晚饭)(?:吃了|吃)?\s*:?\s*")
_SEP = re.compile(r"[,;、+\n。]+")
_COOKED = {"成品", "成品重", "成品总重", "成品重量", "熟重", "出锅重", "整锅", "整锅重"}
_PORTION = {"吃了", "我吃了", "吃掉", "食用", "吃", "实吃", "食用量", "我的份量", "我的分量"}


def _quantity(value):
    if value == "半":
        return .5
    if value.isascii():
        return float(value)
    if not set("十百千").intersection(value):
        if len(value) != 1:
            raise ValueError("请用数字写明分量，例如 150 克。")
        return _DIGITS[value]
    total, digit, previous = 0, None, 10000
    for c in value:
        if c in _DIGITS:
            if digit:
                raise ValueError("中文数字不明确，请用数字写明分量。")
            digit = _DIGITS[c]
        else:
            unit = {"十": 10, "百": 100, "千": 1000}[c]
            if unit >= previous:
                raise ValueError("中文数字不明确，请用数字写明分量。")
            total += (digit or 1) * unit
            digit, previous = None, unit
    if digit and previous > 10 and "零" not in value:
        raise ValueError("中文数字不明确，请用数字写明分量。")
    return total + (digit or 0)


def _separate(text):
    """Only split a soft boundary after a complete name and amount, in either order."""
    for group in _SEP.split(text):
        group = group.strip()
        if not group:
            continue
        start = 0
        for match in _SPACE.finditer(group):
            before = group[start:match.start()].strip()
            # A bare prefix such as “100 克” still needs its food name.
            if len(before) > 90:
                raise ValueError("请用逗号或换行分隔菜品和食材。")
            if not _BARE.fullmatch(before) and (_PREFIX.fullmatch(before) or _SUFFIX.fullmatch(before)):
                yield before
                start = match.end()
        if group[start:].strip():
            yield group[start:].strip()


def _piece(raw):
    label = re.sub(r"\s+", "", raw).strip()
    if not label or len(label) > 90 or any(category(c).startswith("C") for c in label):
        raise ValueError("请核对食物名称和分量。")
    # Reject malformed numeric suffixes rather than silently keeping a suffix
    # such as “5克” from a negative weight, range, or fraction.
    m = _PREFIX.fullmatch(label) or _SUFFIX.fullmatch(label)
    if not m:
        if re.search(r"\d", label):
            raise ValueError(f"请核对「{label[:24]}」的单位，每项只写一份重量。")
        return label, None, False
    name = m["label"].strip()
    if not name or re.search(r"[\d.+/×*~～:−—-]", name) or _BARE.fullmatch(label):
        raise ValueError(f"请核对「{label[:24]}」的名称和分量。")
    unit = m["unit"].lower()
    factor = _UNITS.get(unit)
    estimated = factor is None
    if estimated:
        factor = _HOUSEHOLD.get(name, {}).get(unit)
    if factor is None:
        raise ValueError(f"「{name}」的分量不明确，请改用克。")
    return name, number(_quantity(m["amount"]) * factor, "食物重量", .1, 10000), estimated


def _lookup(foods, recipes):
    catalog, exact, legacy = {}, {}, {}
    for food in foods:
        for label in (food["name"], *food.get("photoAliases", [])):
            key = dish_name_key(label)
            if key not in exact or exact[key] == food["id"]:
                exact[key] = food["id"]
            else:
                exact[key] = None
        if not food.get("source"):
            legacy[dish_name_key(food["name"])] = food["id"]
    for recipe in recipes:
        for label in (recipe["name"], *recipe["aliases"]):
            catalog.setdefault(dish_name_key(label), set()).add(recipe["id"])
    return catalog, exact, legacy


def parse_recipe(text, foods, recipes):
    """Return an editable draft. Unknown dish names and conflicts stay explicit."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1800:
        raise ValueError("请填写一至一千八百字的菜名或配料表。")
    text = normalize("NFKC", text.strip()).translate(_TRANSFORMS)
    slot = _SLOTS.match(text)
    if slot:
        text = text[slot.end():]
    text = re.sub(r"^(?:今天)?(?:我)?吃了", "", text).strip()
    title = re.match(r"^([^,;、+:\n]{1,60}?)\s*:\s*", text)
    if title and _BARE.fullmatch(_SEP.split(text[title.end():], 1)[0].strip()):
        title = None
    recipe_name = title[1].strip() if title else ""
    if title:
        text = text[title.end():]
        if recipe_name in ("食材", "配料", "用料"):
            recipe_name = ""
        text = re.sub(r"^(?:食材|用料|配料)\s*:?", "", text).strip()
    # A colon after a dish denotes its recipe. Without one, every item is a
    # separate dish, so “红烧牛肉” never falls back to matching “牛肉”.
    pieces = list(_separate(text))
    if not pieces or len(pieces) > 32:
        raise ValueError("请按逗号或换行分隔，每次最多三十项食物。")
    catalog, exact, legacy = _lookup(foods, recipes)
    food_by_id = {row["id"]: row for row in foods}
    dishes, ingredients, metadata = [], [], {}
    estimated = False
    for piece in pieces:
        name, grams, approximate = _piece(piece)
        if len(name) > 60:
            raise ValueError("每道菜或食材名称最多六十字。")
        if name in _COOKED | _PORTION:
            field = "yieldGrams" if name in _COOKED else "portionGrams"
            if not title or field in metadata or not grams or approximate:
                raise ValueError("请在带菜名的配料表内分别标明一次成品重和食用量。")
            metadata[field] = grams
            continue
        if title:
            if not grams:
                raise ValueError(f"请填写「{name}」的食材重量。")
            key = dish_name_key(_RAW_NAMES.get(name, name))
            fid = exact.get(key) or legacy.get(key)
            ingredients.append({"name": name, "foodId": fid, "grams": grams,
                                "referenceName": food_by_id[fid]["name"] if fid else None})
            estimated |= approximate
        else:
            key = dish_name_key(name)
            ids = sorted(catalog.get(key, ()))
            fid = None if ids else legacy.get(key) or exact.get(key)
            dish = {"name": name, "portionGrams": grams, "items": [],
                    "match": "multiple" if len(ids) > 1 else "recipe" if ids else "food" if fid else "unknown",
                    "amountSource": "estimate" if approximate else None}
            if len(ids) == 1:
                dish["referenceDishId"] = ids[0]
            if fid and grams:
                dish["items"].append({"foodId": fid, "grams": grams})
                dish["referenceName"] = food_by_id[fid]["name"]
            dishes.append(dish)
    if title:
        if not ingredients or len(ingredients) > 30:
            raise ValueError("一道菜需要一至三十项食材。")
        if metadata and len(metadata) != 2:
            raise ValueError("按整锅配料分餐时，请同时填写成品重和吃了多少克。")
        if metadata and metadata["portionGrams"] > metadata["yieldGrams"]:
            raise ValueError("吃下的分量不能超过成品总重。")
        dishes.append({"name": recipe_name, "items": ingredients, **metadata,
                       "match": "batch", "amountSource": "estimate" if estimated else None})
    if len(dishes) > 30:
        raise ValueError("每餐最多三十道菜。")
    meal = slot[1] if slot else None
    return {"mealName": {"早饭": "早餐", "午饭": "午餐", "晚饭": "晚餐"}.get(meal, meal), "dishes": dishes}
