"""Small, deterministic grammar for strength prescriptions and inline annotations."""
import re
from datetime import date
from unicodedata import normalize

from .formulas import number

NUM = r"[0-9]{1,7}(?:\.[0-9]{1,6})?"
DASH = r"(?:[-‐‑‒–—−~～至到])"
SPAN = rf"{NUM}(?:\s*{DASH}\s*{NUM})?"
LOAD = r"(?:kg|公斤|千克|lbs?|磅)"
WEIGHTS = rf"{NUM}(?:\s*{DASH}\s*{NUM})*"
MULT = r"[x×*✕✖乘]"
DISTANCE_UNIT = r"公里|千米|km|公尺|米|m(?![a-z])"
TIME_UNIT = r"分钟|min(?:utes?)?|分(?![钟a-z])|m(?![a-z])|秒钟|秒|sec(?:onds?)?|s(?![a-z])"
TIME = rf"(?:[0-9]{{1,3}}:[0-5][0-9](?::[0-5][0-9])?|{NUM}\s*(?:{TIME_UNIT})(?:\s*{NUM}\s*(?:秒钟|秒|s))?)"
REST_TIME = rf"(?:{NUM}\s*(?:{TIME_UNIT})?\s*{DASH}\s*{NUM}\s*(?:{TIME_UNIT})|{TIME})"
REST_LABEL = r"(?:组间(?:休息|间歇|休)?|组休|休息|间歇|rest\b|休)"
REST = re.compile(rf"{REST_LABEL}\s*[:=]?\s*(?P<value>{REST_TIME})", re.I)
REST_ONLY = re.compile(rf"\(\s*(?P<value>{REST_TIME})\s*\)", re.I)
EFFORT = re.compile(rf"(?:(?:@\s*)?(?:rpe|主观强度|自觉强度|感觉强度|强度)\s*[:=]?\s*|@\s*)(?P<value>{SPAN})(?![\d.]|\s*{LOAD})\s*级?", re.I)
GROUP = re.compile(
    rf"(?<![\d.])(?:(?P<weights>{WEIGHTS})\s*(?P<unit>{LOAD})\s*"
    rf"(?:(?P<weighted_sets>[0-9]{{1,5}})\s*(?:组\s*)?)?{MULT}\s*(?P<weighted_count>{SPAN})"
    rf"|(?P<sets>[0-9]{{1,5}})\s*(?:组\s*)?{MULT}\s*(?P<count>{SPAN}))"
    rf"(?![\d.])\s*(?P<count_unit>分钟|秒钟|秒|次|(?:min|sec|s)(?![a-z])|{DISTANCE_UNIT})?"
    rf"(?P<side>\s*(?:/\s*(?:侧|边)|每侧|每边|单侧))?"
    rf"(?:\s*(?:@\s*)?(?P<after_weight>{SPAN})\s*(?P<after_unit>{LOAD})(?!\s*(?:[0-9]+\s*(?:组\s*)?)?{MULT}))?",
    re.I,
)
DISTANCE = re.compile(rf"(?P<distance>{NUM})\s*(?P<distance_unit>{DISTANCE_UNIT})", re.I)
STANDALONE_TIME = re.compile(TIME, re.I)
CLOCK = re.compile(rf"(?:用时|计时|耗时)?\s*(?P<timing>{TIME})", re.I)
FAILURE = re.compile(r"被压|失败|没起来|未起身|未完成|没完成|没做|未做")
ROLES = {
    "top": r"top[\s-]*(?:single|set)s?|顶单(?:组)?|顶组|峰值组|重单(?:次)?",
    "backoff": r"back[\s-]*off(?:[\s-]*sets?)?|回退组?|回落组?|降重组?|减重组?",
    "warmup": r"热身(?:组|动作)?|准备组|激活(?:组|动作)?|warm[\s-]*up(?:\s*sets?)?",
    "main": r"主项|主训练|主动作",
    "work": r"正式(?:训练|组)?|工作组|辅助(?:动作|训练|项)?|work(?:ing)?[\s-]*sets?",
    "mobility": r"活动度(?:训练)?",
}
ROLE = "|".join(f"(?P<{key}>{pattern})" for key,pattern in ROLES.items())
PREFIX = re.compile(rf"^(?:{ROLE})(?=$|\s|[:(]|[0-9])",re.I)
SUFFIX = re.compile(rf"(?:{ROLE})$",re.I)
ORDER = re.compile(r"^(?:-(?!\d)\s*|[•·●▪➤*]\s*|[0-9]{1,3}[、)]\s*|[0-9]{1,3}\.(?![0-9])\s*|第\s*[0-9一二三四五六七八九十]+\s*组\s*[:、]?\s*)")
DATE = re.compile(r"^(?:(\d{4})[年./-])?(\d{1,2})[月./-](\d{1,2})日?(?=\s|$|[,，:|]|[wW第周])")
CYCLE = re.compile(r"^(?:(?:第\s*[0-9一二三四五六七八九十]+\s*周|w(?:eek)?\s*\d+)[\s,|.-]*)?(?:day|d|第)\s*([0-9一二三四五六七八九十]+)(?:天|练|日)?(?=\s|$|[:|])",re.I)
NOTE = re.compile(r"^(?:备注|说明|提示|注意|要求|建议|节奏|要点|强度要求|根据|视(?:上|前|当|情况)|按(?:上|前|当|状态)|逐[步级]加重|每组[增减加]|最后一组|最后一次|最后一个|末组|保持|动作标准|感受|不力竭|留力|组间|组休|休息|休\s*\d|rest\b|rpe(?=[\s:=0-9])|主观强度|@)", re.I)
PLAN_LABEL = re.compile(r"^(?:训练计划|计划|计划安排|课表)(?:\s|[:]|$)")
ACTUAL_LABEL = re.compile(r"^(?:实际(?:训练|记录)?|训练记录|已完成|实做|实练)(?:\s|[:]|$)")


