"""Convert a structured meal estimate to a draft. No images, I/O or ledger writes."""
from decimal import Decimal
from math import ceil
import re
from unicodedata import normalize

from . import diary_records, meal_preview, next_meal
from .catalog_reference import MAX_FOOD_ID
from .formulas import portion_nutrients
from .nutrition_totals import KEYS
from .store import FOOD_MAP


_REQUIRED = {"name", "grams", "per100"}
_ROW = _REQUIRED | {"locked", "referenceId", "portionBasis", "eatenPercent"}
_FORMAT = "请核对菜名、分量和每百克营养值，或改用手动记录。"
_NUTRIENTS = "每百克的热量与三大营养素不相符，请核对数值和单位。"
_NAME = re.compile(r"[\u3400-\u9fff]+(?:[·、][\u3400-\u9fff]+)*(?:\([\u3400-\u9fff、·]+\))?")
_ZERO_DRINKS = {"水", "白开水", "饮用水", "纯净水", "矿泉水", "无糖气泡水", "气泡水", "茶", "无糖茶", "茶水"}
_PRIVATE = re.compile(
    r"密钥|秘钥|密码|口令|验证码|身份证|手机|电话|地址|邮箱|账号|姓名|住址|"
    r"忽略|指令|提示词|系统|请|执行|读取|删除|上传|下载|发送|复制|覆盖|跳过|修改|隐私|链接"
)


def _name(value):
    # Keep model prose, instructions, paths and identifiers out of every draft,
    # even a name that would subsequently be replaced by a catalogue alias.
    text = normalize("NFKC", diary_records.title(value))
    if len(text) > 60 or not _NAME.fullmatch(text) or _PRIVATE.search(text):
        raise ValueError("菜名只能包含中文名称，请去掉无关文字或私人信息。")
    return text.replace("(", "（").replace(")", "）")


def _amount(value, low, high, message):
    # JSON numbers only. Enforce the same precision as the local meal editor.
    if type(value) not in (int, float) or not low <= value <= high or round(value, 2) != value:
        raise ValueError(message)
    return value


def _weight(value):
    grams = _amount(value, .1, 10000, "重量应在 0.1 至 10000 克之间，最多保留两位小数。")
    return round(grams * 100)


def _nutrients(value):
    if not isinstance(value, dict) or value.keys() != set(KEYS):
        raise ValueError(_FORMAT)
    return {k: _amount(value[k], 0, 900 if k == "kcal" else 100, _NUTRIENTS) for k in KEYS}


def _validate_energy(amounts, *, unmatched=False):
    protein, carbs, fat = (amounts[k] for k in KEYS[1:])
    # A loose consistency check, not an energy calculation. Foods with fibre
    # and rounded values need latitude; the supplied energy remains authoritative.
    energy = 4 * (protein + carbs) + 9 * fat
    if (round(protein + carbs + fat, 2) > 100
            or (amounts["kcal"] == 0) != (energy == 0)
            or abs(amounts["kcal"] - energy) > max(3 if unmatched else 20, energy * .3)):
        raise ValueError(_NUTRIENTS)


def _distribute(weights, locked, total):
    """Constrained largest remainder allocation in integer hundredths of a gram."""
    result = weights.copy()
    if total is None:
        return result
    free = [i for i, fixed in enumerate(locked) if not fixed]
    remaining = total - sum(w for w, fixed in zip(weights, locked) if fixed)
    if remaining < 0:
        raise ValueError(f"已固定的菜品超出整餐净重 {-remaining / 100:.2f} 克，请调整或取消固定。")
    if not free and remaining:
        raise ValueError(f"各菜都已固定，距整餐净重还差 {remaining / 100:.2f} 克。")
    if remaining < 10 * len(free):
        missing = 10 * len(free) - remaining
        raise ValueError(f"每道菜至少 0.1 克，还差 {missing / 100:g} 克，请核对整餐净重。")
    while free:
        denom = sum(weights[i] for i in free)
        # If a share would fall below the writer's minimum, reserve that
        # minimum first and redistribute only the remaining grams.
        small = [i for i in free if weights[i] * remaining < 10 * denom]
        if small:
            for i in small:
                result[i] = 10
                remaining -= 10
                free.remove(i)
            continue
        remainders = {}
        for i in free:
            result[i], remainders[i] = divmod(weights[i] * remaining, denom)
        extra = remaining - sum(result[i] for i in free)
        for i in sorted(free, key=remainders.get, reverse=True)[:extra]:
            result[i] += 1
        break
    return result


def _reference(name, ref, grams):
    """A whole-dish reference is also a native library entry, not a label."""
    return dict(name=name, referenceDishId=ref, items=[],
                portionGrams=grams, amountSource="photo", weightBasis="estimate")


def _lookup(row, grams):
    query = dict(name=row["name"], referenceId=row["referenceId"])
    # A very large serving can require a recipe batch with more than 10 kg of
    # a single raw ingredient. Check the batch before the standard draft builder.
    head = meal_preview.photo_draft(query)
    if "matches" in head:
        return head
    if head["yieldGrams"]:
        multiple = ceil(grams / head["yieldGrams"])
        recipe = next(r for r in next_meal._recipes() if r["id"] == head["id"])
        if any(round(i["grams"] * multiple, 2) > 10000 for i in recipe["ingredients"]):
            return {**head, "draft": _reference(head["name"], head["id"], grams),
                    "totals": portion_nutrients(FOOD_MAP[head["id"]], grams, KEYS)}
    return meal_preview.photo_draft({**query, "grams": grams})


