"""下一练草案与经确认的本机深蹲记录。"""
from datetime import date, timedelta
from hashlib import sha256
import json
from math import ceil
import re
from unicodedata import normalize

from . import planning, training_planner
from .formulas import number


SQUAT_EXERCISES = {1, 13, 27}
PHASES = ("descent", "hold", "ascent")
PLAN_FIELDS = ("sets", "reps", "weight", "measure", "durationSeconds", "distanceMeters", "minutes", "phase", "rest", "perSide")
FATIGUE_LIMIT = 8
MINUTES_RANGE = (5, 180)
PART_OPTIONS = [{"id": key, "name": name} for key, name in training_planner.BODY_PARTS.items()]
LEG_PARTS = ("quadriceps", "hamstrings", "calves")
PART_TERMS = {
    "chest": ("胸大肌", "胸肌", "胸部", "胸"),
    "back": ("背阔肌", "上背", "背部", "背肌", "背"),
    "shoulders": ("三角肌", "肩膀", "肩部", "肩"),
    "biceps": ("肱二头肌", "二头肌", "二头"),
    "triceps": ("肱三头肌", "三头肌", "三头"),
    "forearms": ("前臂", "握力"),
    "core": ("核心", "腹肌", "腹部", "腹"),
    "glutes": ("臀大肌", "臀部", "臀肌", "臀"),
    "quadriceps": ("股四头肌", "大腿前侧", "大腿前面", "大腿前"),
    "hamstrings": ("腘绳肌", "大腿后侧", "大腿后面", "大腿后"),
    "calves": ("小腿", "腓肠肌", "比目鱼肌"),
    "aerobic": ("有氧耐力", "有氧", "跑步", "心肺"),
    "mobility": ("活动度", "拉伸", "灵活性"),
}
PART_ALIASES = {word: (key,) for key, words in PART_TERMS.items() for word in words}
PART_ALIASES.update({"腿": LEG_PARTS, "腿部": LEG_PARTS, "大腿": LEG_PARTS[:2],
                     "手臂": ("biceps", "triceps"), "胳膊": ("biceps", "triceps"),
                     "下肢": (*LEG_PARTS, "glutes")})
PART_PATTERN = re.compile("|".join(sorted(PART_ALIASES, key=len, reverse=True)))
NEGATED = re.compile(r"(?:不(?:要|想|打算|用|练|做)?|别|避开|跳过|除去|除了)\s*(?:练|做)?\s*$")
NUMBER = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百]+)"
MINUTES = re.compile(rf"(?P<amount>{NUMBER})\s*分钟")
HOURS = re.compile(rf"(?P<amount>{NUMBER}|半)\s*个?\s*(?P<half>半)?\s*(?:小时|钟头)(?:\s*(?P<extra>{NUMBER})\s*分钟|(?P<suffix>半))?")
TIME_RANGE = re.compile(rf"{NUMBER}\s*(?:分钟?|小时)?\s*(?:到|至|[-~～—–－或])\s*{NUMBER}\s*(?:分钟?|小时)")
FATIGUE_PREFIX = r"(?:疲劳(?:度|感)?|疲惫|累)\s*(?:大概|大约|差不多|约|有|为|是)?\s*[:：]?\s*"
FATIGUE = re.compile(rf"{FATIGUE_PREFIX}(?P<amount>{NUMBER})(?![\d.])(?:\s*(?:分(?!钟)|级)|\s*/\s*10(?!\d))?")
FATIGUE_RANGE = re.compile(rf"{FATIGUE_PREFIX}{NUMBER}\s*(?:分|级)?\s*(?:到|至|[-~～—–－或])\s*{NUMBER}\s*(?:分|级)?")
FEELINGS = {"一点也不累": 1, "不是很累": 3, "没有很累": 3, "并没有很累": 3, "没那么累": 3,
            "不算太累": 3, "不算很累": 3, "不怎么累": 2, "不太累": 2, "不累": 1, "并不累": 1, "没觉得累": 1,
            "精神不错": 2, "状态不错": 2, "有点累": 4, "稍微有点累": 4, "稍微累": 4,
            "比较累": 7, "挺累": 7, "很累": 9, "特别累": 9, "非常累": 9, "太累": 9, "累死了": 9}
