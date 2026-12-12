"""本地确定性算法。能量以千卡计，重量以千克计，食物分量以克计。"""
import math
import re
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache

NUTRIENTS = ("kcal", "protein", "carbs", "fat", "fiber")


def number(value, label, low, high, integer=False):
    if isinstance(value, bool):
        raise ValueError(label + "需要填写数字。")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(label + "需要填写数字。") from None
    if not math.isfinite(v) or not low <= v <= high or integer and not v.is_integer():
        unit = "的整数" if integer else "的数值"
        raise ValueError(f"{label}应为 {low:g} 至 {high:g} 之间{unit}。")
    return int(v) if integer else round(v, 2)


@lru_cache(maxsize=8192)
def _decimal(value):
    return Decimal(str(value))


def _hundredths(value):
    return float(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def meal_totals(items, foods):
    """Add unrounded contributions. Never infer label energy from macros."""
    rows = [(foods[i["foodId"]], Decimal(str(i["grams"])) / 100) for i in items]
    return {k: _hundredths(sum((_decimal(food[k]) * scale for food, scale in rows), Decimal(0)))
            for k in NUTRIENTS}


def portion_nutrients(food, grams, keys=NUTRIENTS):
    scale = Decimal(str(grams)) / 100
    return {key: _hundredths(_decimal(food[key]) * scale) for key in keys}


def divided_recipe(items, portion, cooked):
    """Apportion the whole recipe by its measured edible cooked weight."""
    share = Decimal(str(portion)) / Decimal(str(cooked))
    return [(fid, float((Decimal(str(grams)) * share).quantize(Decimal(".00000001"), rounding=ROUND_HALF_UP)))
            for fid, grams in items]


def ingredient_ratio_total(ingredients):
    # Validated proportions use hundredths of a percent.
    return sum(round(i["ratio"] * 100) for i in ingredients if i["ratio"] is not None)


def ingredient_weights(ingredients, portion):
    """保持未估分量的食材行，并用整份重量乘比例计算每项克数。"""
    rows = []
    for ingredient in ingredients:
        ratio = ingredient["ratio"]
        grams = round(portion * ratio / 100, 6) if portion is not None and ratio is not None else None
        rows.append({**ingredient, "grams": grams})
    return rows


def training_stats(weight, sets, reps, done):
    # Epley: 仅显示已完成、外部负重、1–10 次的力量动作估算。
    estimate = weight if reps == 1 else weight * (1 + reps / 30)
    return (round(weight * sets * reps, 2) if done else 0,
            round(estimate, 1) if done and weight > 0 and 1 <= reps <= 10 else None)


def parse_meal(text, entries):
    # 用餐描述中既常见“两个鸡蛋”，也常见“米饭一百五十克”。
    digits = dict(zip("零一二三四五六七八九两", (0,1,2,3,4,5,6,7,8,9,2)))
    def translate(m):
        s=m.group()
        if s == "半":
            return "0.5"
        if not any(c in "十百千" for c in s):
            return "".join(str(digits[c]) for c in s)
        total, n = 0, 0
        for c in s:
            if c in digits:
                n=digits[c]
            else:
                total+=(n or 1)*{"十":10,"百":100,"千":1000}[c]
                n=0
        return str(total+n)
    text = re.sub(r"(?:半|[零一二三四五六七八九两十][零一二三四五六七八九两十百千]*?)(?=\s*(?:千克|公斤|克|斤|两|毫升|个|根|碗|杯|片))", translate, text)
    aliases = {a: f for f in entries for a in f["aliases"]}
    words = "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True))
    amount = r"(\d+(?:\.\d+)?)\s*(千克|公斤|克|斤|两|毫升|个|根|碗|杯|片)"
    match = re.compile(rf"(?:(?P<before>{amount})\s*(?P<f1>{words})|(?P<f2>{words})\s*(?P<after>{amount})?)")
    portions = {3:{"个":50},7:{"根":100},1:{"碗":150},10:{"碗":180},4:{"杯":250},17:{"杯":250},13:{"片":30},12:{"个":160},16:{"根":120}}
    items, approximate = [], False
    end = 0
    leftover = []
    for m in match.finditer(text):
        leftover.append(text[end:m.start()])
        end = m.end()
        f = aliases[m["f1"] or m["f2"]]
        raw = m["before"] or m["after"]
        if raw:
            qty, unit = re.fullmatch(amount, raw).groups()
            factor = {"克":1, "千克":1000, "公斤":1000, "斤":500, "两":50}.get(unit)
            if unit == "毫升" and f["id"] in (4,17,18):
                factor, approximate = 1, True
            if factor is None:
                factor = portions.get(f["id"], {}).get(unit)
                if factor is None:
                    leftover.append(m.group())
                    continue
                approximate = True
            grams = number(float(qty)*factor, "食物重量", 0.1, 10000)
        else:
            grams, approximate = 100, True
        items.append({"foodId":f["id"], "name":f["name"], "grams":grams})
    leftover.append(text[end:])
    msg = "请核对食材和重量后保存。"
    if not items:
        msg = "未找到可匹配的食材，请从食物库选择并填写重量。"
    elif approximate:
        msg = "未称重的分量仅为估算，请核对并修改克数。"
    if items and re.search(r"[\u4e00-\u9fff]", re.sub(r"早餐|午餐|晚餐|加餐|吃了|吃|还有|以及|和|与|加|配|今天|我", "", "".join(leftover))):
        msg += " 部分内容未匹配，请手动补充。"
    return {"items":items,"message":msg}
