"""Preview and atomically record plain-text workouts on the local machine."""

import hashlib
import json
import re
from datetime import date
from unicodedata import normalize

from .formulas import number


MAX_ROWS = 100
MAX_TEXT = 12000
NUM = r"[0-9]+(?:\.[0-9]+)?"
WEIGHTS = rf"{NUM}(?:\s*[-–—~～]\s*{NUM})*"
LOAD = r"kg|公斤|千克|lbs?|磅"
MULTIPLY = r"[x×*✕]"
TIME_UNIT = r"分钟|min(?:utes?)?|分(?=\s*[0-9]|\s*$)|m(?![a-z])|秒钟|秒|sec(?:onds?)?|s(?![a-z])"
TIME = rf"(?:[0-9]{{1,3}}:[0-5][0-9](?::[0-5][0-9])?|{NUM}\s*(?:{TIME_UNIT})(?:\s*{NUM}\s*(?:秒钟|秒|s))?)"
REST = rf"(?:\s*\(\s*(?:(?:组间休息|组休|休息)\s*[:：]?\s*)?(?P<rest>{TIME})\s*\)|\s*(?:组间休息|组休|休息)\s*[:：]?\s*(?P<rest_text>{TIME}))?"
SIDE = r"(?P<side>\s*(?:/\s*侧|每侧|每边|单侧))?"
GROUP = re.compile(
    rf"(?:(?P<weights>{WEIGHTS})\s*(?P<unit>{LOAD})\s*"
    rf"(?:(?P<weighted_sets>[0-9]+)\s*(?:组\s*)?)?{MULTIPLY}\s*(?P<weighted_count>{NUM})"
    rf"|(?P<sets>[0-9]+)\s*(?:组\s*)?{MULTIPLY}\s*(?P<count>{NUM}))"
    rf"\s*(?P<count_unit>分钟|秒钟|秒|次|(?:min|sec|s)(?![a-z]))?{SIDE}"
    rf"(?:\s*(?:@\s*)?(?P<after_weight>{NUM})\s*(?P<after_unit>{LOAD})(?!\s*(?:[0-9]+\s*(?:组\s*)?)?{MULTIPLY}))?{REST}",
    re.IGNORECASE,
)
DISTANCE = re.compile(rf"(?P<distance>{NUM})\s*(?P<distance_unit>公里|千米|km|公尺|米|m(?![a-z]))", re.IGNORECASE)
STANDALONE_TIME = re.compile(TIME, re.IGNORECASE)
CLOCK = re.compile(rf"(?:用时|计时|耗时)?\s*(?P<timing>{TIME})", re.IGNORECASE)
FAILURE = re.compile(r"被压|失败|没起来|未起身|未完成|没完成|没做|未做")
HEADER = re.compile(r"(?P<name>.*?)(?P<phase>热身组?|正式组|工作组|主项|激活组?|活动度)\s*[:：]?$")
HEADINGS = {"实际", "实际记录", "记录", "训练记录", "计划", "训练计划", "动作", "训练", "步频"}
ALIASES = {
    "深蹲":"杠铃深蹲", "后蹲":"杠铃深蹲", "背蹲":"杠铃深蹲", "back squat":"杠铃深蹲",
    "杠铃后蹲":"杠铃深蹲", "前蹲":"杠铃前蹲", "卧推":"平板卧推", "杠铃卧推":"平板卧推", "bench press":"平板卧推",
    "硬拉":"传统硬拉", "deadlift":"传统硬拉", "rdl":"罗马尼亚硬拉", "划船":"俯身划船",
    "90/90髋转":"90／90 转髋", "转髋":"90／90 转髋", "靠墙踝关节活动":"踝关节靠墙活动",
    "踝关节靠墙":"踝关节靠墙活动", "pogo jumps":"快速踝跳", "pogo jump":"快速踝跳",
    "踝跳":"快速踝跳", "lateral line hops":"侧向跨线跳", "lateral line hop":"侧向跨线跳",
    "侧向跳线":"侧向跨线跳", "保加利亚蹲":"保加利亚分腿蹲", "坐姿腿弯曲":"坐姿腿弯举",
    "提踝":"胫骨前肌提踝", "胫骨前肌训练":"胫骨前肌提踝", "步频练习":"高频跑步练习",
    "ski erg":"滑雪机", "skierg":"滑雪机", "sled push":"雪橇推", "sled pull":"雪橇拉",
    "波比跳远跳":"波比跳远", "burpee broad jump":"波比跳远", "波比立定跳远":"波比跳远",
    "农夫行走":"壶铃农夫行走", "农夫走":"壶铃农夫行走", "farmer carry":"壶铃农夫行走",
    "沙袋弓步":"负重沙袋弓步", "沙袋箭步":"负重沙袋弓步", "墙球":"实心球投墙",
    "wall ball":"实心球投墙", "wall balls":"实心球投墙", "跑步":"慢跑", "跑":"慢跑",
    "rowing":"划船机", "row erg":"划船机", "划船测验":"划船机", "冲刺":"短跑",
}


