"""Local intent checks and set addressing. A model cannot create consent or an actual set."""
from copy import deepcopy
from datetime import date, timedelta
import re
from unicodedata import normalize
from uuid import uuid4

from . import next_training, training_sheet as sheet, workout_import
from .formulas import number
from .store import prepare_workout

NUM = r"\d{1,4}(?:\.\d{1,2})?"
INDEX = r"[\d一二三四五六七八九十两]{1,3}"
CONFIRM = re.compile(r"^(?:好[的啊]?[,，]?)?(?:就|那就)?(?:按这[一]?版(?:改|执行|来|保存)?|用这版|确认(?:修改|采用|保存|应用)?|采用(?:计划|这版)?|应用修改|可以了|就这样|保存这版)(?:[,。! ]*(?:给我|再给我|要|直接)?(?:纯文字|文字版|可复制的?|复制版|导出|直接复制))?[。! ]*$")
COPY = re.compile(r"复制|文字版|纯文字|导出|可粘贴|txt", re.I)
DISCUSS = re.compile(r"如果|假如|假设|要是|会不会|怎么样|怎么办|要不要|为什么|为何|怎么|为啥|能不能|是不是|是否|也许|可能会|原来想|打算|想知道|想问|考虑|原因|(?:呢|吗|么)[?。!]*$|[?？]|只(?:问|讨论|看看|聊)|先别改|先不改")
NEGATE = re.compile(r"(?:不要|别|没说|没有说|不是要|不是让|不用|禁止|暂不|不必|先不)[^,。;!]{0,12}(?:改|加|降|减|调|动|删|换|升|去掉|记|录入|补记)|不(?:更改|变动|调整|改|加|减|升|降|记)|保持(?:原样|不变)|取消修改")
STOP = re.compile(r"疼|痛|不适|受伤|停练|停止训练|先停|不练了|结束训练|不舒服")
UPDATE = re.compile(r"(?:改|调|升|加|降|减|提|换|增|减轻|上|下调|提高|增加|降低|设置)(?:为|成|至|到)|(?:再)?(?:加|减|升|降)(?:重)?(?:一点|一些|\d)|不做|去掉|移除|取消|删掉?|换成|换为|不要做|不想做|不用做|修改|只改|只做|改成")
WEIGHT = re.compile(rf"(?P<verb>提高|增加|降低|调高|调低|下调|上调|改|升|降|加|减|用|换|调|提|设|[拉推上](?=到|至))(?P<to>到|至|为|成)?(?P<n>{NUM})(?![\d.]|次|组|分|秒|小时|下|%|级|轮|米|磅|lb)")
ORDINAL = re.compile(rf"第({INDEX})组")
REMOVE = re.compile(r"不做|不想做|不要做|不用做|去掉|删掉?|移除|取消|跳过|不练")
RECORD = re.compile(r"帮我记|记下|记上|记录(?:一下|这|刚|到|本)|记入|记一[下笔]|补记|录入")
FEEL_GOOD = re.compile(r"(?:没(?:有)?(?:什么|明显|感觉|觉得|太)?|不(?:怎么|太|觉得|算)?|毫无|无)(?:明显)?(?:疲惫感?|疲劳感?|累|疲乏)|精力充沛|状态(?:很好|不错)")
FEEL_BAD = re.compile(r"(?:有点|很|挺|非常|特别|太|感觉|今天|有些)(?:疲惫|疲劳|累)|累了|^累[。!]*$")
ASK = "今天整体累不累？腰背或腿有没有影响硬拉的不适？"
ASK_FIRST = re.compile(r"(?:以后|今后|每次|下次).*?先(?:问|确认|了解).*?(?:疲劳|累|疲惫)")
OTHER_DAY = re.compile(r"昨天|昨日|前天|明天|后天|上周|下周|上次|上回")
ALTERNATIVES = re.compile(r"\d(?:kg|千克|公斤)?(?:[~–—/至到-]|或(?:者)?|还是)\d")


class Clarify(ValueError):
    """A read-only follow-up. Clients retain the previous draft."""


def clean(raw):
    text = re.sub(r"\s+", "", normalize("NFKC", raw)).lower()
    return re.sub(r"热真|热生|热申|热声", "热身", text)


def ordinal(s):
    try:
        return int(next_training._text_number(s))
    except (KeyError, ValueError):
        raise Clarify("请用数字写明组号或版本号。") from None