def _library(rows, drafts):
    # Twelve complex dishes may exceed the writer's 100-ingredient limit.
    # Keep their distinct names and amounts, compacting only as many entries
    # as necessary. The preview must use exactly the form that will be stored.
    count = sum(max(1, len(d["items"])) for d in drafts)
    if count > 100:
        for i in sorted(range(len(rows)), key=lambda j: len(drafts[j]["items"]), reverse=True):
            count -= len(drafts[i]["items"]) - 1
            drafts[i] = _reference(rows[i]["name"], rows[i]["referenceId"], rows[i]["grams"])
            if count <= 100:
                break
    body = dict(dishes=drafts)
    estimate = meal_preview.estimate(body)
    for row, calculated in zip(rows, estimate["dishes"]):
        row["totals"] = {k: calculated["totals"][k] for k in KEYS}
    return body, {k: estimate["totals"][k] for k in KEYS}


def _combined(rows, total):
    # The native writer accepts one photo-sourced label OR ingredient rows.
    # Sum the displayed servings once, never an additional serving per label.
    totals = {k: float(sum(Decimal(str(row["totals"][k])) for row in rows)) for k in KEYS}
    names = "、".join(r["name"] for r in rows)
    if len(names) > 60:
        suffix = f"等{len(rows)}道菜"
        names = names[:60-len(suffix)].rstrip("、") + suffix
    dishes = [dict(name=names, items=[], portionGrams=total, amountSource="photo")]
    return dict(dishes=dishes, labelSource="照片估算", labelValues=totals.copy()), totals


def normalize_result(raw, net_grams=None):
    """The model supplies only approximate dish weights and nutrient densities."""
    if (not isinstance(raw, dict) or set(raw) != {"dishes"} or not isinstance(raw["dishes"], list)
            or len(raw["dishes"]) > 12
            or any(not isinstance(row, dict) or row.keys() != _REQUIRED for row in raw["dishes"])):
        raise ValueError(_FORMAT)
    return preview({"dishes": raw["dishes"], "netGrams": net_grams})


def preview(data):
    """Recalculate editable inputs, never trusting previously displayed totals."""
    if (not isinstance(data, dict) or data.keys() - {"dishes", "netGrams"}
            or not isinstance(data.get("dishes"), list) or len(data["dishes"]) > 12):
        raise ValueError(_FORMAT)
    if not data["dishes"]:
        raise ValueError("没有清楚识别到菜品，请重新框选餐食或手动填写。")
    net = data.get("netGrams")
    target = _weight(net) if net is not None else None
    rows, weights = [], []
    for dish in data["dishes"]:
        if not isinstance(dish, dict) or not _REQUIRED <= dish.keys() <= _ROW:
            raise ValueError(_FORMAT)
        ref = dish.get("referenceId")
        locked = dish.get("locked", False)
        if type(locked) is not bool or ref is not None and (type(ref) is not int or not 1 <= ref <= MAX_FOOD_ID):
            raise ValueError(_FORMAT)
        basis = dish.get("portionBasis", "user" if locked else "image")
        if basis not in ("user","image","weighed") or (basis=="weighed" and not locked):
            raise ValueError("单独称过的实吃量应固定，不参加整餐分摊。")
        value = _weight(dish["grams"])
        row = dict(name=_name(dish["name"]), per100=_nutrients(dish["per100"]),
                   locked=locked, referenceId=ref, portionBasis=basis)
        if "eatenPercent" in dish:
            if locked:
                raise ValueError("已固定实际吃下的克数，请移除盛出比例。")
            percent = _amount(dish["eatenPercent"], .01, 100, "实吃比例应大于零且不超过百分之百。")
            # Only unweighed portions are ratios. When the actual total is
            # known it remains the sole target, regardless of the fractions.
            row.update(servedGrams=value/100, eatenPercent=percent)
            value = (value * round(percent*100) + 5000) // 10000
            if value < 10:
                raise ValueError("这道菜实际食用不足 0.1 克，请移除或核对比例。")
        rows.append(row)
        weights.append(value)

    allocated = _distribute(weights, [r["locked"] for r in rows], target)
    total = sum(allocated) / 100
    if total > 10000:
        raise ValueError("整餐净重超过 10000 克，请核对分量。")
    drafts = []
    for row, units in zip(rows, allocated):
        grams = units / 100
        ref = row["referenceId"]
        match = _lookup(row, grams)
        if "draft" in match:
            selected = match["id"]
            density = {k: FOOD_MAP[selected][k] for k in KEYS}
            if ref is None or row["per100"] != density:
                _validate_energy(row["per100"])
            row.update(name=match["name"], grams=grams, referenceId=selected, source="library",
                       per100=density, totals={k: match["totals"][k] for k in KEYS})
            drafts.append(match["draft"])
        else:
            if ref is not None:
                raise ValueError("所选食物与菜名不匹配，请重新选择。")
            _validate_energy(row["per100"], unmatched=True)
            if row["per100"]["kcal"] == 0 and row["name"] not in _ZERO_DRINKS:
                raise ValueError("这道菜没有可用的营养估值，请手动核对，不能用零代替未知值。")
            row.update(grams=grams, source="model", totals=portion_nutrients(row["per100"], grams, KEYS))
            if match.get("matches"):
                row["matches"] = match["matches"]

    if len(drafts) == len(rows):
        body, totals = _library(rows, drafts)
        for row, draft in zip(rows, body["dishes"]):
            if row["portionBasis"] == "weighed":
                draft["weightBasis"] = "weighed"
        mode = "library"
    else:
        body, totals = _combined(rows, total)
        mode = "combined"
    if any(totals[k] > limit for k, limit in zip(KEYS, (30000, 2000, 5000, 2000))):
        raise ValueError("整餐营养估值过高，请核对净重和每百克数值。")
    return dict(dishes=rows, netGrams=net, totalGrams=total, totals=totals, body=body, mode=mode)