def key(name):
    return re.sub(r"\s+", "", normalize("NFKC", name)).casefold()


def import_kind(kind):
    if kind not in ("plan", "actual"):
        raise ValueError("请选择导入计划或实际记录。")
    return kind


def seconds(raw):
    if raw is None:
        return None
    raw = raw.strip().lower()
    if ":" in raw:
        total = 0
        for part in raw.split(":"):
            total = 60 * total + int(part)
        return total
    total = 0
    for amount, unit in re.findall(rf"({NUM})\s*({TIME_UNIT})", raw, re.IGNORECASE):
        total += float(amount) * (60 if unit.startswith(("m", "分")) else 1)
    return total


def kilograms(raw, unit):
    return number(float(raw) * (0.45359237 if unit.lower() in ("lb", "lbs", "磅") else 1),
                  "训练重量",0,1200)


def section(name):
    heading = HEADER.fullmatch(name.strip(" :："))
    if not heading:
        return name.strip(" :："), None
    phase = heading["phase"]
    return heading["name"].strip(), ("warmup" if phase.startswith("热身") else
                                    "mobility" if phase.startswith(("激活", "活动")) else "work")


def base_row(line, text, name, exercise, phase, kind):
    return {"line":line, "text":text, "name":exercise["name"] if exercise else name,
            "exerciseId":exercise["id"] if exercise else None, "sets":1, "reps":1, "weight":0,
            "completedSets":int(kind == "actual"), "rest":None,"durationSeconds":None,"distanceMeters":None,
            "perSide":False,"phase":phase,"measure":"activity","failed":False,"notes":""}


def weight_tokens(match):
    if match["weights"]:
        return [(value,match["unit"]) for value in re.findall(NUM, match["weights"])]
    if match["after_weight"]:
        return [(match["after_weight"],match["after_unit"])]
    return []


def quantity_rows(template, matches, raw, kind):
    rows = []
    for index, match in enumerate(matches):
        sets = number(match["weighted_sets"] or match["sets"] or 1, "组数",1,100,True)
        qty = match["weighted_count"] or match["count"]
        unit = (match["count_unit"] or "").lower()
        timed = unit not in ("", "次")
        rest = seconds(match["rest"] or match["rest_text"])
        after = raw[match.end():matches[index+1].start() if index+1<len(matches) else len(raw)].strip(" ,，、;；")
        distance = DISTANCE.match(after)
        meters = None
        if distance:
            meters = distance_value(distance)
            after = after[distance.end():].strip()
        clock = CLOCK.match(after) if not timed else None
        duration = seconds(qty+unit) if timed else seconds(clock["timing"]) if clock else None
        if clock:
            after = after[clock.end():].strip()
        if duration is not None:
            duration=number(duration,"训练计时",.01,86400)
        weights = weight_tokens(match) or [("0", "kg")]
        failure = kind == "actual" and bool(FAILURE.search(after))
        for load_index, (weight, load_unit) in enumerate(weights):
            last = load_index == len(weights)-1
            failed = last and failure
            note = after if last else ""
            result=dict(template, sets=sets, completedSets=sets if kind=="actual" and not failed else 0,
                             weight=kilograms(weight,load_unit), reps=1 if timed else number(qty,"次数",1,500,True),
                             measure="seconds" if timed else "reps", perSide=bool(match["side"]),
                             rest=number(rest,"组间休息",0,3600,True) if rest is not None else None,
                             durationSeconds=duration,distanceMeters=meters,failed=failed,notes=note[:500])
            if failed and sets>1 and re.search(r"(?:最后|末)\s*(?:的)?(?:一|1)?组",note):
                rows.append(dict(result,sets=sets-1,completedSets=sets-1,failed=False,notes=""))
                result["sets"]=1
            rows.append(result)
    return rows


def distance_value(match):
    factor=1000 if match["distance_unit"].lower() in ("km","公里","千米") else 1
    return number(float(match["distance"])*factor,"训练距离",.01,200000)


