"""Preview and atomically record plain-text workouts on the local machine."""

import hashlib
import json
import re
from datetime import date
from itertools import groupby
from unicodedata import normalize

from .formulas import number
from . import exercise_catalog, training_text as grammar, workout_sets, training_sheet
from .exercise_catalog import key


MAX_ROWS = 100
MAX_TEXT = 12000
HEADINGS = {"实际", "实际记录", "记录", "训练记录", "计划", "训练计划", "动作", "训练", "步频",
            "今日训练", "训练内容", "训练安排", "训练动作", "力量训练", "训练日志", "训练日记", "课表", "训练结束", "结束"}
ALIASES = {
    "Pallof Press":"帕洛夫抗旋推", "帕洛夫推":"帕洛夫抗旋推", "抗旋转推":"帕洛夫抗旋推",
    "停顿卧推":"平板卧推", "暂停卧推":"平板卧推", "停顿深蹲":"杠铃深蹲", "暂停深蹲":"杠铃深蹲",
    "大剪刀下拉":"高位下拉", "悍马机大剪刀下拉":"高位下拉",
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
    "平板杠铃卧推":"平板卧推", "杠铃平板卧推":"平板卧推", "barbell bench press":"平板卧推",
    "窄握卧推":"窄距卧推", "窄握杠铃卧推":"窄距卧推", "窄距杠铃卧推":"窄距卧推",
    "close grip bench press":"窄距卧推", "close-grip bench press":"窄距卧推",
    "坐姿绳索划船":"坐姿划船", "绳索坐姿划船":"坐姿划船", "坐姿拉力器划船":"坐姿划船",
    "seated cable row":"坐姿划船", "seated cable rows":"坐姿划船",
    "肩关节外旋":"肩袖外旋", "肩外旋":"肩袖外旋", "肩袖肌群外旋":"肩袖外旋",
    "弹力带肩袖外旋":"弹力带外旋", "弹力带肩外旋":"弹力带外旋", "绳索侧平举（身后）":"身后绳索侧平举",
    "绳索身后侧平举":"身后绳索侧平举", "背后绳索侧平举":"身后绳索侧平举",
    "上斜哑铃反向飞鸟":"上斜俯卧哑铃反向飞鸟", "俯卧上斜哑铃反向飞鸟":"上斜俯卧哑铃反向飞鸟",
    "上斜凳俯卧哑铃反向飞鸟":"上斜俯卧哑铃反向飞鸟", "俯身哑铃反向飞鸟":"哑铃反向飞鸟",
    "barbell squat":"杠铃深蹲", "romanian deadlift":"罗马尼亚硬拉", "平板支撐":"平板支撑",
    "走路":"步行", "散步":"步行", "arm external rotation":"肩袖外旋", "rotator cuff external rotation":"肩袖外旋",
    "pull-up":"引体向上", "pull ups":"引体向上", "push-ups":"俯卧撑", "push up":"俯卧撑",
}
ALIAS_KEYS = {key(alias): key(name) for alias, name in ALIASES.items()}
SHORTHAND = re.compile(rf"(.+?)\s+({grammar.NUM})\s+/\s+(\d{{1,4}})\s+/\s+(\d{{1,4}})")


def _shortcut_hint(row):
    """Only unambiguous typed units and set order. Do not persist the input line."""
    if (not row.get("exerciseId") or row.get("failed") or row.get("invalid")
            or row.get("targets") or row.get("measure") != "reps"):
        return None
    raw = normalize("NFKC", row["text"]).lower()
    loads = re.findall(rf"{grammar.NUM}\s*({grammar.LOAD})", raw, re.I)
    facts = {}
    if row["weight"] and len(loads) == 1:
        facts["unit"] = "lb" if loads[0] in ("lb", "lbs", "磅") else "kg"
    pattern = rf"(?<![.\d])(\d+)\s*(组|次)?\s*{grammar.MULT}\s*(\d+)\s*(组|次)?(?![\d.])"
    parts = re.findall(pattern, raw)
    if len(parts) == 1:
        first, a, second, b = parts[0]
        order = "reps" if a == "次" or b == "组" else "sets"
        expected = [row["sets"], row["reps"]]
        if [int(first), int(second)] == (expected if order == "sets" else expected[::-1]):
            facts["notation"] = order
    if facts:
        return {**facts, **{k:row[k] for k in ("exerciseId", "weight", "sets", "reps")}}
    return None