def viewing(text):
    return bool(re.search(r"今天练什么|练啥|计划.*是什么|看看.*计划|回到.*计划|今天.*安排.*什么", text))


def history_lookup(text):
    return bool(re.search(r"上次|之前|历史|最近", text) and not (
        planning_request(text) or re.search(r"参考|照着|沿用|计划|再来|如果|为什么|分析|如何|怎么|建议|讨论|相比|对比", text)))


def exercise_mentions(text, catalog):
    by_name = {clean(e["name"]): e["id"] for e in catalog.values()}
    aliases = {clean(a): by_name[clean(n)] for a, n in workout_import.ALIASES.items() if clean(n) in by_name}
    names = {**aliases, "下拉": 44, "大剪刀": 44, "pallof": 86, **by_name}
    expr = "|".join(re.escape(k) for k in sorted(names, key=len, reverse=True))
    return [(names[m.group()], m.start(), m.group()) for m in re.finditer(expr, text)]


def feedback(text):
    # Corrections are common in spoken Chinese. Ignore past-day clauses and
    # use only the last unambiguous statement about this training day.
    for clause in reversed(re.split(r"[,。!;]|其实|更正",text)):
        if re.search(r"昨天|之前|上次|明天|上周|是不是|如果|假如",clause):
            continue
        if FEEL_GOOD.search(clause) and not re.search(r"不是不累|不是没",clause):
            return "今天没有明显疲惫感"
        if FEEL_BAD.search(clause):
            return "今天有疲惫感"
        level = re.search(r"(?:疲劳(?:程度)?|疲惫)(?:是|打)?(10|[1-9])(?:分|级)?(?!\d)", clause)
        if level:
            return "今天自述疲劳 " + level[1] + " 分"
    return ""


def planning_request(text):
    return bool(UPDATE.search(text) or RECORD.search(text) or WEIGHT.search(text) or
                re.search(r"安排|给我排|生成|帮我练|做计划|分钟|调整",text))


def needs_feedback(ctx, text):
    return (ctx.day==ctx.today and ctx.ask_first and not ctx.feedback and ctx.rating is None
            and not feedback(text) and bool(re.search(
                r"根据疲劳|按疲劳|恢复情况|昨天练得|看状态|根据昨天|考虑昨天|按.*状态|依据.*负荷|结合.*疲劳|因.*疲劳", text)))


def question(ctx, items):
    if ctx.feedback or ctx.rating is not None or ctx.state.get("asked") or not ctx.ask_first:
        return ""
    ctx.state["asked"] = True
    return ASK if any(r["exerciseId"] == 5 for r in items) else "今天整体累不累？有没有影响训练的不适？"


def can_modify(text):
    return not (DISCUSS.search(text) or NEGATE.search(text) or STOP.search(text)
                or re.search(r"(?:说的|指的|改的)是昨天|^昨天|明天|后天|上周|下周|以后都|长期|每次都", text))


def lookup(items, key):
    return next((x for x in items if x["key"] == key), None)


