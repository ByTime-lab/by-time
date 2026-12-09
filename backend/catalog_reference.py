"""Load the pinned nutrition-data snapshot and match compatible photo ingredients."""

import csv
import math
import re
from unicodedata import normalize


REFERENCE_ID_BASE = 1_000_000
MAX_FOOD_ID = 2_147_483_647
_SOURCE_NAME = "美国农业部食物成分库"
_NUTRIENT_COLUMNS = {
    "kcal": "kcal_per_100g",
    "protein": "protein_g_per_100g",
    "carbs": "carbs_g_per_100g",
    "fat": "fat_g_per_100g",
    "fiber": "fiber_g_per_100g",
}
_REQUIRED_COLUMNS = {"fdc_id", "name_zh", "preparation", "source_url", *_NUTRIENT_COLUMNS.values()}

# Photo aliases are narrower than the general food search. A generic ingredient
# name must not conflate raw and cooked weights or change the preparation method.
_EQUIVALENT_NAMES = {
    167762: ("草莓", "鲜草莓"),
    167765: ("西瓜", "西瓜果肉"),
    168409: ("生带皮黄瓜", "带皮生黄瓜"),
    168463: ("煮菠菜", "无盐水煮菠菜"),
    168875: ("熟糙米饭", "熟中粒糙米"),
    168878: ("米饭", "白米饭", "熟米饭", "熟白米饭", "长粒白米饭", "熟长粒米饭"),
    168917: ("煮熟的藜麦", "煮藜麦"),
    168926: ("煮鸡蛋面", "煮熟的鸡蛋面", "熟鸡蛋面"),
    168928: ("煮熟的意大利面", "煮意大利面", "熟意面"),
    169097: ("鲜甜橙", "新鲜甜橙"),
    169124: ("菠萝", "鲜菠萝"),
    169655: ("白糖", "砂糖"),
    169910: ("生芒果果肉", "鲜芒果"),
    169967: ("煮西兰花", "水煮西蓝花", "无盐水煮西兰花"),
    169980: ("煮大白菜",),
    170050: ("熟番茄", "熟西红柿"),
    170379: ("生西蓝花",),
    170394: ("煮胡萝卜", "熟水煮胡萝卜"),
    170397: ("水煮菜花", "水煮白花菜", "煮菜花"),
    170457: ("生番茄", "生西红柿", "生红色西红柿"),
    171016: ("香油", "芝麻香油"),
    171077: ("鸡胸肉（生）", "生的鸡胸肉", "生去皮鸡胸肉"),
    171287: ("生鸡蛋", "生全鸡蛋"),
    171413: ("纯橄榄油",),
    171477: ("烤熟的鸡胸肉", "烤制鸡胸肉", "烘烤鸡胸肉", "烤去皮鸡胸肉"),
    171688: ("带皮生苹果", "带皮鲜苹果"),
    171711: ("蓝莓", "鲜蓝莓"),
    172451: ("炸豆腐",),
    173424: ("水煮蛋", "水煮鸡蛋", "煮鸡蛋", "煮熟的鸡蛋", "全熟水煮蛋", "白煮蛋"),
    173468: ("餐桌盐", "烹调盐"),
    173757: ("煮鹰嘴豆", "熟水煮鹰嘴豆"),
    173944: ("香蕉", "鲜香蕉", "新鲜香蕉", "去皮香蕉"),
}


def photo_lookup_key(name):
    return normalize("NFKC", name).strip().casefold()


def _quantity(row, column, maximum):
    value = float(row[column])
    if not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(column)
    return value


def load_reference_foods(path):
    foods = []
    seen_ids = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not _REQUIRED_COLUMNS.issubset(reader.fieldnames or ()):
            raise ValueError("营养参考快照缺少必要字段。")
        for row in reader:
            try:
                fdc_id = int(row["fdc_id"])
                food_id = REFERENCE_ID_BASE + fdc_id
                if not REFERENCE_ID_BASE < food_id <= MAX_FOOD_ID or food_id in seen_ids:
                    raise ValueError("fdc_id")
                name = row["name_zh"].strip()
                preparation = row["preparation"].strip()
                source_url = row["source_url"].strip()
                canonical_url = f"https://fdc.nal.usda.gov/food-details/{fdc_id}/nutrients"
                if not name or not preparation or source_url != canonical_url:
                    raise ValueError("source details")
                values = {nutrient: _quantity(row, column, 1000 if nutrient == "kcal" else 100)
                          for nutrient, column in _NUTRIENT_COLUMNS.items()}
                photo_aliases = [value.strip() for value in re.split(r"[|、]", row.get("aliases_zh") or "")
                                 if value.strip()]
            except (AttributeError, KeyError, TypeError, ValueError):
                raise ValueError(f"营养参考快照第 {reader.line_num} 行无效。") from None
            foods.append({
                "id": food_id,
                "name": name,
                # Keep the existing household-unit text parser stable. Photo matching has
                # a separate lookup, so e.g. 米饭 keeps its historic manual-text entry.
                "aliases": [name],
                "photoAliases": [*_EQUIVALENT_NAMES.get(fdc_id, ()), *photo_aliases],
                "source": {"kind": "nutrition-data", "name": _SOURCE_NAME,
                           "fdcId": fdc_id, "preparation": preparation, "url": source_url},
                **values,
            })
            seen_ids.add(food_id)
    if not foods:
        raise ValueError("营养参考快照为空。")
    return foods


def photo_reference_lookup(foods):
    lookup = {}
    for food in foods:
        for name in (food["name"], *food["photoAliases"]):
            key = photo_lookup_key(name)
            food_id = food["id"]
            lookup[key] = food_id if lookup.get(key, food_id) == food_id else None
    return lookup