def preview_request(data, exercises):
    """Opt-in shorthand is deliberately disjoint from ordinary units and per-set lists."""
    text, option = data.get("text"), data.get("shortcut")
    if "shortcut" in data and (not isinstance(option, dict) or set(option) != {"unit", "notation"}
            or option["unit"] not in ("kg", "lb") or option["notation"] not in ("sets", "reps")):
        raise ValueError("请核对速记单位和组次顺序。")
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ValueError(f"请填写一至 {MAX_TEXT} 字的训练文字。")
    exercises = list(exercises)
    names = {key(ex["name"]):ex["name"] for ex in exercises}
    lines, short = text.replace("\\n", "\n").splitlines(), []
    for i, line in enumerate(lines):
        if len(line) > 2400:
            raise ValueError(f"第 {i+1} 行过长，请按动作分行后再预览。")
        match = SHORTHAND.fullmatch(normalize("NFKC", line).strip())
        if not match:
            continue
        name, weight, first, second = match.groups()
        name = names.get(key(name)) or names.get(ALIAS_KEYS.get(key(name)))
        if (not name or not option or not int(first) or not int(second)):
            raise ValueError(f"第 {i+1} 行请核对动作、单位和组次，或改写为「卧推 60公斤 3组×5次」。")
        unit = "磅" if option["unit"] == "lb" else "公斤"
        a, b = ("组", "次") if option["notation"] == "sets" else ("次", "组")
        lines[i] = f"{name} {weight}{unit} {first}{a}×{second}{b}"
        short.append(i+1)
    result = parse_preview("\n".join(lines), data.get("kind"), exercises)
    result["shortcutLines"] = short
    result["shortcutHints"] = [_shortcut_hint(row) for row in result["rows"]]
    return result


def import_kind(kind):
    if kind not in ("plan", "actual"):
        raise ValueError("请选择导入计划或实际记录。")
    return kind


def base_row(line, text, name, exercise, role, kind):
    phase = ("work" if role in ("top","backoff") else role) or (
        "mobility" if exercise and exercise["kind"]=="活动度" else "work")
    return {"line":line, "text":text, "name":exercise["name"] if exercise else name,
            "exerciseId":exercise["id"] if exercise else None, "sets":1, "reps":1, "weight":0,
            "completedSets":int(kind == "actual"), "rest":None,"durationSeconds":None,"distanceMeters":None,
            "perSide":False,"phase":phase,"measure":"activity","failed":False,"notes":"",
            "phaseSource":"explicit" if role else "default",
            **({"setRole":role} if role in ("top","backoff") else {})}


def classify_blocks(rows):
    """Infer phases within contiguous movements only. Never borrow a different exercise's identity."""
    def identity(row):
        return row["exerciseId"] or key(row["name"])
    for _, block in groupby(rows, identity):
        items=list(block)
        if not items:
            continue
        # Use the same lower, ascending lead-in logic as the set editor. Two copies
        # suffice to establish a repeated working weight, even for a long block.
        samples=[]
        starts=[]
        for row in items:
            starts.append(len(samples))
            sample=dict(row, weight=row["weight"] if row["weight"] is not None else row["targets"]["weight"][0],
                        phaseOverride=row["phase"] if row["phaseSource"]=="explicit" else None)
            samples.extend([sample]*min(2,row["sets"]))
        if len(samples)<=100:
            phases=workout_sets.classify(samples)
            for row, pos in zip(items,starts):
                if row["phaseSource"]=="default" and phases[pos]=="warmup":
                    row.update(phase="warmup", phaseSource="inferred")
    # A cuff drill is its own warmup exercise. Explicit work always wins.
    for index, row in enumerate(rows):
        if row["phaseSource"] != "default":
            continue
        if row["exerciseId"] == 83 or (
                row["exerciseId"] in (47, 60) and row["weight"] == 0 and
                any(x["exerciseId"] in (4, 7, 28, 30, 40, 16, 15) for x in rows[index+1:])):
            row.update(phase="warmup", phaseSource="inferred")