def edit(item, change, catalog, source="指定"):
    from .store import TRAIN_NUMS
    allowed = {"weight", "reps", "rest", "effort", "effortMax", "durationSeconds",
               "exerciseId", "variant", "phase", "setRole", "ceiling", "pause", "perSide"}
    if (item.get("done") or not isinstance(change, dict) or not change
            or change.keys() - allowed):
        raise ValueError("只能编辑未执行组的处方。")
    target = deepcopy(item)
    limits = target.get("targets", {}).copy()
    tech = target.get("technique", {}).copy()
    if "exerciseId" in change and change["exerciseId"] != item["exerciseId"]:
        eid = change["exerciseId"]
        if type(eid) is not int or eid not in catalog:
            raise ValueError("请在当前档案的动作库中选择。")
        if item["measure"] != "reps":
            raise ValueError("更换计量方式请在日历中核对。")
        target.update(exerciseId=eid, weight=0, weightUnknown=catalog[eid]["equipment"] != "徒手")
        for k in ("perSide", "side", "setRole"):
            target.pop(k, None)
        limits, tech = {}, {}
    for field in ("weight", "reps", "rest", "durationSeconds"):
        if field not in change:
            continue
        value = change[field]
        if type(value) not in (int, float):
            raise ValueError("重量、次数和休息请填写数字。")
        if field in ("reps", "durationSeconds") and target["measure"] != (
                "reps" if field == "reps" else "seconds"):
            raise ValueError("请核对这组的计量方式。")
        target[field] = number(value, *TRAIN_NUMS.get(field, ("计时", .01, 86400)))
        limits.pop(field, None)
        if field == "weight":
            target.pop("weightUnknown", None)
    if "effort" in change:
        limits.pop("effort", None)
        if change["effort"] is not None:
            limits["effort"] = [change["effort"]]
            if change.get("effortMax") is not None:
                limits["effort"].append(change["effortMax"])
        tech.pop("ceiling", None)
    elif "effortMax" in change:
        raise ValueError("请提供完整的目标强度。")
    if "phase" in change:
        target["phase"] = change["phase"]
        if target["phase"] != "work":
            target.pop("setRole", None)
    if "setRole" in change:
        if change["setRole"] is None:
            target.pop("setRole", None)
        else:
            target["setRole"] = change["setRole"]
    if "perSide" in change:
        target["perSide"] = change["perSide"]
    if ("variant" in change and "weight" not in change and
            (change["variant"] == "hammer") != (tech.get("variant") == "hammer")):
        target.update(weight=0, weightUnknown=True)
        limits.pop("weight", None)
    for flag in ("variant", "pause", "ceiling"):
        if flag in change:
            if change[flag] is None:
                tech.pop(flag, None)
                if flag == "variant":
                    tech.pop("pause", None)
            else:
                tech[flag] = change[flag]
    if tech.get("ceiling") and len(limits.get("effort", [])) != 1:
        raise ValueError("强度上限只能填一个数值。")
    for k, v in (("technique", tech), ("targets", limits)):
        if v:
            target[k] = v
        else:
            target.pop(k, None)
    checked = prepare_workout(dict(sheet.fields(target), sets=1), catalog=catalog)
    if checked.get("setRole") != target.get("setRole"):
        raise ValueError("顶单和回退只属于正式组。")
    return {**target, "source": source}


def new_rows(catalog, eid, count, *, source="建议", **values):
    if type(eid) is not int or eid not in catalog or type(count) is not int or not 1 <= count <= 100:
        raise ValueError("请核对动作和组数。")
    row = prepare_workout(dict(exerciseId=eid, sets=1, **values), catalog=catalog)
    group = "n" + uuid4().hex[:16]
    return [dict(sheet.fields(row), key=f"{group}.{i+1}", done=False, block=group, source=source)
            for i in range(count)]


def manual(ctx, data):
    items = list(ctx.items)
    if data.get("action") == "add":
        values = data.get("fields")
        if not isinstance(values, dict) or values.keys() - {"exerciseId", "weight", "reps", "rest", "sets", "phase"}:
            raise ValueError("请核对新增的计划组。")
        attrs = dict(values)
        eid, count = attrs.pop("exerciseId", None), attrs.pop("sets", 1)
        return items + new_rows(ctx.catalog, eid, count, source="手动", **attrs)
    row = next((r for r in sheet.fold(items, ctx.catalog) if r["key"] == data.get("key")), None)
    if not row or row["done"]:
        raise ValueError("请选未做的组。")
    keys = row["keys"]
    index = data.get("index")
    if index is not None:
        if type(index) is not int or not 1 <= index <= len(keys):
            raise ValueError("请核对所选组号。")
        keys = [keys[index - 1]]
    if data["action"] == "remove":
        return [r for r in items if r["key"] not in keys]
    return [edit(r, data.get("fields"), ctx.catalog, "手动") if r["key"] in keys else r for r in items]


def ask_target(ctx, groups):
    options = []
    for g in groups:
        options.append(f'{g["name"]}{g["stage"]} {g["load"]} {g["dose"]}')
    if not options:
        return "没有定位到未做组。要改哪个动作、哪个阶段？"
    return "要改哪一项？" + "，还是".join(options[:3]) + "？"