FEELING_PATTERN = re.compile("|".join(sorted(FEELINGS, key=len, reverse=True)))
FEELING_NEGATED = re.compile(r"(?:不|没有|没)(?:觉得|算|太|那么|是|怎么|到)?\s*$")
TEXT_FILLER = re.compile(r"(?:今天|这次|我|想要|想|打算|主要|重点|训练|练一练|练练|练|安排|做|大概|大约|左右|约|有|还|只|了|的|和|及|跟|与|再|加|并|\W)+")


def _preferences(data):
    data = {} if data is None else data
    if not isinstance(data, dict) or any(key not in ("parts", "fatigue", "minutes") for key in data):
        raise ValueError("请核对本次训练条件。")
    parts = data.get("parts", [])
    if (not isinstance(parts, list) or len(parts) > len(PART_OPTIONS)
            or any(not isinstance(part, str) or part not in training_planner.BODY_PARTS for part in parts)
            or len(parts) != len(set(parts))):
        raise ValueError("请选择不重复的训练部位。")
    result = {"parts": parts.copy()}
    for key, label, bounds in (("fatigue", "本次疲劳", (1, 10)), ("minutes", "可用分钟数", MINUTES_RANGE)):
        value = data.get(key)
        if value is not None and type(value) is not int:
            raise ValueError(label + "应填写整数。")
        result[key] = None if value is None else number(value, label, *bounds, integer=True)
    return result