def parse_preview(text, kind, exercises, *, reference_day=None):
    kind=import_kind(kind)
    if not isinstance(text, str) or len(text) > MAX_TEXT or not text.strip():
        raise ValueError(f"请填写一至 {MAX_TEXT} 字的训练文字。")
    by_name={key(exercise["name"]):exercise for exercise in exercises}
    rows, warnings=[], []
    current, role, pending = "", None, None
    heading_role, block_role = None, None
    carry_side, carry_unloaded = False, False
    session_date, title, explicit_kind = None, "", None
    year = (reference_day or date.today()).year

    def lookup(name):
        lookup_key=key(name)
        return by_name.get(lookup_key) or by_name.get(ALIAS_KEYS.get(lookup_key))

    def append(row):
        if row["exerciseId"] is None:
            row["warning"]=row.get("warning") or ("未匹配到动作，请选择已有动作或添加新动作。" if row["name"]
                                                     else "缺少动作名称，请选择对应动作。")
            warnings.append({"line":row["line"],"text":row["text"],"message":row["warning"]})
        rows.append(row)
        if len(rows)>MAX_ROWS:
            raise ValueError(f"一次最多导入 {MAX_ROWS} 条动作安排。")

    def finish_pending():
        nonlocal pending
        if pending is not None:
            append(pending)
            pending=None

    def attach(line, original, note, fields):
        if not rows or pending or key(rows[-1]["name"])!=key((lookup(current) or {}).get("name",current)):
            warnings.append(dict(line=line,text=original,message="没有可关联的上一组，请检查说明的位置。"))
            return
        row=rows[-1]
        for field, values in fields.items():
            previous=row.get("targets",{}).get(field)
            if previous is None and row.get(field) is not None:
                previous=[row[field]]
            if previous is not None and values != previous:
                warnings.append(dict(line=line, text=original, message="与上一组的休息或强度冲突，已保留先写的数值。"))
                return
        if "effort" in fields and row["sets"]>1 and grammar.LAST_SET.search(note):
            row["sets"]-=1
            row["completedSets"]=min(row["completedSets"],row["sets"])
            row=dict(row,line=line,text=original,sets=1,completedSets=int(kind=="actual"),notes="")
            if "targets" in row:
                row["targets"]=row["targets"].copy()
            append(row)
        grammar.annotate(row,fields,kind)
        if note:
            row["notes"]=" · ".join(filter(None,[row["notes"], note]))[:500]
            if kind=="actual" and grammar.FAILURE.search(note):
                if row["sets"]>1 and grammar.LAST_SET.search(note):
                    row["sets"]-=1
                    row["completedSets"]=row["sets"]
                    row["notes"]=""
                    row=dict(row,line=line,text=original,sets=1,notes=note)
                    append(row)
                row.update(failed=True,completedSets=0)

    for line, original, raw in grammar.segments(text):
        if not raw:
            continue
        stamp,caption,raw=grammar.header(raw,year)
        if stamp:
            if session_date and session_date!=stamp:
                raise ValueError("检测到多个训练日期，请按天分别导入。")
            session_date=stamp
        if caption:
            title=caption[:120].replace("+","＋")
        label = grammar.ACTUAL_LABEL.match(raw) or grammar.PLAN_LABEL.match(raw)
        if label:
            new_kind="actual" if grammar.ACTUAL_LABEL.match(raw) else "plan"
            if explicit_kind and new_kind!=explicit_kind:
                raise ValueError("请将训练计划和实际记录分开导入。")
            explicit_kind=new_kind
            raw=raw[label.end():].strip(" :")
        if not raw or raw.strip(" :") in HEADINGS:
            if raw.strip(" :")=="步频":
                warnings.append(dict(line=line,text=original,message="只有步频标题，未记录具体次数或时间。"))
            continue
        # Notes, stand-alone RPE and rest belong to the preceding prescription.
        matches=list(grammar.GROUP.finditer(raw))
        if not matches and (grammar.NOTE.match(raw) or grammar.REST_ONLY.fullmatch(raw)
                            or re.match(r"^\(\s*(?:rpe|主观强度|休息|组间|@)",raw,re.I)):
            try:
                note,fields=grammar.annotations(raw)
                attach(line,original,note,fields)
            except ValueError as exc:
                warnings.append(dict(line=line,text=original,message=str(exc)))
            continue
        distance=grammar.DISTANCE.search(raw) if not matches else None
        timing=grammar.STANDALONE_TIME.search(raw,distance.end() if distance else 0) if not matches else None
        first=matches[0] if matches else distance or timing
        prefix=raw[:first.start()] if first else raw
        name,stated=grammar.section(prefix)
        unknown=name.endswith("负重待填")
        if unknown:
            name=name.removesuffix("负重待填").strip()
            name,stated=grammar.section(name)
        if stated == "main":
            # 主项 names a movement, not a formal set. Its own lead-in is still eligible.
            role = heading_role = block_role = stated = None
            if not name and not first:
                continue
        if stated and not name and not first:
            # A heading followed by a name scopes the section. A heading followed
            # by numbers scopes only the current movement.
            role=stated
            heading_role=stated if stated not in ("top","backoff") else None
            block_role=None
            if pending:
                pending.update(phase=stated if stated in ("warmup","mobility") else "work",phaseSource="explicit")
            continue
        both_sides=name.endswith(("每侧", "每边", "单侧"))
        if both_sides:
            name=name[:-2].strip()
        unloaded="空杆" in name
        name=name.replace("空杆","").replace("自重","").strip()
        if name=="徒手" and current:
            name=""
        if name:
            if pending is not None and key(name)==key(current) and first:
                pending=None
            finish_pending()
            if heading_role:
                block_role=heading_role
            if stated:
                role=stated
                block_role=None
            elif key(name)!=key(current) or role in ("top","backoff"):
                role=block_role
            # Every movement, including one outside the catalog, owns its following lines.
            current=name
            carry_side=both_sides and not first
            carry_unloaded=unloaded and not first
        elif stated:
            role=stated
            block_role=None
        heading_role=None
        exercise=lookup(current)
        template=base_row(line,original,current,exercise,role,kind)
        variant = training_sheet.VARIANT_NAMES.get(current)
        if variant and template["exerciseId"] == variant[0]:
            template["technique"] = {"variant": variant[1]}
        if unknown:
            template["weightUnknown"] = True
        if not first:
            if re.search(rf"\d\s*{grammar.LOAD}|{grammar.MULT}\s*\d|\d\s*(?:组|次)\s*$",raw,re.I):
                append(dict(template,warning="组次不完整，请检查重量单位和乘号。",exerciseId=None,invalid=True))
                current,role="",None
                continue
            pending=template
            continue
        pending=None
        try:
            if re.search(r"[-−]\s*$",prefix) or re.search(r"\d\s*%", prefix):
                raise ValueError("请用非负的公斤或磅数填写负重，百分比请先换算。")
            if matches:
                parsed=grammar.quantities(template,matches,raw,kind)
            else:
                meters=grammar.distance_value(distance) if distance else None
                duration=number(grammar.seconds(timing.group()),"训练计时",.01,86400) if timing else None
                remaining,fields=grammar.annotations(raw[(timing or distance).end():])
                failed=kind=="actual" and bool(grammar.FAILURE.search(remaining))
                parsed=[dict(template,distanceMeters=meters,durationSeconds=duration,notes=remaining[:500],
                             measure="seconds" if duration else "activity",failed=failed,
                             completedSets=1 if kind=="actual" and not failed else 0)]
                grammar.annotate(parsed[0],fields,kind)
        except ValueError as exc:
            parsed=[dict(template,warning=str(exc),exerciseId=None,invalid=True)]
        for row in parsed:
            if both_sides or carry_side:
                row["perSide"]=True
            if (unloaded or carry_unloaded) and not row["weight"]:
                row["notes"]=("空杆，重量未注明。 "+row["notes"]).strip()[:500]
            append(row)
    finish_pending()
    classify_blocks(rows)
    has_ranges=any(any(len(span)>1 for span in row.get("targets",{}).values()) for row in rows)
    return {"rows":rows, "warnings":warnings, "date":session_date, "title":title,
            "suggestedKind":explicit_kind or ("plan" if has_ranges and not any(r["failed"] for r in rows) else None)}