def find_rows(ctx, items, text, *, record=False, eid=None):
    """Address a specific phase or row, never all occurrences of a name."""
    hits = exercise_mentions(text, ctx.catalog)
    eid = eid or (hits[0][0] if hits else None)
    phase = next((stage for stage, word in (
        ("warmup", r"热身"), ("top", r"顶[单组]|重单"), ("backoff", r"回[退落]"), ("work", r"正式|工作组"))
                  if re.search(word, text)), None)
    nth = ORDINAL.search(text)
    remaining = re.search(r"剩余|剩下|余下|余组|没做|未做", text)
    focused = ctx.state.get("focus", [])
    if not record and not eid and not phase and focused and ctx.state.get("changeBase", ctx.base) != ctx.base:
        raise Clarify("上次选中的训练已经变化。请重新指定动作和组号，好吗？")
    # Count completed slots when addressing an absolute ordinal. Never shift a
    # request for an already completed set to the next unfinished one.
    candidates = [w for w in items if (not eid or eid == w["exerciseId"])
                  and (record or not w["done"] or nth and not remaining)]
    if not eid and not phase and not record and focused:
        matched = [r for r in candidates if r["key"] in focused]
        if nth and matched:
            blocks = {(w["block"],w.get("setRole", w["phase"])) for w in matched}
            candidates = [w for w in candidates if (w["block"],w.get("setRole",w["phase"])) in blocks]
        elif matched:
            candidates = matched
        elif not nth:
            raise Clarify("刚才那组已经完成或有变化。现在要改哪一组？")
    if phase:
        candidates = [w for w in candidates if w.get("setRole", w["phase"]) == phase
                      or phase == "work" and w["phase"] == "work"]
    for tag, side in (("左侧", "left"), ("右侧", "right")):
        if tag in text:
            candidates = [r for r in candidates if r.get("side") == side]
    old = re.search(rf"(?:原来|原先|从|把|^)(?:的)?({NUM})(?:kg|公斤|千克)?(?:的|第|改|调|[，,]|组)", text)
    if old and not record:
        candidates = [r for r in candidates if r["weight"] == float(old[1]) and not r.get("weightUnknown")]
    if not phase and any(w["phase"] == "work" for w in candidates):
        candidates = [r for r in candidates if r["phase"] == "work"]
    groups = sheet.fold(candidates, ctx.catalog)
    if len(groups) > 1 and not phase:
        backoffs = [g for g in groups if g.get("setRole") == "backoff"]
        if len(backoffs) == 1 and all(g.get("setRole") in ("top", "backoff") for g in groups) and (
                "的组" in text or "多组" in text or "剩" in text or record):
            candidates = [w for w in candidates if w["key"] in backoffs[0]["keys"]]
            groups = backoffs
    if nth:
        n = ordinal(nth[1])
        scopes = {(w["block"], w["exerciseId"], w.get("setRole",w["phase"])) for w in candidates}
        if len(scopes) != 1 or not 1 <= n <= len(candidates):
            raise Clarify(ask_target(ctx, groups))
        if not record and candidates[n-1]["done"]:
            raise Clarify("这组已经练过，已保留实绩。要改剩余的哪一组？")
        return [candidates[n-1]]
    if len(groups) != 1:
        if not record and len(groups)>1:
            ctx.state["options"] = [group["keys"] for group in groups[:3]]
        raise Clarify(ask_target(ctx, groups))
    return candidates


def follow_up(ctx, text):
    """Resume one pending, version-scoped question. Never infer a new dose."""
    state = ctx.state
    pending = state.pop("pendingEdit", None)
    if not pending or pending["base"] != ctx.base or pending["edition"] != state.get("edition"):
        return text
    if pending.get("weight"):
        which = re.fullmatch(rf"(?:是|指的是|改|就)?第?({INDEX})(?:个|项|行)[。!]*", text)
        target = re.fullmatch(r"(?:指的是|是|就|改|只改|我说的是)?(顶单|顶组|回退组?|热身组?|工作组|正式组)[。!]*",text)
        opts = pending["options"]
        if which and 1 <= ordinal(which[1]) <= len(opts):
            state["focus"] = opts[ordinal(which[1])-1]
            return pending["weight"]
        if target:
            return pending["exercise"] + target[1] + pending["weight"]
    elif re.fullmatch(rf"{NUM}(?:kg|公斤|千克)?[。!]*", text):
        return "改到" + text
    return text


def ask_dose(ctx, text):
    selection = find_rows(ctx, ctx.items, text)
    ctx.state["focus"] = [r["key"] for r in selection]
    ctx.state["changeBase"] = ctx.base
    ctx.state["pendingEdit"] = dict(base=ctx.base, edition=ctx.state.get("edition"))
    row = selection[0]
    weight = "负重待填" if row.get("weightUnknown") else f'{row["weight"]:g}kg'
    return f'这组是{sheet.display(row,ctx.catalog)}，原来{weight}。要改到多少公斤？'