def _text_number(value):
    if value == "半":
        return .5
    if value[0].isdigit():
        return float(value)
    if re.search(r"[一二两三四五六七八九]{2}", value):
        return float("nan")
    digits = dict(zip("零〇一二两三四五六七八九", (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))
    if all(char in digits for char in value):
        return int("".join(str(digits[char]) for char in value))
    total, units = 0, None
    for char in value:
        if char in digits:
            units = digits[char]
        else:
            total += (1 if units is None else units) * {"十": 10, "百": 100}[char]
            units = None
    return total + (units or 0)


def parse_preferences(raw):
    """Interpret short session notes in memory. Ambiguous fields stay blank for review."""
    if not isinstance(raw, str) or len(raw) > 300:
        raise ValueError("请输入三百字以内的训练描述。")
    line = normalize("NFKC", raw)
    remaining = list(line)
    result = _preferences(None)
    uncertain = False

    def consume(match):
        remaining[match.start():match.end()] = " " * len(match.group())

    time_ranges = list(TIME_RANGE.finditer(line))
    for match in time_ranges:
        consume(match)
    times = []
    for match in HOURS.finditer("".join(remaining)):
        times.append(_text_number(match["amount"]) * 60 + (30 if match["half"] or match["suffix"] else 0)
                     + (_text_number(match["extra"]) if match["extra"] else 0))
        consume(match)
    for match in MINUTES.finditer("".join(remaining)):
        times.append(_text_number(match["amount"]))
        consume(match)
    fatigue = []
    fatigue_ranges = list(FATIGUE_RANGE.finditer("".join(remaining)))
    for match in fatigue_ranges:
        consume(match)
    for match in FATIGUE.finditer("".join(remaining)):
        fatigue.append(_text_number(match["amount"]))
        consume(match)
    for match in FEELING_PATTERN.finditer("".join(remaining)):
        if FEELING_NEGATED.search(line[:match.start()]):
            uncertain = True
            continue
        fatigue.append(FEELINGS[match.group()])
        consume(match)
    for key, values, bounds in (("minutes", times, MINUTES_RANGE), ("fatigue", fatigue, (1, 10))):
        unique = set(values)
        if unique:
            value = next(iter(unique))
            if len(unique) == 1 and bounds[0] <= value <= bounds[1] and int(value) == value:
                result[key] = int(value)
            else:
                uncertain = True
    if time_ranges:
        result["minutes"] = None
        uncertain = True
    if fatigue_ranges:
        result["fatigue"] = None
        uncertain = True

    negating_group = False
    previous_end = 0
    for match in PART_PATTERN.finditer("".join(remaining)):
        between = line[previous_end:match.start()]
        carried_negation = negating_group and re.fullmatch(r"\s*(?:和|跟|及|与|、)?\s*", between)
        negating_group = bool(carried_negation or NEGATED.search(between))
        previous_end = match.end()
        if negating_group or re.match(r"(?:疼|痛|闷|软|酸|疼痛|发麻|景|包)", line[match.end():]):
            uncertain = True
            continue
        result["parts"].extend(PART_ALIASES[match.group()])
        consume(match)
    result["parts"] = list(dict.fromkeys(result["parts"]))
    return {"preferences": result, "unparsed": uncertain or bool(TEXT_FILLER.sub("", "".join(remaining)).strip())}


def video_timing(value, reps):
    if not isinstance(value, dict) or value.get("source") not in ("video", "manual"):
        raise ValueError("请选择有效的训练节奏来源。")
    segments = value.get("segments")
    if not isinstance(segments, list) or len(segments) != reps or not 1 <= reps <= 100:
        raise ValueError("逐次节奏必须对应本组的实际次数。")
    cleaned = []
    for segment in segments:
        if not isinstance(segment, dict) or set(segment) != set(PHASES):
            raise ValueError("每次动作须包含下蹲、停顿和起身三段。")
        if any(value is not None and type(value) not in (int, float) for value in segment.values()):
            raise ValueError("节奏时长须填写数字秒数。")
        cleaned.append({phase: None if segment[phase] is None else number(segment[phase], "节奏秒数", 0, 60)
                        for phase in PHASES})
    return {"source": value["source"], "segments": cleaned}


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def _request_key(kind, data):
    request_id = data.get("requestId")
    if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", request_id):
        raise ValueError("确认编号无效，请重新打开草案后确认。")
    return f"{kind}/{request_id}"


def _previous_result(db, uid, key, signature):
    entry = db.execute("SELECT signature,record_ids FROM workout_imports WHERE user_id=? AND request_key=?",
                       (uid, key)).fetchone()
    if entry is None:
        return None
    if entry["signature"] != signature:
        raise ValueError("确认内容已变化，请重新打开草案后提交。")
    return {"ok": True, "ids": json.loads(entry["record_ids"]), "repeated": True}


def _record_result(db, uid, key, signature, ids):
    db.execute("INSERT INTO workout_imports VALUES (?,?,?,?)", (uid, key, signature, json.dumps(ids)))
    return {"ok": True, "ids": ids, "repeated": False}


def confirm_squat(db, uid, store, data):
    """Caller holds the write transaction. No original video or tracking data is stored."""
    from .store import day

    if data.get("confirm") is not True:
        raise ValueError("核对次数和节奏后，再确认保存实际训练。")
    selected = day(data.get("date"))
    if selected > date.today().isoformat():
        raise ValueError("实际训练不能记在未来日期。")
    exercise = data.get("exerciseId")
    if type(exercise) is not int or exercise not in SQUAT_EXERCISES:
        raise ValueError("请选择一种受支持的深蹲动作。")
    reps = number(data.get("reps"), "次数", 1, 100, True)
    workout = {"date": selected, "exerciseId": exercise, "sets": 1, "completedSets": 1, "reps": reps,
               "weight": number(data.get("weight", 0), "训练重量", 0, 1200), "phase": "work", "measure": "reps",
               "videoTiming": video_timing(data.get("videoTiming"), reps)}
    for key, label in (("effort", "主观强度"), ("fatigue", "主观疲劳")):
        if data.get(key) is not None:
            workout[key] = number(data[key], label, 1, 10, key == "fatigue")
    if exercise == 13 and workout["weight"]:
        raise ValueError("徒手深蹲的外加负重应为零，请核对深蹲类型。")
    signature = _digest(workout)
    key = _request_key("深蹲节奏", data)
    existing = _previous_result(db, uid, key, signature)
    if existing is not None:
        return existing
    record = store.write(db, uid, "workouts", "POST", None, workout)
    return _record_result(db, uid, key, signature, [record["id"]])


def _latest_actual(history, exercise_id):
    rows = [row for row in history if row["exerciseId"] == exercise_id]
    if not rows:
        return None
    latest = max(row["date"] for row in rows)
    completed = [row for row in rows if row["date"] == latest]
    reps = {row["reps"] for row in completed if row.get("measure", "reps") == "reps"}
    weight = max((row["weight"] for row in completed if row.get("measure", "reps") == "reps"), default=None)
    elapsed = [row["durationSeconds"] for row in completed if row.get("durationSeconds") is not None]
    return {"date": latest, "sets": sum(row["completedSets"] for row in completed),
            "reps": next(iter(reps)) if len(reps) == 1 else None, "weight": weight,
            "durationSeconds": elapsed[0] if elapsed and len(set(elapsed)) == 1 else None}


def _option(row, actual, recovery, seasoned, reported_fatigue=False):
    record = row.get("id")
    baseline = {key: row[key] for key in PLAN_FIELDS if row.get(key) is not None}
    if record is None and row.get("notes"):
        baseline["notes"] = row["notes"]
    proposal = dict(baseline)
    reasons = [row["reason"]] if record is None else []
    if row.get("phase") == "warmup":
        # Keep preparation movements distinct from the previous working dose.
        actual = None
        reasons.append("沿用计划中的热身安排，热身不计入正式训练量。")
    if actual and actual["sets"] < proposal["sets"]:
        proposal["sets"] = actual["sets"]
        reasons.append(f"上次同动作实际完成 {actual['sets']} 组，按已完成的量重新起步。")
    if (recovery["status"] == "cautious" or reported_fatigue) and row.get("phase", "work") == "work":
        before = dict(proposal)
        if proposal.get("measure") == "seconds":
            duration = actual and actual["durationSeconds"]
            cap = max(1, round(duration * .8, 2)) if duration else 600
            proposal["durationSeconds"] = min(proposal["durationSeconds"], cap)
            if "minutes" in proposal:
                proposal["minutes"] = round(proposal["durationSeconds"] / 60, 2)
        else:
            set_cap = max(1, actual["sets"] - 1) if actual else 2 if seasoned else 1
            proposal["sets"] = min(proposal["sets"], set_cap)
            if actual and actual["weight"]:
                proposal["weight"] = min(proposal["weight"], int(actual["weight"] * 9) / 10)
        if proposal != before:
            reasons.append("按近期实际训练和恢复记录减量。" if recovery["status"] == "cautious"
                           else "按本次填写的较高疲劳减量。")
    if not reasons:
        reasons.append("当前资料支持沿用已排的安排。")
    return {"key": f"p{record}" if record is not None else f"e{row['exerciseId']}", "recordId": record,
            "exerciseId": row["exerciseId"], "name": row["name"], "planned": baseline if record is not None else None,
            **{field: row[field] for field in ("targets", "setRole", "setGroup", "setIndex") if record and field in row},
            "actual": actual, "proposal": proposal, "reasons": reasons, "canApply": record is None or proposal != baseline}


def _automatic_context(state, active, last, recovery, config):
    goals = [name for name in state["profile"].get("goals", []) if name in training_planner.GOAL_BY_LEGACY]
    planner_goal = training_planner.GOAL_BY_ID.get(config["goal"])
    effective = planner_goal or (training_planner.GOAL_BY_LEGACY[goals[0]] if goals else None)
    goal = {key: effective[key] for key in ("id", "name")} if effective else None
    if goal and goal["id"] == "movement-specialty":
        specialty = next((row["name"] for row in state["exercises"] if row["id"] == config["specialtyExerciseId"]), None)
        if specialty:
            goal["specialtyExerciseName"] = specialty
    sessions = []
    for session in recovery["evidence"]["sessions"]:
        exercises = list(dict.fromkeys(row["name"] for row in active if row["date"] == session["date"]))
        sessions.append({**session, "exercises": exercises})
    return {"goal": goal, "goals": goals, "goalSource": "planner" if planner_goal else "profile" if effective else None,
            "lastSessionDate": last.isoformat() if last else None, "recentSessions": sessions}


def _exercise_parts(state):
    return {row["id"]: training_planner._parts_for(row) for row in state["exercises"]}


def _session_candidates(state, target, planned, parts, config, effective_goal, manual_fatigue):
    regions = _exercise_parts(state)
    matching = [row for row in planned if any(part in regions[row["exerciseId"]] for part in parts)]
    covered = {part for row in matching for part in regions[row["exerciseId"]]}
    uncovered = [part for part in parts if part not in covered]
    if not uncovered:
        return matching, None
    # Use the planner's normal equipment, goal, and working-history rules with a one-session split.
    one_session = {**config, "split": "custom", "customDays": [uncovered]}
    if not effective_goal:
        one_session["goal"] = "consistency"
    session_profile = {**state["profile"], "trainingPlanner": one_session}
    occupied = {row["exerciseId"] for row in state["workouts"] if row["date"] == target
                and row.get("phase", "work") != "warmup" and not row.get("failed")}
    draft = training_planner.recommend({**state, "profile": session_profile}, target,
                                       manual_fatigue=manual_fatigue)["draft"]
    matching.extend(row for row in draft["workouts"] if row["date"] == target and row["exerciseId"] not in occupied)
    return matching, draft["method"]


def _rest_seconds(proposal):
    return proposal.get("rest", 60 if proposal.get("phase") == "mobility" else 90)


def _estimated_seconds(proposal):
    exercise = proposal.get("durationSeconds") or (proposal.get("minutes") or 0) * 60
    if not exercise:
        exercise = max(30, 5 * proposal["reps"])
    if proposal.get("perSide"):
        exercise *= 2
    sets = proposal["sets"]
    return exercise * sets + _rest_seconds(proposal) * (sets - 1)


def _estimated_minutes(proposal):
    return ceil((60 + _estimated_seconds(proposal)) / 60)


def _estimate_grouped_sets(options):
    """Charge setup once and rest between sets, rounding only the cumulative minutes."""
    elapsed = {}
    for option in options:
        group = option.get("setGroup")
        if group is None:
            continue
        previous, transition = elapsed.get(group, (0, 60))
        proposal = option["proposal"]
        seconds = previous + transition + _estimated_seconds(proposal)
        option["estimatedMinutes"] = ceil(seconds / 60) - ceil(previous / 60)
        elapsed[group] = seconds, _rest_seconds(proposal)


def _time_limit(options, minutes):
    if minutes is None:
        return options
    slots = []
    omitted = set()
    for option in options:
        full = option["proposal"]
        group = option.get("setGroup")
        if group is not None:
            # A calendar set is indivisible. Never jump over a lead-in to reach a later heavy set.
            cost = option["estimatedMinutes"]
            if group in omitted or cost > minutes:
                omitted.add(group)
            else:
                slots.append((option, full, cost))
                minutes -= cost
            continue
        minimum = {**full, "sets": 1}
        if not slots and _estimated_minutes(minimum) > minutes and full.get("measure") == "seconds":
            duration = (minutes - 1) * 60 // (2 if full.get("perSide") else 1)
            minimum["durationSeconds"] = duration
            if "minutes" in full:
                minimum["minutes"] = round(duration / 60, 2)
        cost = _estimated_minutes(minimum)
        if cost <= minutes:
            slots.append((option, minimum, cost))
            minutes -= cost
    result = []
    for option, proposal, cost in slots:
        if option.get("setGroup") is not None:
            result.append(option)
            continue
        full = option["proposal"]
        for sets in range(proposal["sets"] + 1, full["sets"] + 1):
            updated = {**proposal, "sets": sets}
            if _estimated_minutes(updated) > minutes + cost:
                break
            proposal = updated
        minutes += cost - _estimated_minutes(proposal)
        if proposal != full:
            option = {**option, "proposal": proposal, "canApply": proposal != option["planned"],
                      "reasons": [*option["reasons"], "按本次可用时长缩减组数或动作时长。"]}
        result.append(option)
    return result


def preview(state, selected, preferences=None):
    preferences = _preferences(preferences)
    if preferences["minutes"] is None and state.get("profile",{}).get("sessionMinutes"):
        preferences["minutes"]=state["profile"]["sessionMinutes"]
    today = date.fromisoformat(state["today"])
    start = max(today, date.fromisoformat(selected))
    if start > today + timedelta(days=90):
        raise ValueError("下一练的起始日期应在未来九十天内。")
    active = training_planner.working_rows(state["workouts"], today.isoformat())
    last = max((date.fromisoformat(row["date"]) for row in active), default=None)
    pending_today = [row for row in state["workouts"] if row["date"] == state["today"]
                     and row["completedSets"] < row["sets"] and not row.get("failed")]
    if last is not None and not (pending_today and start == today):
        start = max(start, last + timedelta(days=1))
    upcoming = [row for row in state["workouts"] if row["date"] >= start.isoformat()
                and not row["completedSets"] and not row.get("failed")]
    if start == today and pending_today:
        upcoming = pending_today
    note = ""
    recovery = training_planner.readiness(active, state["metrics"], today.isoformat())
    seasoned = planning.has_experience(state["profile"].get("experience", ""))
    config = training_planner.settings(state["profile"])
    context = _automatic_context(state, active, last, recovery, config)
    manual_fatigue = (preferences["fatigue"] or 0) >= FATIGUE_LIMIT
    parts = preferences["parts"]
    method = None
    if upcoming:
        target = min(row["date"] for row in upcoming)
        candidates = [row for row in upcoming if row["date"] == target]
        missing = []
        note = "沿用日历中最近的一次既有计划日期。"
    else:
        frequency = len(config["customDays"]) if config["split"] == "custom" else state["profile"].get("trainingDays")
        if last is not None and frequency:
            start = max(start, last + timedelta(days=max(1, 7 // frequency)))
            note = f"上次完成训练在 {last.isoformat()}，按每周 {frequency} 天的频率安排。"
        target = start.isoformat()
        candidates, missing = [], []
    if parts:
        candidates, method = _session_candidates(state, target, candidates, parts, config, context["goal"], manual_fatigue)
    elif not upcoming:
        draft = training_planner.recommend(state, target, manual_fatigue=manual_fatigue)["draft"]
        method = draft["method"]
        existing = {(row["date"], row["exerciseId"]) for row in state["workouts"]}
        candidates = [row for row in draft["workouts"] if (row["date"], row["exerciseId"]) not in existing]
        if candidates:
            target = min(row["date"] for row in candidates)
        missing = draft["missing"]
    options = [_option(row, _latest_actual(active, row["exerciseId"]), recovery, seasoned, manual_fatigue)
               for row in candidates if row["date"] == target]
    if parts:
        regions = _exercise_parts(state)
        options.sort(key=lambda option: min(parts.index(part) for part in regions[option["exerciseId"]] if part in parts))
    started = {row["id"]: row for row in pending_today if row["completedSets"]}
    for item in options:
        prior = started.get(item["recordId"])
        if prior:
            item.update(proposal={**item["planned"], "sets": prior["sets"] - prior["completedSets"]},
                        reasons=["仅列出剩余组，已完成的记录保持不变。"], canApply=False)
    _estimate_grouped_sets(options)
    options = _time_limit(options, preferences["minutes"])
    regions = _exercise_parts(state)
    for item in options:
        if item["recordId"] in started:
            item["canApply"] = False
        item["parts"] = [training_planner.BODY_PARTS[k] for k in regions[item["exerciseId"]]]
        item["restSeconds"] = _rest_seconds(item["proposal"])
    if method and method["active"] in ("interval","block") and not any(
            item["proposal"].get("notes") and item["proposal"].get("durationSeconds",0)>=1200 for item in options):
        method = {**method, "name":"基础安排", "active":"base", "reason":"可用时长或项目不足，本次按平稳节奏安排。"}
        for option in options:
            if not option["planned"] and option["proposal"].pop("notes",None):
                option["reasons"] = [method["reason"]]
    if method and method["active"]=="circuit" and sum(bool(x["proposal"].get("notes")) for x in options)<2:
        method = {**method, "name":"基础安排", "active":"base", "reason":"本次未保留两项可轮换动作，改为常规分组。"}
        for option in options:
            if not option["planned"] and option["proposal"].pop("notes",None):
                option["reasons"] = [method["reason"]]
    reference = None
    if upcoming and method is None and config.get("method"):
        template = training_planner.recommend(state, target)["draft"]["method"]
        reference = {**template, "reason": "仅供对照，已保存的计划优先。" + template["reason"]}
    if method and upcoming:
        method = {**method, "reason":"保留日历计划，仅对新增动作应用方法。"+method["reason"]}
    for option in options:
        if option.get("setGroup") is None:
            option["estimatedMinutes"] = _estimated_minutes(option["proposal"])
    session_reasons = []
    if parts:
        session_reasons.append("已按本次选定的部位匹配动作。")
        covered = {part for option in options for part in regions[option["exerciseId"]]}
        skipped = [training_planner.BODY_PARTS[part] for part in parts if part not in covered]
        if skipped:
            session_reasons.append(f"按器材和时长暂未排入{'、'.join(skipped)}。")
    if manual_fatigue:
        session_reasons.append("本次疲劳较高，组数、重量或计时按较低档安排。")
    if preferences["minutes"] is not None:
        session_reasons.append("总时长按动作、组间休息和换项估算。")
        if not options and candidates:
            session_reasons.append("可用时长不足以安排当前动作。")
    result = {"mode": state["mode"], "date": target, "items": options,
              "methodReference": reference, "canStart": bool(pending_today and target == state["today"]),
              "inProgress": any(w["completedSets"] for w in state["workouts"] if w["date"] == state["today"]), "readiness": recovery,
              "scheduleNote": note, "missing": missing, "context": context, "preferences": preferences, "method":method,
              "partOptions": PART_OPTIONS, "sessionReasons": session_reasons,
              "estimatedMinutes": sum(option["estimatedMinutes"] for option in options) if options else None}
    return {**result, "token": _digest(result)}


def apply(db, uid, store, selected, data):
    """Apply only an explicitly selected, still-current server proposal in the caller's write transaction."""
    if data.get("confirm") is not True:
        raise ValueError("请明确确认要采纳的训练安排。")
    choices, token = data.get("items"), data.get("token")
    if not isinstance(choices, list) or not 1 <= len(choices) <= 50 or any(not isinstance(item, str) for item in choices):
        raise ValueError("请选择本次要采纳的动作。")
    if len(set(choices)) != len(choices) or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("草案格式无效，请重新打开下一练。")
    key = _request_key("下一练", data)
    preferences = _preferences(data.get("preferences"))
    selected_plan = {"date": selected, "items": sorted(choices), "token": token}
    if any(preferences.values()):
        selected_plan["preferences"] = preferences
    signature = _digest(selected_plan)
    existing = _previous_result(db, uid, key, signature)
    if existing is not None:
        return existing
    draft = preview(store.state(db, uid, selected), selected, preferences)
    eligible = {row["key"]: row for row in draft["items"] if row["canApply"]}
    if draft["token"] != token or not set(choices) <= eligible.keys():
        raise ValueError("训练计划或恢复记录已更新，请重新查看下一练后确认。")
    ids = []
    for choice in choices:
        row = eligible[choice]
        record = row.get("recordId")
        data = {**row["proposal"], "date": draft["date"], "exerciseId": row["exerciseId"], "completedSets": 0}
        saved = store.write(db, uid, "workouts", "PUT" if record is not None else "POST", record, data)
        ids.append(saved["id"])
    return _record_result(db, uid, key, signature, ids)
