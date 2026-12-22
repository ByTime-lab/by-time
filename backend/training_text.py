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


def clean_line(original):
    raw = normalize("NFKC", original).strip(" \t\\#*").strip()
    raw = re.sub(r"\s+", " ", raw)
    raw = ORDER.sub("", raw).strip().replace("**","").strip()
    raw = re.sub(r"^(?:动作|训练)\s*:\s*", "", raw)
    raw = re.sub(r"\[(热身组?|正式组?|顶单|回退组?)\]|【(热身组?|正式组?|顶单|回退组?)】",r" \1\2 ",raw).strip()
    raw = re.sub(rf"(空杆|自重|徒手)\s*{MULT}\s*(?={NUM})", r"\1 1×", raw, flags=re.I)
    raw = re.sub(r"(?<![0-9.])(\d+)\s*次\s*[/每]\s*组\s*[,，]?\s*(\d+)\s*组",r"\2×\1次",raw)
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


def segments(text):
    """Keep physical line numbers even when several exercises share a line."""
    for line, original in enumerate(text.replace("\\n", "\n").splitlines(), 1):
        if len(original) > 2400:
            raise ValueError(f"第 {line} 行过长，请按动作分行后再预览。")
        # Break on separators outside parentheses. Protect commas inside RPE/rest notes.
        protected = re.sub(r"[(（][^()（）]*[)）]", lambda m: re.sub("[;；]", ",", m[0]), original)
        for part in re.split(r"[;；\\]+|[，,、](?=\s*[^()（）0-9\s]+?\s*[0-9][^()（）,，]*[xX×✕✖*])", protected):
            raw = clean_line(part)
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
        after, fields = annotations(raw[match.end():end])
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
            annotate(result,fields,kind)
            if failed and sets>1 and re.search(r"(?:最后|末)\s*(?:的)?(?:一|1)?组",after):
                rows.append(dict(result,sets=sets-1,completedSets=sets-1,failed=False,notes=""))
                result["sets"]=1
            rows.append(result)
    return rows