CN_DIGITS = "零一二三四五六七八九"
CN_NUMBER = r"[一二两三四五六七八九百十零]{1,5}(?:点[零一二三四五六七八九]{1,2})?"
LAST_SET = re.compile(r"(?:最后|末)\s*(?:的)?(?:一|1)?组")


def _chinese_quantity(match):
    """Only convert quantities anchored to a unit or an explicit effort label."""
    raw, _, frac = match[0].replace("两","二").partition("点")
    if (not re.fullmatch(r"(?:[一二三四五六七八九]百零?)?(?:[一二三四五六七八九]?十)?[一二三四五六七八九]?", raw)
            or re.search(r"百[一二三四五六七八九]$|零$", raw)):
        return match[0]
    total = digit = 0
    for ch in raw:
        if ch in "百十":
            total += (digit or 1)*(100 if ch=="百" else 10)
            digit = 0
        else:
            digit = CN_DIGITS.index(ch)
    decimal = "".join(str(CN_DIGITS.index(ch)) for ch in frac)
    return str(total + digit) + ("." + decimal if decimal else "")


def clean_line(original):
    raw = normalize("NFKC", original).strip(" \t\\#*").strip()
    raw = re.sub(r"\s+", " ", raw)
    raw = ORDER.sub("", raw).strip().replace("**","").strip()
    raw = re.sub(r"^(?:动作|训练)\s*:\s*", "", raw)
    raw = re.sub(r"\[(热身组?|正式组?|顶单|回退组?)\]|【(热身组?|正式组?|顶单|回退组?)】",r" \1\2 ",raw).strip()
    raw = re.sub(rf"(空杆|自重|徒手)\s*{MULT}\s*(?={NUM})", r"\1 1×", raw, flags=re.I)
    raw = re.sub(r"(?<![0-9.])(\d+)\s*次\s*[/每]\s*组\s*[,，]?\s*(\d+)\s*组",r"\2×\1次",raw)
    # Spoken Chinese, compact app exports and English set notation. Never
    # guess a unit for a bare weight or promote a target range to an actual.
    raw = re.sub(rf"(?<![第后末上下前每这一二三四五六七八九十百零]){CN_NUMBER}(?=\s*(?:组|次|下|{LOAD}))",
                 _chinese_quantity, raw, flags=re.I)
    raw = re.sub(rf"((?:RPE|@|强度|费力程度|主观用力程度)\s*[:=]?\s*)({CN_NUMBER})",
                 lambda m: m[1]+re.sub(CN_NUMBER, _chinese_quantity, m[2]), raw, flags=re.I)
    raw = re.sub(rf"(?<![\d./])({NUM}(?:\s*/\s*{NUM}){{2,39}})(?=\s*{LOAD}\s*{MULT})",
                 lambda m: m[1].replace("/", "-"), raw, flags=re.I)
    raw = re.sub(r"(?<=\d)\s*下(?=$|[，,、。；;() @/]|每侧|每组|第|强度|RPE)", "次", raw, flags=re.I)
    raw = re.sub(r"(?<=\d)(?=@|RPE)", " ", raw, flags=re.I)
    raw = re.sub(r"(?<=\d)\s*sets?\s+of\s+(?=\d)", "组×", raw, flags=re.I)
    raw = re.sub(r"费力程度|主观用力程度|自感强度", "主观强度", raw)
    raw = re.sub(rf"(?:使用重量|负重|重量)\s*[:为]?\s*(?={NUM}\s*{LOAD})", " ", raw, flags=re.I)
    raw = re.sub(rf"({LOAD})\s*[,，]?\s*(?:一共|总共|共计|共|完成了?|做了?|练了?|推了?|蹲了?)\s*(?=\d+\s*(?:组|{MULT}))",
                 r"\1 ", raw, flags=re.I)
    raw = re.sub(rf"(?<=[^\d\s])\s*(?:做了|完成了|练了)\s*(?={NUM}\s*{LOAD}|\d+\s*组)", " ", raw, flags=re.I)
    raw = re.sub(r"每组\s*(\d+)\s*次\s*[,，]?\s*(?:共计|共|做了?)?\s*(\d+)\s*组", r"\2组×\1次", raw)
    raw = re.sub(r"(?<=\d)\s*sets?\b", "组", raw, flags=re.I)
    raw = re.sub(r"(?<=\d)\s*reps?\b", "次", raw, flags=re.I)
    raw = re.sub(r"(?<=次)\s*/\s*组(?!\s*\d)", "", raw)
    raw = re.sub(r"\(\s*(每侧|每边|单侧)\s*\)", r"\1", raw)
    raw = re.sub(rf"\(\s*({SPAN})\s*({LOAD})\s*\)", r" \1\2 ", raw, flags=re.I)
    raw = re.sub(rf"(?<=[0-9次侧边])\s*[,，]\s*(?={SPAN}\s*{LOAD})", " ", raw, flags=re.I)
    # "50公斤5次×3组", "50kg×5 3组" and "50kg×5×3" put repetitions first.
    raw = re.sub(rf"({LOAD})\s*{MULT}\s*({SPAN})\s*次?\s*(?:{MULT}\s*([0-9]+)\s*组?|([0-9]+)\s*组(?!\s*{MULT}))(?=$|[\s(,;、])",
                 lambda m: f"{m[1]} {m[3] or m[4]}×{m[2]}", raw, flags=re.I)
    if not GROUP.search(raw):
        # The unit distinguishes three holds of 30 s from thirty sets of three.
        raw = re.sub(rf"({SPAN})\s*(次|秒钟?|分钟|s|{DISTANCE_UNIT})\s*[,，]?\s*(?:{MULT}\s*)?(\d+)\s*组",
                     r"\3组×\1\2", raw, flags=re.I)
    # Normalize both "3组 每组8次" and "3组×8次", without mistaking 第3组 for a count.
    raw = re.sub(rf"(?<!第)(\d+)\s*组\s*[,，]?\s*(?:每组\s*)?(?={SPAN}\s*(?:次|秒|分钟|{DISTANCE_UNIT}))",
                 r"\1组×", raw, flags=re.I)
    raw = re.sub(rf"({LOAD})\s*[,，]?\s*(?:每组\s*)?({SPAN})\s*次", r"\1 ×\2次", raw, flags=re.I)
    if not GROUP.search(raw) and not NOTE.match(raw) and "组" not in raw.split("(")[0]:
        raw = re.sub(rf"^([^\d()]*?)({SPAN})\s*次(?=$|[每单侧边 /，,(])", r"\1 1×\2次", raw, count=1).strip()
    # Repeated units at both ends of a range, including "70kg - 80kg".
    raw = re.sub(rf"({NUM})\s*({LOAD})\s*{DASH}\s*({NUM})\s*\2",r"\1–\3\2",raw,flags=re.I)
    return raw