_ARROW = re.compile(r"(?:-+>|→|⇒|➡\ufe0f?)")
_LOAD_STEP = re.compile(rf"(?P<weight>{NUM})(?:(?:kg|千克|公斤)(?P<sets>\d{{1,3}})?)?[×x*](?P<reps>\d{{1,3}})(?:次)?")


def sequence_request(text):
    """Explicit prescription lists are local edits, not a new model suggestion."""
    return bool(_ARROW.search(text) and re.search(r"[×x*]\d", text)
                and re.search(r"调整|修改|换成|改为|改成|改到|改下|改一下|改(?=[\u4e00-\u9fff])|照着改|这样改|按这个改", text)
                and can_modify(text) and not RECORD.search(text))


def change_sequence(ctx, text, items):
    """Match complete warm-up ladders and an optional single. Never guess rows."""
    steps = _ARROW.split(text.rstrip("。!"))
    start = re.search(r"\d", steps[0])
    if not start:
        raise Clarify("请写明动作，再用箭头依次列出每档重量和次数。原计划未变。")
    intro = steps[0][:start.start()]
    steps[0] = steps[0][start.start():]
    hits = exercise_mentions(intro, ctx.catalog)
    if len(hits) != 1:
        raise Clarify("请只指定一个动作，例如「调整硬拉」后换行写每档重量和次数。原计划未变。")
    eid, offset, name = hits[0]
    residual = intro[:offset]+intro[offset+len(name):]
    if not re.fullmatch(r"(?:请|帮我|麻烦|根据|按照?|照着?|这个|这组|下面|以下|这样|来|对应|重新|把|今天|今日|的|"
                        r"调整|修改|换成|改为|改成|改到|改下|改一下|改|为|成|热身|和|及|顶单|计划|重量|训练|[,:。!])*",residual):
        raise Clarify("这段还包含其他要求。请把一个动作的热身和单次单独列出，原计划未变。")
    parsed = [_LOAD_STEP.fullmatch(step) for step in steps]
    if not all(parsed):
        raise Clarify("有一档没读清。每档写「公斤数×次数」或「公斤数kg 组数×次数」，用箭头分隔，原计划未变。")
    rows = [row for row in sheet.fold(items,ctx.catalog) if row["exerciseId"] == eid]
    warmups = sum(row["phase"] == "warmup" for row in rows)
    single = (warmups < len(rows) and rows[warmups]["phase"] == "work"
              and rows[warmups].get("setRole") != "backoff"
              and rows[warmups]["sets"] == rows[warmups].get("reps") == 1)
    has_single = len(parsed) == warmups+1 and single
    if (not warmups or any(r["phase"] != "warmup" for r in rows[:warmups])
            or not (has_single or len(parsed)==warmups)
            or ("顶单" in intro and not has_single)
            or ("热身" in intro and "顶单" not in intro and has_single)):
        raise Clarify("档数与当前训练单不符。请列出全部热身，可在最后加一档正式单次。原计划未变。")
    changes = {}
    for i, (row, step) in enumerate(zip(rows,parsed)):
        weight, reps, sets = float(step["weight"]), int(step["reps"]), int(step["sets"] or 1)
        if (sets != row["sets"] or row["measure"] != "reps" or not 0 < weight <= 1200
                or not 1 <= reps <= 500 or i == warmups and reps != 1):
            raise Clarify(f"第 {i+1} 档组次或重量不匹配，请核对原训练单。整批未修改。")
        fields = {k:v for k,v in (("weight",weight),("reps",reps))
                  if row.get(k)!=v or k in row.get("targets",{}) or k=="weight" and row.get("weightUnknown")}
        if fields and row.get("done"):
            raise Clarify(f"第 {i+1} 档已有实绩。请保留已做组的原值，整批未修改。")
        if fields:
            changes.update({key:fields for key in row["keys"]})
    if not changes:
        raise Clarify("这些档位与当前训练单一致，没有改动。")
    proposed = [edit(item,changes[item["key"]],ctx.catalog) if item["key"] in changes else item
                for item in items]
    ctx.state["focus"] = list(changes)
    return proposed