def parse_preview(text, kind, exercises):
    kind=import_kind(kind)
    if not isinstance(text,str) or not 1<=len(text.strip())<=MAX_TEXT:
        raise ValueError(f"请填写一至 {MAX_TEXT} 字的训练文字。")
    by_name={key(exercise["name"]):exercise for exercise in exercises}
    aliases={key(alias): key(name) for alias,name in ALIASES.items()}
    rows, warnings=[], []
    phase, current="work", ""
    for line, original in enumerate(text.replace("\\n","\n").splitlines(),1):
        raw=re.sub(r"^(?:[-•*]\s+|[0-9]+[.、]\s*)", "", normalize("NFKC",original).strip().strip("\\").strip())
        if not raw or raw.strip(" :：") in HEADINGS:
            if raw.strip(" :：") == "步频":
                warnings.append({"line":line,"text":original,"message":"只有步频标题，未记录具体次数或时间。"})
            continue
        matches=list(GROUP.finditer(raw))
        distance=DISTANCE.search(raw) if not matches else None
        # A meters suffix must be checked before minute suffixes when parsing an event.
        timing=STANDALONE_TIME.search(raw, distance.end() if distance else 0) if not matches else None
        first=matches[0] if matches else distance or timing
        name, stated_phase=section(raw[:first.start()] if first else raw)
        if stated_phase:
            phase=stated_phase
            current=name or current
            if not first:
                continue
        unloaded="空杆" in name
        name=name.replace("空杆", "").strip() or current
        exercise=by_name.get(aliases.get(key(name), key(name)))
        if exercise and name:
            current=name
        row_phase="mobility" if exercise and exercise["kind"]=="活动度" else phase
        template=base_row(line,original,name,exercise,row_phase,kind)
        try:
            if matches:
                parsed=quantity_rows(template,matches,raw,kind)
            elif distance or timing:
                meters=distance_value(distance) if distance else None
                duration=number(seconds(timing.group()),"训练计时",.01,86400) if timing else None
                remaining=raw[(timing or distance).end():].strip()
                failed=kind=="actual" and bool(FAILURE.search(remaining))
                parsed=[dict(template,distanceMeters=meters,durationSeconds=duration,notes=remaining[:500],
                             measure="seconds" if duration else "activity",failed=failed,
                             completedSets=1 if kind=="actual" and not failed else 0)]
            else:
                parsed=[template]
        except ValueError as exc:
            parsed=[dict(template,warning=str(exc),exerciseId=None)]
        for row in parsed:
            if unloaded and not row["weight"]:
                row["notes"]=("空杆，重量未注明。 " + row["notes"]).strip()[:500]
            if row["exerciseId"] is None:
                row["warning"]=row.get("warning") or "未匹配到动作，请手动选择后再导入。"
                warnings.append({"line":line,"text":original,"message":row["warning"]})
            rows.append(row)
            if len(rows)>MAX_ROWS:
                raise ValueError(f"一次最多导入 {MAX_ROWS} 条动作安排。")
        if first and stated_phase is None and raw[:first.start()].strip() and exercise and exercise["kind"]!="活动度":
            phase="work"
    return {"rows":rows, "warnings":warnings}


def apply_batch(db, uid, data, store, validate_day):
    """Caller wraps this in a write transaction, including every workout."""
    kind=import_kind(data.get("kind"))
    selected=validate_day(data.get("date"))
    if kind=="actual" and selected>date.today().isoformat():
        raise ValueError("实际训练不能记在未来日期。")
    if data.get("confirm") is not True:
        raise ValueError("请确认预览里的动作后再导入。")
    rows=data.get("rows")
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_ROWS:
        raise ValueError(f"单次导入需包含一至 {MAX_ROWS} 条动作。")
    workouts=[]
    fields=("exerciseId","sets","reps","weight","rest","durationSeconds","distanceMeters","phase","measure","perSide","notes","failed")
    for row in rows:
        if not isinstance(row,dict) or type(row.get("exerciseId")) is not int:
            raise ValueError("请手动选择未匹配的动作，或从本次导入移除该行。")
        workout={field:row[field] for field in fields if field in row}
        workout.update(date=selected,completedSets=row.get("completedSets",0) if kind=="actual" else 0)
        if kind=="plan":
            workout["failed"]=False
        workouts.append(workout)
    signature=hashlib.sha256(json.dumps(workouts,sort_keys=True,ensure_ascii=False).encode("utf-8")).hexdigest()
    request_key=data.get("requestId",signature)
    if not isinstance(request_key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",request_key):
        raise ValueError("导入请求编号无效，请重新预览。")
    existing=db.execute("SELECT signature,record_ids FROM workout_imports WHERE user_id=? AND request_key=?",(uid,request_key)).fetchone()
    if existing:
        if existing["signature"]!=signature:
            raise ValueError("导入内容已改变，请重新预览后确认。")
        return {"ok":True,"created":0,"ids":json.loads(existing["record_ids"]),"alreadyImported":True}
    ids=[store.write(db,uid,"workouts","POST",None,workout)["id"] for workout in workouts]
    db.execute("INSERT INTO workout_imports VALUES (?,?,?,?)",(uid,request_key,signature,json.dumps(ids)))
    return {"ok":True,"created":len(ids),"ids":ids}