def _rep_series(raw):
    """Expand a complete per-set rep list, with one effort value per set or a shared value."""
    # Unit repeated per set ("5次、5次、4次") or a bare list ("5/5/4").
    raw = re.sub(r"(?<=\d)次(?:\s*[,、/]\s*|\s+)(?=\d{1,3}\s*次)", ",", raw)
    series = re.fullmatch(
        rf"(.*?)(?<![\d.])({NUM}\s*{LOAD})\s*(?:{MULT}\s*)?"
        rf"(\d{{1,3}}(?:\s*[,、/]\s*\d{{1,3}}){{1,39}})\s*次?"
        rf"(?:\s*[,;]?\s*((?:最后|末)(?:一|1)?组)?\s*(?:@|RPE|主观强度)\s*[:=]?\s*({NUM}(?:\s*[,、/]\s*{NUM}){{0,39}}))?",
        raw, re.I)
    if not series:
        return raw
    name, weight, values, last_only, effort = series.groups()
    counts = re.split(r"[,、/]", values)
    ratings = re.split(r"[,、/]", effort) if effort else []
    if (last_only and len(ratings)!=1) or len(ratings) not in (0, 1, len(counts)):
        raise ValueError("逐组次数和主观强度数量不同，请逐组对应或只写一个共同强度。")
    return name + " ".join(weight + " ×" + n.strip() +
        (" @"+ratings[i % len(ratings)].strip() if ratings and (not last_only or i==len(counts)-1) else "")
        for i,n in enumerate(counts))