def change_weight(ctx, text, items, *, suggestion=None):
    """One or more explicit local operations, followed by optional warm-up proposals."""
    parts = [x for x in re.split(r"[,。!;、]|然后|并且", text) if x]
    if WEIGHT.search(text) and ALTERNATIVES.search(text):
        raise Clarify("这里有多个数值。哪一组要用多少公斤？")
    changes, removals = {}, set()
    selected, use_draft, reason = [], False, ""
    coupled = "热身" in text and re.search(r"对应|跟着|一起|相应|热身也|也(?:改|加|调).*热身", text)
    work_targets = []
    unresolved = []
    for part in parts:
        hits = exercise_mentions(part, ctx.catalog)
        if not hits:
            if REMOVE.search(part):
                unresolved.append(part)
            continue
        if REMOVE.search(part) or ("昨天" in part and re.search(r"做过|做了|练过|练了", part)
                                   and ("修改" in text or UPDATE.search(text))):
            if len(hits)>1 and not re.search(r"都不做|全部移除|都去掉",part):
                raise Clarify("这句提到多个动作，要去掉哪一个？")
            for eid, _, _ in hits:
                matches = [r for r in items if not r["done"] and r["exerciseId"] == eid]
                if not matches:
                    raise Clarify("这项不在当天未做组里，昨天的实绩会保留。要改哪个动作？")
                if re.search(r"热身|正式|顶单|回退|第.+组", part):
                    matches = find_rows(ctx, items, part, eid=eid)
                removals.update(r["key"] for r in matches)
    scope = ""
    for part in parts:
        if REMOVE.search(part) or "昨天" in part:
            scope = ""
            continue
        matches = list(WEIGHT.finditer(part))
        if re.search(r"休息|间歇|次数|rpe|强度|秒|分钟|小时|每组|\d次|(?<!第)\d组|磅|lb", part) and (
                matches or UPDATE.search(part) or re.search(r"多歇|少歇|换|减|多做|少做|延长|缩短",part)):
            unresolved.append(part)
            continue
        if len(matches) > 1:
            raise Clarify("请把各档单独写清楚，例如「热身从原重改到新重」。")
        vague = re.search(r"(?:再)?(加|减|升|降)(?:重)?(?:一点|一些)", part)
        if not matches and not vague:
            if re.search(r"改一下|改改|也改|也调|加重|减重|提高|降低|上调|下调|增加|减少|调一下", part) and not (
                    coupled and "热身" in part):
                unresolved.append(part)
            if ORDINAL.search(part) or exercise_mentions(part, ctx.catalog) or re.search(r"热身|回退|顶单", part):
                scope = part
            continue
        match = matches[0] if matches else vague
        expr = scope + part
        if len({eid for eid,_,_ in exercise_mentions(expr,ctx.catalog)})>1:
            raise Clarify("这句提到几个动作，要分别改成多少公斤？请把各项分开写。")
        ctx.state.pop("options", None)
        try:
            selection = find_rows(ctx, items, expr)
        except Clarify:
            options = ctx.state.pop("options", None)
            if options and matches and len(parts)==1 and not removals:
                target = exercise_mentions(expr,ctx.catalog)
                if target:
                    ctx.state["pendingEdit"] = dict(base=ctx.base, edition=ctx.state.get("edition"),
                        options=options, weight=match[0], exercise=target[0][2])
            raise
        scope = ""
        selected = [r["key"] for r in selection]
        if selection[0]["phase"] == "work":
            work_targets.append(selection[0])
        for r in selection:
            if r["key"] in changes or r["key"] in removals:
                raise Clarify("同一组出现两种改法，最后要用多少公斤？")
            relative = not matches or not match["to"] and match["verb"] in (
                "加", "减", "增加", "降低", "升", "降", "提高", "上调", "下调", "调高", "调低")
            if relative and (r.get("weightUnknown") or "weight" in r.get("targets", {})):
                raise Clarify("这组还没有确定重量，要直接改到多少公斤？")
            num = float(match["n"]) if matches else 2.5
            value = r["weight"] + (-num if match[1] in ("减", "降", "降低", "下调", "调低") else num) if relative else num
            changes[r["key"]] = edit(r, {"weight": value}, ctx.catalog, "推算" if not matches else "指定")
            use_draft |= not bool(matches)
    if unresolved and (changes or removals):
        raise Clarify("还有一项没定位清楚，整批没有应用。要改哪行、改成多少？")
    if coupled and work_targets:
        if len({r["exerciseId"] for r in work_targets}) != 1:
            raise Clarify("这次动了几个动作的重量。热身要跟着哪一个调？")
        work = work_targets[0]
        if work["phase"] == "work" and not any(r["phase"] == "warmup" for r in changes.values()):
            warms = [r for r in items if r["exerciseId"] == work["exerciseId"] and not r["done"]
                     and r["phase"] == "warmup" and not r.get("weightUnknown")]
            top = next((r for r in items if r.get("setRole") == "top" and
                        r["exerciseId"] == work["exerciseId"] and not r.get("weightUnknown")), None)
            if not warms or work.get("weightUnknown") or not work["weight"]:
                raise Clarify("哪几档热身需要跟着调？请写出原重和新重。")
            ratio = changes[work["key"]]["weight"] / work["weight"]
            # Scale only heavier lead-ins relative to the original working load,
            # round to a loadable step and never step past a planned top single.
            higher = [r for r in warms if r["weight"] >= work["weight"] * .8]
            previous = None
            for r in warms:
                if r["weight"] < work["weight"] * .8:
                    previous = r["weight"]
                    continue
                value = round(r["weight"] * ratio / 2.5) * 2.5
                if suggestion and r["key"] in suggestion:
                    value = suggestion[r["key"]]
                if (top and value >= top["weight"] or value < 0 or previous is not None and value < previous
                        or ratio > 1 and value < r["weight"] or ratio < 1 and value > r["weight"]):
                    raise Clarify("热身建议与原来的梯度或顶组不符。重的几档想用多少公斤？")
                if value != r["weight"]:
                    changes[r["key"]] = edit(r, {"weight": value}, ctx.catalog, "推算")
                previous = value
            if not higher:
                raise Clarify("还不能确定要联动的热身档位。想动哪几档？")
            use_draft = True
            inferred = any(r["key"] in (suggestion or {}) for r in higher)
            reason = ("重档热身参考模型建议，" if inferred else "热身由本机按工作重量比例估算，") + "请核对后一起采用。"
    if not changes and not removals:
        return None
    if selected:
        ctx.state["focus"] = selected
    return [changes.get(r["key"], r) for r in items if r["key"] not in removals], use_draft, reason


