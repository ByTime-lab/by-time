"""Evidence summaries and ingredient-level comparisons for meal previews."""

from functools import lru_cache
import json
from pathlib import Path


DISCLAIMER = (
    "本资料用于营养科普与菜品比较，不构成正式的个体化饮食或医疗建议。"
    "证据等级按具体研究结局评估。选择模式不会改变你的能量或营养目标。"
)

FOCUS_LABELS = {
    "veg": "蔬菜",
    "fruit": "水果",
    "whole_grain": "全谷物",
    "legume": "豆类",
    "nuts": "坚果",
    "fish": "鱼类",
    "unsaturated_oil": "植物油",
    "plant_only": "参考配方仅匹配植物性配料",
}

# Names come from the reviewed recipe snapshot, which pins the actual ingredients.
# Match complete reference names so a sauce or seasoned mixed food cannot inherit a tag.
FOCUS_FOODS = {
    "veg": frozenset(
        "水煮西兰花 熟红番茄 生青甜椒 水煮胡萝卜 水煮白萝卜 水煮竹笋 熟香菇 生芹菜 带皮黄瓜 "
        "水煮苦瓜 水煮小白菜 生绿叶生菜 水煮菠菜 水煮卷心菜 水煮大白菜 生大白菜 生海带 水煮绿豆芽 "
        "水煮茄子 水煮四季豆 水煮莲藕 水煮花椰菜 水煮南瓜 生紫菜 水煮冬瓜".split()
    ),
    "fruit": frozenset({"生菠萝"}),
    "whole_grain": frozenset({"熟小米", "水煮甜玉米粒"}),
    "legume": frozenset(
        "嫩豆腐（盐卤与石膏点制） 硬豆腐（硫酸钙点制） 油炸豆腐 水煮青豌豆 水煮红小豆 水煮绿豆 干烘花生仁".split()
    ),
    "nuts": frozenset(),
    "fish": frozenset("干热熟海鲈鱼 干热熟鲤鱼 熟罗非鱼 干热熟大西洋鳕鱼".split()),
    "unsaturated_oil": frozenset("菜籽油 大豆油 花生油 芝麻油".split()),
}
PLANT_RECIPE_FOODS = frozenset().union(
    *(foods for tag, foods in FOCUS_FOODS.items() if tag != "fish"),
    "白砂糖 生姜 生小葱 水煮土豆肉 生洋葱 生大蒜 玉米淀粉 黑胡椒 生香菜 生红辣椒 白醋（蒸馏醋） "
    "食盐 孜然籽 生青辣椒 无味瓶装水 中筋小麦面粉 干云耳 熟全粒芝麻 鲜罗勒 白胡椒 熟长粒白米饭 "
    "纯芝麻酱 熟米粉 干绿豆粉丝 活性干酵母 熟糯米饭".split(),
)


@lru_cache(maxsize=1)
def _patterns():
    path = Path(__file__).resolve().parents[1] / "data" / "diet_patterns.json"
    return {pattern["id"]: pattern for pattern in json.loads(path.read_text(encoding="utf-8"))}


def library():
    return {"disclaimer": DISCLAIMER, "patterns": list(_patterns().values())}


def select(identifier):
    if not identifier:
        return None
    pattern = _patterns().get(identifier)
    if pattern is None:
        raise ValueError("请选择资料库中的饮食模式。")
    return pattern


def recipe_focus(pattern, dish):
    """Return matched features, or an empty list when the recipe cannot be compared."""
    ingredients = dish["ingredients"]
    names = {ingredient["name"] for ingredient in ingredients}
    tags = pattern["focus_tags"]
    if "plant_only" in tags and not names <= PLANT_RECIPE_FOODS:
        return []

    total = sum(ingredient["grams"] for ingredient in ingredients)
    matches = [
        tag for tag in tags if tag in FOCUS_FOODS and tag != "unsaturated_oil"
        and sum(ingredient["grams"] for ingredient in ingredients
                if ingredient["name"] in FOCUS_FOODS[tag]) >= total * .15
    ]
    if not matches:
        return []
    # A teaspoon of oil is a useful detail but cannot qualify an otherwise unmatched dish.
    if "unsaturated_oil" in tags and names & FOCUS_FOODS["unsaturated_oil"]:
        matches.append("unsaturated_oil")
    if "plant_only" in tags:
        matches.append("plant_only")
    return [FOCUS_LABELS[tag] for tag in matches]