def segments(text):
    """Keep physical line numbers even when several exercises share a line."""
    for line, original in enumerate(text.replace("\\n", "\n").splitlines(), 1):
        if len(original) > 2400:
            raise ValueError(f"第 {line} 行过长，请按动作分行后再预览。")
        # Break on separators outside parentheses. Protect commas inside RPE/rest notes.
        protected = re.sub(r"[(（][^()（）]*[)）]", lambda m: re.sub("[;；]", ",", m[0]), original)
        for part in re.split(r"[;；\\]+|[，,、](?=\s*[^()（）0-9\s]+?\s*[0-9][^()（）,，]*[xX×✕✖*])", protected):
            raw = _rep_series(clean_line(part))
            # Slash between weighted groups is a separator, unlike 90/90,
            # repetitions per side and the slash in a recovery annotation.
            raw = re.sub(rf"\s*/\s*(?={NUM}\s*{LOAD}\s*(?:{MULT}|\d+\s*(?:组)?{MULT}))",
                         " ", raw, flags=re.I)
            if not raw:
                continue
            # "卧推 20kg×8 正式组 60kg 3×5" and adjacent named prescriptions.
            matches = list(GROUP.finditer(raw))
            start = 0
            for previous, upcoming in zip(matches, matches[1:]):
                gap = raw[previous.end():upcoming.start()]
                label = re.search(r"(?:^|[\s,、|)])[^\s,、|()0-9]+(?:\s+[a-zA-Z]+)*\s*[:：]?\s*$",gap)
                if not label:
                    continue
                word = label[0].lstrip(" ,、|)").strip()
                if not word or re.fullmatch(r"(?i:kg|lbs?|RPE|sec|rest|s|秒|次|每侧|每边|每组|组间休息|休息)",word):
                    continue
                if FAILURE.search(word) or NOTE.match(word):
                    continue
                end = previous.end() + gap.rfind(word)
                yield line, original, raw[start:end].strip(" ,、|")
                start = end
            yield line, original, raw[start:].strip(" ,、|")