def _store_prescriptions(db, uid, store, workouts, individual):
    """Use the set editor's storage model. A new movement always starts a fresh group."""
    if not individual:
        return [store.write(db, uid, "workouts", "POST", None, row)["id"] for row in workouts]
    if sum(w["sets"] for w in workouts) > 500:
        raise ValueError("一次最多导入五百组，请拆分后导入。")
    ids = []
    for _, block in groupby(workouts, lambda w: w["exerciseId"]):
        group = db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (?)", (uid,)).lastrowid
        position = 0
        for row in block:
            for index in range(row["sets"]):
                position += 1
                if position > 100:
                    raise ValueError("单个动作一次最多一百组，请分开导入。")
                entry = dict(row, sets=1, completedSets=int(index < row["completedSets"]))
                ident = store.write(db, uid, "workouts", "POST", None, entry)["id"]
                db.execute("INSERT INTO workout_set_members VALUES (?,?,?,?)",
                           (ident, group, position, entry.get("phase", "work")))
                ids.append(ident)
    return ids


def apply_batch(db, uid, data, store, validate_day):
    """Caller wraps registration, workouts and the idempotency receipt in one transaction."""
    from .store import EXERCISES, prepare_workout

    kind = import_kind(data.get("kind"))
    selected = validate_day(data.get("date"))
    if kind == "actual" and selected > date.today().isoformat():
        raise ValueError("实际训练不能记在未来日期。")
    if data.get("confirm") is not True:
        raise ValueError("请确认预览里的动作后再导入。")
    rows = data.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError(f"单次导入需包含一至 {MAX_ROWS} 条动作。")
    workouts = []
    fields = ("exerciseId", "newExercise", "sets", "reps", "weight", "rest", "durationSeconds",
              "distanceMeters", "phase", "measure", "perSide", "notes", "failed", "setRole", "targets",
              "technique", "side", "weightUnknown")
    for row in rows:
        if not isinstance(row, dict) or row.get("invalid"):
            raise ValueError("请修正无法解析的训练内容，或取消选中该行。")
        if "newExercise" in row:
            if row.get("exerciseId") is not None:
                raise ValueError("请选择已有动作或确认新增其中一种。")
        elif type(row.get("exerciseId")) is not int:
            raise ValueError("请匹配已有动作、确认新增或取消选中该行。")
        workout = {field: row[field] for field in fields if field in row}
        workout.update(date=selected, completedSets=row.get("completedSets", 0) if kind == "actual" else 0)
        if kind == "plan":
            workout["failed"] = False
        elif "effort" in row:
            workout["effort"] = row["effort"]
        if isinstance(workout.get("targets"), dict):
            for field in ("weight", "reps", "durationSeconds"):
                if field in workout["targets"] and workout.get(field) in (None, ""):
                    raise ValueError("区间不能直接记为实做值，请补填实际重量、次数或用时。")
        workouts.append(workout)
    individual = data.get("individualSets", any(w.get("setRole") or w.get("targets") for w in workouts))
    if type(individual) is not bool:
        raise ValueError("分组方式无效。")
    hints = data.get("shortcutHints", [])
    if not isinstance(hints, list) or hints and len(hints) != len(rows):
        raise ValueError("请重新核对导入单位。")
    signature_fields = [kind, individual, workouts]
    if hints and "requestId" in data:
        signature_fields.append(hints)
    signature = hashlib.sha256(json.dumps(signature_fields, sort_keys=True, ensure_ascii=False)
                               .encode("utf-8")).hexdigest()
    request_key = data.get("requestId", signature)
    if not isinstance(request_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request_key):
        raise ValueError("导入请求编号无效，请重新预览。")
    existing = db.execute("SELECT signature,record_ids FROM workout_imports WHERE user_id=? AND request_key=?",
                          (uid, request_key)).fetchone()
    if existing:
        if existing["signature"] != signature:
            raise ValueError("导入内容已改变，请重新预览后确认。")
        return {"ok": True, "created": 0, "ids": workout_sets.proof(db, uid, "import", request_key, json.loads(existing["record_ids"])), "alreadyImported": True}
    for row in workouts:
        if "newExercise" in row:
            row["exerciseId"] = exercise_catalog.register(db, uid, row.pop("newExercise"), EXERCISES, ALIAS_KEYS)
    catalog = store.exercise_map(db, uid)
    prepared = [prepare_workout(row, catalog=catalog) for row in workouts]
    if kind == "plan":
        records = store.records(db, uid, "workouts", selected, selected)
        prior = training_sheet.duplicate(db, uid, records, prepared)
        if prior:
            return dict(ok=True, created=0, ids=prior, alreadyImported=True)
    ids = _store_prescriptions(db, uid, store, prepared, individual)
    if kind == "plan" and data.get("title"):
        training_sheet.label(db, ids, data["title"], "day" if not records else "p" + request_key[:24])
    workout_sets.proof(db, uid, "import", request_key, ids, save=True)
    if hints and kind == "actual":
        from . import shortcuts
        shortcuts.remember_import(db, uid, prepared, ids, individual, hints)
    db.execute("INSERT INTO workout_imports VALUES (?,?,?,?)", (uid, request_key, signature, json.dumps(ids)))
    return {"ok": True, "created": len(ids), "ids": ids}