def record(ctx, text, request):
    """Take actual values only from a direct reporting clause, never from an LLM."""
    if not RECORD.search(text):
        return None
    chunks = re.split(r"(?:剩下|剩余|其余|后面|余下|余组)", text, maxsplit=1)
    direct = chunks[0]
    if OTHER_DAY.search(direct):
        raise Clarify("请先选中实做那天，再告诉我这组的表现。当前日期没有写入。")
    if (ALTERNATIVES.search(text) or len(ORDINAL.findall(direct)) > 1 or
            len(re.findall(rf"(?<![.\d]){NUM}(?:kg|公斤|千克|(?=第))", direct)) > 1 or
            len(re.findall(rf"(?:rpe|强度)[:=]?{NUM}",direct)) > 1):
        raise Clarify("这句有多个值。要记录哪一组的实际重量和次数？")
    if re.search(r"没做|未做完|没练|漏了|跳过|不要记|不记|别记|不记录|取消", direct):
        raise Clarify("没有记录。要补哪一组，可以告诉我动作、重量和实际次数。")
    weight = re.search(rf"(?<![.\d])({NUM})(?:kg|公斤|千克|(?=第))", direct)
    reps = re.search(r"(?<![\d.])(\d+)(?:次|下)", direct)
    effort = re.search(rf"(?:rpe|强度)[:=]?({NUM})", direct)
    failed = re.search(r"失败|未完成|没起来", direct)
    if not weight or not reps or not re.search(r"做完|完成|做了|成功|拉了|推了|练了|失败|没起来", direct):
        raise Clarify("请说明实际重量、成功次数和具体组号。未做完的次数请单独说明。")
    miss = re.search(r"(?:失败|没起来|未完成)(\d+)(?:次|下)", direct)
    if failed and (not miss or int(miss[1]) < 1 or int(reps[1]) != 0 or len(chunks)>1):
        raise Clarify("成功几次、失败几次？也可以在专注训练点「未完成」分别填。")
    if not failed and (not int(reps[1]) or len(re.findall(r"\d+(?:次|下)",direct)) > 1):
        raise Clarify("这一组实际成功了几次？没有写入实绩。")
    if ctx.draft:
        raise Clarify("还有未采用草稿。请先确认正在执行的版本，再记实绩。")
    actual = float(weight[1])
    hits = exercise_mentions(direct,ctx.catalog)
    if len({eid for eid,_,_ in hits}) > 1:
        raise Clarify("一条记录只能对应一组。要记哪个动作？")
    pool = [w for w in ctx.items if not hits or w["exerciseId"] == hits[0][0]]
    candidates = [w for w in pool if not w.get("weightUnknown") and w["weight"] == actual]
    if not candidates and hits:
        candidates = pool
    elif ORDINAL.search(direct):
        # A weight disambiguates the movement. It cannot renumber the sets
        # after changing later doses or correcting an earlier actual.
        def group_key(w):
            return w["block"], w["exerciseId"], w.get("setRole", w["phase"])
        matched = {group_key(w) for w in candidates}
        candidates = [w for w in pool if group_key(w) in matched]
    selection = find_rows(ctx, candidates, direct, record=True)
    if not ORDINAL.search(direct) and len(selection) > 1:
        raise Clarify("这是第几组？先核对组号，避免重复记录。")
    row = selection[0]
    if row.get("done"):
        return "这组已经记过，保留原实绩，不重复计入。"
    if any(r.get("failed") and r["exerciseId"] == row["exerciseId"] for r in ctx.records):
        raise Clarify("这个动作有失败尝试，请到专注训练核对原组后重试。")
    group = [w for w in ctx.items if w["block"] == row["block"] and
             w["exerciseId"] == row["exerciseId"] and w["phase"] == row["phase"] and
             w.get("setRole") == row.get("setRole")]
    remain = [r for r in group[group.index(row)+1:] if not r["done"]]
    new_weight = None
    if len(chunks) > 1:
        qty = re.match(rf"({INDEX})组", chunks[1])
        change = WEIGHT.search(chunks[1])
        if (not change or not change["to"] or not remain or qty and ordinal(qty[1]) != len(remain)
                or len(WEIGHT.findall(chunks[1])) != 1 or re.search(r"歇|休息|时间|分钟|秒|次|强度|rpe|磅|lb",chunks[1])
                or any(eid!=row["exerciseId"] for eid,_,_ in exercise_mentions(chunks[1],ctx.catalog))):
            raise Clarify("请核对剩余组数和要改到的重量。这次还没有记录。")
        new_weight = number(change["n"], "余组重量", 0, 1200)
    values = {"weight": actual}
    if failed:
        values["failedReps"] = int(miss[1])
    else:
        values["reps"] = int(reps[1])
    if effort:
        values["effort"] = float(effort[1])
    result = ctx.step(row, values, request, failed=bool(failed))
    reply = (f'已另记未完成 {values["failedReps"]} 次，不增加成功次数。' if failed else
             f'已记录 {sheet.display(row, ctx.catalog)} {actual:g}kg × {values["reps"]} 次' +
             (f'，RPE {values["effort"]:g}' if effort else "") + "。")
    ctx.state["lastActual"] = result["id"]
    if new_weight is not None:
        from .training_chat_store import Session
        fresh = Session(ctx.store, ctx.db, ctx.uid, ctx.day, ctx.session)
        fresh.state = ctx.state
        # Native step may have expanded a legacy aggregate; anchor on the saved actual.
        saved = next(r for r in fresh.original if r["id"] == result["id"] and r["done"])
        rest = [r for r in fresh.original[fresh.original.index(saved)+1:] if not r["done"]
                and r["exerciseId"] == saved["exerciseId"] and r["block"] == saved["block"]
                and r["phase"] == saved["phase"] and r.get("setRole") == saved.get("setRole")]
        if len(rest) != len(remain):
            raise ValueError("无法核对余组，这次没有记入，请在专注训练分组核对。")
        patched = [edit(r, {"weight": new_weight}, ctx.catalog) if r in rest else r for r in fresh.original]
        fresh.apply(patched, fresh.title)
        ctx.state["focus"] = [w["key"] for w in rest]
        ctx.state.update(justSaved=True,changed=ctx.state["focus"],
                         recent=f'余下 {len(rest)} 组已调到 {new_weight:g}kg')
        reply += f"余下 {len(rest)} 组已调到 {new_weight:g}kg。"
    return reply