def header(raw, year):
    """Return a possible session date, title and remaining inline movement text."""
    title = re.fullmatch(r"(.{1,80})\s*\(组\s*[×x*]\s*次\)", raw)
    if title:
        return None, title[1].strip().replace("+", "＋"), ""
    stamp = DATE.match(raw)
    selected = None
    # A decimal load with whitespace ("7.5 kg") and 90/90 drills are not dates.
    if stamp and (re.match(rf"^\s*(?:{LOAD}|{MULT}|{TIME_UNIT}|组|次|\d+\s*{MULT})", raw[stamp.end():], re.I)
                  or stamp[0] == "90/90"):
        stamp = None
    if stamp:
        try:
            selected = date(int(stamp[1] or year),int(stamp[2]),int(stamp[3])).isoformat()
        except ValueError:
            raise ValueError("标题中的日期无效，请核对后重新预览。") from None
        raw = raw[stamp.end():].strip(" ,:|")
    cycle = CYCLE.match(raw)
    if cycle:
        raw = raw[cycle.end():].strip(" ,:|-")
    if (stamp or cycle) and not GROUP.search(raw) and not DISTANCE.search(raw) and not STANDALONE_TIME.search(raw):
        return selected,raw,""
    if not GROUP.search(raw) and re.fullmatch(r"[\u4e00-\u9fff +、·]{1,45}(?:力量|强化|增肌|训练日|训练课|专项|训练计划)", raw):
        return selected,raw,""
    return selected,"",raw


def stage_suffix(text):
    """An explicit stage after the numbers is not a note for the following movement."""
    tail = re.search(rf"[\s,，;]*(?:\(\s*)?(?:{ROLE})(?:\s*\))?$", text, re.I)
    return (text[:tail.start()].strip(), tail.lastgroup) if tail else (text, None)


def section(name):
    name = name.strip(" :：,，-·|、【】[]")
    # Preserve movements with a parenthetical stage, e.g. 卧推（热身组）.
    name = re.sub(r"\(([^()]+)\)$", lambda m:" "+m[1] if SUFFIX.fullmatch(m[1]) else m[0],name)
    prefix = PREFIX.search(name)
    suffix = SUFFIX.search(name)
    match = prefix or suffix
    if not match:
        return name, None
    return (name[:match.start()]+name[match.end():]).strip(" :-"), match.lastgroup


def seconds(raw):
    raw = raw.strip().lower()
    if ":" in raw:
        total = 0
        for part in raw.split(":"):
            total = 60 * total + int(part)
        return total
    return sum(float(amount) * (60 if unit.startswith(("m", "分")) else 1)
               for amount,unit in re.findall(rf"({NUM})\s*({TIME_UNIT})",raw,re.I))


def kilograms(raw, unit):
    return number(float(raw) * (0.45359237 if unit.lower() in ("lb","lbs","磅") else 1),
                  "训练重量",0,1200)


def distance_value(match):
    factor = 1000 if match["distance_unit"].lower() in ("km","公里","千米") else 1
    return number(float(match["distance"])*factor,"训练距离",.01,200000)


def endpoints(raw, convert):
    values = [convert(part.strip()) for part in re.split(DASH,raw)]
    if len(values)>2 or values[-1]<values[0]:
        raise ValueError("区间请按从小到大填写，递增或递减序列可逐组另起一行。")
    return values


def annotations(raw):
    """Remove only annotations, not group measurements. Return normalized constraints."""
    result = {}
    def collect(match, field):
        value = match["value"]
        if field=="rest":
            unit = re.search(rf"({TIME_UNIT})$",value,re.I)
            def convert(part):
                if unit and re.fullmatch(NUM,part):
                    part += unit[0]
                return number(seconds(part),"组间休息",0,3600,True)
        else:
            def convert(part):
                return number(part,"主观强度",1,10)
        values = endpoints(value,convert)
        if field in result and values!=result[field]:
            raise ValueError("同一行给出了不同的强度或休息时间，请分行填写。")
        result[field] = values
        return " "
    if re.search(r"\d\s*%", raw):
        raise ValueError("百分比负重无法直接换算为公斤，请改成实际重量或目标公斤数。")
    raw = EFFORT.sub(lambda m:collect(m,"effort"),raw)
    raw = REST.sub(lambda m:collect(m,"rest"),raw)
    raw = re.sub(r"\(\s*[/,，、;]\s*", "(", raw)
    raw = re.sub(r"[/,，、;]\s*\)", ")", raw)
    raw = re.sub(r"\(\s*[,，、;]?\s*\)", " ", raw)
    raw = REST_ONLY.sub(lambda m:collect(m,"rest"),raw)
    return raw.strip(" ,，、;；:。|"),result


def set_target(row, field, values, kind):
    """A planned range never becomes two efforts or a measured result."""
    if field in row.get("targets",{}):
        row["targets"].pop(field)
    if len(values)==2 or field=="effort" and kind=="plan":
        row.setdefault("targets",{})[field]=values
    if field=="effort" and kind=="plan":
        row[field]=None
    elif kind=="actual" and len(values)==2:
        row[field]=None
    else:
        row[field]=values[0]


def annotate(row, fields, kind):
    for field,values in fields.items():
        set_target(row,field,values,kind)


def quantities(template, matches, raw, kind):
    rows = []
    for index, match in enumerate(matches):
        sets = number(match["weighted_sets"] or match["sets"] or 1,"组数",1,100,True)
        qty = match["weighted_count"] or match["count"]
        unit = (match["count_unit"] or "").lower()
        by_distance = bool(re.fullmatch(DISTANCE_UNIT, unit))
        timed = not by_distance and unit not in ("", "次")
        end = matches[index+1].start() if index+1<len(matches) else len(raw)
        tail=raw[match.end():end]
        ratings = re.search(rf"(?:@|RPE|主观强度)\s*[:=]?\s*({NUM}(?:\s*[,、/]\s*{NUM}){{1,99}})\s*级?(?=$|[)\s。]|[,、]?\s*(?:组间|休|rest))", tail, re.I)
        if ratings:
            values = re.split(r"[,、/]",ratings[1])
            if len(values)!=sets or sets>40:
                raise ValueError("请核对组数和每组的主观强度，超过四十组请分行填写。")
            tail=tail[:ratings.start()]+tail[ratings.end():]
        from .training_sheet import BRACE
        technique = dict(template.get("technique", {}))
        if re.search(r"RPE\s*(?:≤|<=)", tail, re.I):
            if kind != "plan":
                raise ValueError("强度上限属于计划，请将导入方式切换为训练计划。")
            technique["ceiling"] = True
            tail = re.sub(r"RPE\s*(?:≤|<=)", "RPE ", tail, flags=re.I)
        pause = re.search(rf"(?:胸口|底部)\s*停(?:顿)?\s*({SPAN})\s*秒", tail)
        if pause and template["exerciseId"] in (1, 4):
            technique.update(variant="pause", pause=endpoints(pause[1], lambda v:number(v,"停顿秒数",.1,60)))
            tail = tail[:pause.start()] + tail[pause.end():]
        if BRACE in tail and template["exerciseId"] in (2, 5, 35, 55):
            technique["brace"] = True
            tail = tail.replace(BRACE, "")
        side = re.search(r"[,，(]\s*([左右])侧\s*(?=\))", tail)
        if side:
            tail = tail[:side.start()+1] + tail[side.end():]
        after, fields = annotations(tail)
        after, trailing_role = stage_suffix(after)
        if by_distance:
            distance = DISTANCE.fullmatch(qty + unit)
            if not distance:
                raise ValueError("请按组填写具体距离，暂不支持距离区间。")
        else:
            distance = DISTANCE.match(after)
            if distance:
                after=after[distance.end():].strip()
        clock = CLOCK.match(after) if not timed else None
        if clock:
            after=after[clock.end():].strip()
        amounts=[1] if by_distance else endpoints(qty,lambda x:number(seconds(x+unit),"训练计时",.01,86400)
                          if timed else number(x,"次数",1,500,True))
        weights=match["weights"] or match["after_weight"]
        load_unit=match["unit"] or match["after_unit"]
        raw_loads = re.findall(NUM,weights) if weights else []
        if re.match(rf"^{LOAD}(?![a-z])", after, re.I):
            raise ValueError("重量与次数区间不明确，请将重量写在组次前，或用「@」标出。")
        if re.match(rf"^{MULT}\s*\d",after,re.I):
            raise ValueError("三段数字缺少明确的重量单位，请写成「70公斤 3组×5次」。")
        if (not weights and not timed and not distance and sets > 15
                and "组" not in match[0] and not clock):
            raise ValueError("组数较大，请给负重加上「公斤」，或在组数后写明「组」。")
        # Three or more loads denote an explicit ladder. Two endpoints denote one range.
        if len(raw_loads)>2:
            loads=[[kilograms(x,load_unit)] for x in raw_loads]
        elif weights:
            loads=[endpoints(weights,lambda x:kilograms(x,load_unit))]
        else:
            loads=[[0]]
        for load_index, weight in enumerate(loads):
            last=load_index==len(loads)-1
            failed=last and kind=="actual" and bool(FAILURE.search(after))
            result=dict(template, sets=sets, completedSets=sets if kind=="actual" and not failed else 0,
                        measure="activity" if by_distance else "seconds" if timed else "reps",perSide=bool(match["side"]),
                        distanceMeters=distance_value(distance) if distance else None,
                        failed=failed,notes=after[:500] if last else "")
            if technique:
                result["technique"] = technique
            if side:
                result["side"] = "left" if side[1] == "左" else "right"
            if trailing_role and trailing_role != "main":
                result.update(phase=trailing_role if trailing_role in ("warmup", "mobility") else "work",
                              phaseSource="explicit")
                if trailing_role in ("top","backoff"):
                    result["setRole"]=trailing_role
                else:
                    result.pop("setRole", None)
            set_target(result,"weight",weight,kind)
            set_target(result,"durationSeconds" if timed else "reps",amounts,kind)
            if clock:
                result["durationSeconds"]=number(seconds(clock["timing"]),"训练计时",.01,86400)
            if ratings:
                if failed or len(loads)>1 or "effort" in fields:
                    raise ValueError("失败尝试、递增负重和额外强度请逐组分行填写。")
                for value in values:
                    single = dict(result, sets=1, completedSets=int(kind=="actual"))
                    if "targets" in single:
                        single["targets"]=single["targets"].copy()
                    annotate(single,{**fields,"effort":[number(value.strip(),"主观强度",1,10)]},kind)
                    rows.append(single)
                continue
            if sets>1 and ("effort" in fields or failed) and LAST_SET.search(after):
                previous = dict(result, sets=sets-1, completedSets=sets-1 if kind=="actual" else 0, failed=False, notes="")
                if "targets" in result:
                    previous["targets"]=result["targets"].copy()
                annotate(previous,{k:v for k,v in fields.items() if k!="effort"},kind)
                rows.append(previous)
                result.update(sets=1,completedSets=int(kind=="actual" and not failed))
            annotate(result,fields,kind)
            rows.append(result)
    return rows
