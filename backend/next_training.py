"""只读下一练、按余组采纳及撤回，以及经确认的本机深蹲记录。"""
from contextlib import contextmanager
from datetime import date, timedelta
from hashlib import sha256
import json
from math import ceil
import re
from time import time
from unicodedata import normalize

from . import bench_feedback, daily_tasks, diary_guard, planning, schedule, strength_history, training_planner, workout_sets
from .formulas import number
from .strength_history import latest_actual as _latest_actual, same_movement


# A receipt contains no training values. Any later edit invalidates only the
# affected row, including complete + undo, delete + reuse and regrouping.
SCHEMA = """
CREATE TABLE IF NOT EXISTS next_training_undo (
    user_id INTEGER NOT NULL REFERENCES users(id), request_hash TEXT NOT NULL,
    workout_id INTEGER NOT NULL, receipt TEXT NOT NULL, expires INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','changed','restored','skipped')),
    PRIMARY KEY(user_id,request_hash,workout_id)
);
CREATE INDEX IF NOT EXISTS ix_next_training_pending ON next_training_undo(workout_id)
    WHERE status='pending';
"""
for _table, _key in (("workouts", "id"), ("workout_set_members", "workout_id")):
    for _event in ("INSERT", "UPDATE", "DELETE"):
        _ref = "NEW" if _event == "INSERT" else "OLD"
        _fields = ("date", "data", "user_id") if _table == "workouts" else ("position", "session_id", "phase_override")
        _changed = " OR ".join(f"OLD.{field} IS NOT NEW.{field}" for field in _fields)
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS invalidate_next_training_{_table}_{_event}
    AFTER {_event} ON {_table}
    {"WHEN " + _changed if _event == "UPDATE" else ""}
BEGIN
    UPDATE next_training_undo SET status='changed'
    WHERE workout_id={_ref}.{_key} AND status='pending';
END;
"""

UNDO_SECONDS = 15 * 60
SQUAT_EXERCISES = {1, 13, 27}
PHASES = ("descent", "hold", "ascent")
PLAN_FIELDS = ("sets", "reps", "weight", "weightUnknown", "measure", "durationSeconds", "distanceMeters",
               "minutes", "phase", "rest", "perSide", "side")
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
COMPLETED = re.compile(rf"(?P<main>主项|主要动作)?\s*(?:已经|已)?(?:完成|做完|练完|做过|练过)(?:了)?\s*(?P<amount>{NUMBER})\s*组")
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
    # A statement of progress is for comparison only and can never manufacture
    # actual sets. The database remains the authority for this session.
    progress = list(COMPLETED.finditer("".join(remaining)))
    response = {"preferences": result}
    if len(progress) == 1 and not re.search(r"(?:没|未|不)\s*$", line[:progress[0].start()]):
        sets = _text_number(progress[0]["amount"])
        if 0 <= sets <= 100 and int(sets) == sets:
            response["reportedCompletedSets"] = int(sets)
            if progress[0]["main"]:
                response["reportedMain"] = True
            consume(progress[0])
    response["unparsed"] = uncertain or bool(TEXT_FILLER.sub("", "".join(remaining)).strip())
    return response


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
    if exercise != 13 and "weight" not in data:
        workout["weightUnknown"] = True
    signature = _digest(workout)
    key = _request_key("深蹲节奏", data)
    existing = _previous_result(db, uid, key, signature)
    if existing is not None:
        workout_sets.proof(db, uid, "squat", key, existing["ids"])
        return existing
    record = store.write(db, uid, "workouts", "POST", None, workout)
    workout_sets.proof(db, uid, "squat", key, [record["id"]], save=True)
    return _record_result(db, uid, key, signature, [record["id"]])


def _option(row, actual, recovery, seasoned, reported_fatigue=False):
    record = row.get("id")
    baseline = {key: row[key] for key in PLAN_FIELDS if row.get(key) is not None}
    if record is None and row.get("notes"):
        baseline["notes"] = row["notes"]
    proposal = dict(baseline)
    reasons = [row["reason"]] if record is None else []
    reference = actual["reference"] if actual and actual["comparable"] else None
    if reference and reference["sets"] < proposal["sets"]:
        proposal["sets"] = reference["sets"]
        reasons.append(f"上次可比负重下完成 {reference['sets']} 组，按这部分重新起步。")
    if (reference and reference["weight"] and proposal["sets"] > 1
            and proposal["weight"] > reference["weight"] and actual["weight"] is None):
        proposal["weight"] = reference["weight"]
        reasons.append("同场较重的组没有做够本次组数，按重复完成的负重安排。")
    if (recovery["status"] == "cautious" or reported_fatigue) and row.get("phase", "work") == "work":
        before = dict(proposal)
        if proposal.get("measure") == "seconds":
            duration = reference and reference["durationSeconds"]
            cap = max(1, round(duration * .8, 2)) if duration else 600
            proposal["durationSeconds"] = min(proposal["durationSeconds"], cap)
            if "minutes" in proposal:
                proposal["minutes"] = round(proposal["durationSeconds"] / 60, 2)
        else:
            set_cap = max(1, reference["sets"] - 1) if reference else 2 if seasoned else 1
            proposal["sets"] = min(proposal["sets"], set_cap)
            if reference and reference["weight"] and not reference["weightUnknown"]:
                proposal["weight"] = min(proposal["weight"], int(reference["weight"] * 9) / 10)
        if proposal != before:
            reasons.append("按近期实际训练和恢复记录减量。" if recovery["status"] == "cautious"
                           else "按本次填写的较高疲劳减量。")
    return {"key": f"p{record}" if record is not None else f"e{row['exerciseId']}", "recordId": record,
            "exerciseId": row["exerciseId"], "name": row["name"], "planned": baseline if record is not None else None,
            "completedSets": row.get("completedSets", 0),
            "remainingSets": row["sets"] - row.get("completedSets", 0),
            **{field: row[field] for field in ("targets", "setRole", "setGroup", "setIndex", "technique") if record and field in row},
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


def _nutrition(state):
    """Only today's measured totals. Never include dish names, media or notes."""
    today = state["today"]
    meals = [row for row in state.get("meals", []) if row["date"] == today]
    energy = state.get("energyDay") or {}
    complete = bool(meals and energy.get("date") == today and energy.get("completed"))
    totals = {}
    for key in ("kcal", "protein", "carbs", "fat"):
        known = [meal["totals"][key] for meal in meals
                 if (key in meal["labelValues"] if meal.get("labelValues") else meal.get("totalsKnown", True))
                 and meal.get("totals", {}).get(key) is not None]
        totals[key] = round(sum(known), 2) if known and len(known) == len(meals) else None
    return dict(date=today, mealCount=len(meals), complete=complete,
                partial=bool(meals and (not complete or None in totals.values())), **totals)


def _calendar(db, uid, target):
    task = db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",
                      (uid, target)).fetchone()
    overrides = schedule.overrides(db, uid)
    plan = {**schedule.DEFAULT, **overrides}
    at, duration = schedule.window(db, uid, target, plan)
    override = db.execute("SELECT 1 FROM training_windows WHERE user_id=? AND date=?", (uid, target)).fetchone()
    lock = db.execute("SELECT locked,revision FROM week_task_locks WHERE user_id=? AND date=? AND task='training'",
                      (uid, target)).fetchone()
    start, end = schedule.minutes(at), schedule.minutes(plan["end"])
    busy = schedule._ranges(db, uid, target)
    conflict = schedule.first_free(busy, start, end, duration) != start
    # The app's default display slot is not evidence of a user-set time limit.
    detail = dict(date=target, clock=at, minutes=duration, conflict=conflict, locked=bool(lock and lock[0]),
                  status=(task and task[1]) or "planned",
                  explicitTime=bool((task and task[0]) or "training" in overrides),
                  explicitDuration=bool(override or "duration" in overrides))
    if daily_tasks.training_time_held(db,uid,target):
        detail.update(timeHeld=True,clock=None,explicitTime=False,conflict=False,status=None)
    return detail, _digest([uid, target, task and tuple(task), end, busy, detail, lock and tuple(lock)])


def _planner_state(state):
    # The existing generator uses bilateral entries. Do not supply one-sided
    # loads to it as references for a bilateral prescription.
    return {**state, "workouts": [w for w in state["workouts"] if not w.get("perSide") and not w.get("side")]}


def _verified_load(row, exercise, active, reference):
    """Do not carry a short-set load into a longer set without a usable reference."""
    if row.get("id") or row.get("measure", "reps") != "reps" or exercise["kind"] != "力量":
        return row
    if row.get("weight"):
        # The existing planner already scales a recent single to target reps.
        if reference and reference["reps"] == 1 and row["reps"] <= 12:
            return row
        comparable = next(strength_history.recent_loads(active, row), None)
        if comparable and comparable["weight"]:
            return {**row, "weight": min(row["weight"], comparable["weight"]),
                    "sets": min(row["sets"], comparable["sets"])}
        row = {**row, "weight": 0,
               "reason": row["reason"].replace("，负重参考近三次同动作记录", "") + "，缺少可比的负重记录"}
    if exercise["equipment"] != "徒手":
        return {**row, "weightUnknown": True}
    return row


def _execution_hint(item):
    plan = item["proposal"]
    if item["completedSets"]:
        return f"从第 {item['completedSets'] + 1} 组继续，已完成的组不再重复。"
    if plan.get("phase") == "warmup":
        return "先做热身，单独记录。"
    if plan.get("weightUnknown"):
        return "负重待定，练前按实际重量填写。"
    if item.get("setRole") == "top":
        return "先核对本组重量，完成后再记实际次数。"
    if item.get("setRole") == "backoff":
        return "换到回退重量后再开始。"
    if plan.get("notes"):
        return plan["notes"]  # Only local template instructions are copied into the proposal.
    if plan.get("perSide"):
        return "左右两侧各做一遍，记为一组。"
    if plan.get("measure") == "seconds":
        return "按组计时，结束后核对实际秒数。"
    return "做完一组记一组。"


def _editable(item):
    if item["completedSets"]:
        return ["sets"]
    keys = ["sets"] if item.get("setGroup") is None else []
    measure = item["proposal"].get("measure", "reps")
    if measure == "seconds":
        keys.append("durationSeconds")
    elif measure == "reps":
        keys.extend(["reps", "weight"])
    return [*keys, "rest"]


def _remaining(item):
    return {**item["planned"], "sets": item["remainingSets"]} if item["planned"] else {}


def _changes(item, proposal):
    before = _remaining(item)
    delta = {k: value for k, value in proposal.items() if value != before.get(k)}
    if "weightUnknown" in delta:
        # Both an unobserved load and an explicit zero use the numeric zero.
        # Keep the value and its meaning together on both apply and undo.
        delta["weight"] = proposal["weight"]
    return delta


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
    draft = training_planner.recommend({**_planner_state(state), "profile": session_profile}, target,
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
        if (not slots and not option["completedSets"] and _estimated_minutes(minimum) > minutes
                and full.get("measure") == "seconds"):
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


def _calendar_order(candidates):
    # The group editor can insert a warmup before a previously saved work set.
    # Row IDs still follow insertion order, not the order of execution.
    starts = {}
    for row in candidates:
        if "setGroup" in row:
            starts.setdefault(row["setGroup"], row["id"])
    return sorted(candidates, key=lambda row: (starts.get(row.get("setGroup"), row["id"]), row.get("setIndex", 0)))


def preview_for_db(db, uid, store, selected, preferences=None):
    """Resolve dates against the same meal day, profile and calendar as the diary."""
    return preview(store.state(db, uid, date.today().isoformat()), selected, preferences, db=db, uid=uid)


def preview(state, selected, preferences=None, *, db=None, uid=None):
    preferences = _preferences(preferences)
    profile = state["profile"]
    today = date.fromisoformat(state["today"])
    start = max(today, date.fromisoformat(selected))
    if start > today + timedelta(days=90):
        raise ValueError("下一练的起始日期应在未来九十天内。")
    active = training_planner.working_rows(state["workouts"], today.isoformat())
    ended = set() if db is None else {row[0] for row in db.execute(
        "SELECT date FROM daily_tasks WHERE user_id=? AND date>=? AND task='training' AND status IN ('done','skipped')",
        (uid, state["today"]))}
    last = max((date.fromisoformat(row["date"]) for row in active), default=None)
    pending_today = [row for row in state["workouts"] if row["date"] == state["today"]
                     and row["date"] not in ended and row["completedSets"] < row["sets"] and not row.get("failed")]
    if last is not None and not (pending_today and start == today):
        start = max(start, last + timedelta(days=1))
    upcoming = [row for row in state["workouts"] if row["date"] >= start.isoformat()
                and row["date"] not in ended and not row["completedSets"] and not row.get("failed")]
    if start == today and pending_today:
        upcoming = pending_today
    note = ""
    recovery = training_planner.readiness(active, state["metrics"], today.isoformat(), attempts=state["workouts"])
    seasoned = planning.has_experience(state["profile"].get("experience", ""))
    config = training_planner.settings(state["profile"])
    context = _automatic_context(state, active, last, recovery, config)
    manual_fatigue = (preferences["fatigue"] or 0) >= FATIGUE_LIMIT
    parts = preferences["parts"]
    method = None
    frequency = len(config["customDays"]) if config["split"] == "custom" else profile.get("trainingDays")
    if upcoming:
        target = min(row["date"] for row in upcoming)
        candidates = _calendar_order([row for row in upcoming if row["date"] == target])
        missing = []
        note = "沿用日历中最近的一次既有计划日期。"
    else:
        if last is not None and frequency:
            start = max(start, last + timedelta(days=max(1, 7 // frequency)))
            note = f"上次完成训练在 {last.isoformat()}，按每周 {frequency} 天的频率安排。"
        while start.isoformat() in ended and start <= today + timedelta(days=90):
            start += timedelta(days=1)
        if start > today + timedelta(days=90):
            raise ValueError("近期没有待练的训练日，请先核对日历。")
        target = start.isoformat()
        candidates, missing = [], []
    if parts:
        candidates, method = _session_candidates(state, target, candidates, parts, config, context["goal"], manual_fatigue)
    elif not upcoming:
        draft = training_planner.recommend(_planner_state(state), target, manual_fatigue=manual_fatigue)["draft"]
        method = draft["method"]
        existing = {(row["date"], row["exerciseId"]) for row in state["workouts"]}
        candidates = [row for row in draft["workouts"] if row["date"] not in ended
                      and (row["date"], row["exerciseId"]) not in existing]
        if candidates:
            target = min(row["date"] for row in candidates)
        missing = draft["missing"]
    database_revision = None
    calendar = None
    if db is not None:
        calendar, calendar_revision = _calendar(db, uid, target)
        bench = bench_feedback.state(db, uid, state["workouts"], state["today"])
        database_revision = [calendar_revision, workout_sets.revision(db, uid, state["workouts"]), bench["revision"]]
        cue = bench["cue"]
        if cue and cue["date"] < target and cue["target"] in (None, target):
            context["benchCue"] = cue
    locked = bool(calendar and calendar["locked"])
    if locked:
        candidates = _calendar_order([row for row in upcoming if row["date"] == target])
        method = None
    configured = profile.get("sessionMinutes")
    limits = [value for value in (preferences["minutes"] or configured,
              calendar["minutes"] if calendar and calendar["explicitDuration"] else None) if value]
    limit = min(limits, default=None)
    equipment = profile.get("equipment", "").strip()
    available = planning.available_equipment(equipment, state["exercises"])
    context.update(nutrition=_nutrition(state), schedule=calendar,
                   constraints=dict(equipment=sorted(available) if equipment else [], minutes=limit,
                                    profileMinutes=configured),
                   todayWorkingSets=sum(w["completedSets"] for w in active if w["date"] == state["today"]))
    by_move = {}
    for row in _calendar_order([r for r in state["workouts"] if r.get("id") and r["date"] == state["today"]
                                and not r.get("failed") and r.get("phase", "work") == "work"]):
        key = (row["exerciseId"], bool(row.get("perSide")), row.get("side"))
        progress = by_move.setdefault(key, dict(name=row["name"], perSide=key[1], side=key[2], completedSets=0))
        progress["completedSets"] += row["completedSets"]
    context["todayProgress"] = list(by_move.values())
    catalog = {exercise["id"]: exercise for exercise in state["exercises"]}
    references = training_planner.lift_references(state, state["today"], active)
    earliest = training_planner.window_start(state["today"])
    history = [r for r in state["workouts"] if earliest <= r["date"] <= state["today"]]
    options = []
    for row in candidates:
        if row["date"] != target:
            continue
        exercise = catalog[row["exerciseId"]]
        row = _verified_load(row, exercise, active, references.get(row["exerciseId"]))
        item = _option(row, _latest_actual(history, row), recovery, seasoned, manual_fatigue)
        item["equipment"] = exercise["equipment"]
        item["equipmentAvailable"] = exercise["equipment"] in available if equipment else None
        options.append(item)
    if parts and not locked:
        regions = _exercise_parts(state)
        options.sort(key=lambda option: min(parts.index(part) for part in regions[option["exerciseId"]] if part in parts))
    for item in options:
        if locked or item["completedSets"]:
            item.update(proposal=_remaining(item), reasons=[], canApply=False)
    _estimate_grouped_sets(options)
    available_rows = options
    options = available_rows if locked else _time_limit(available_rows, limit)
    retained = {item["key"] for item in options}
    deferred = [dict(key=item["key"], recordId=item["recordId"], name=item["name"], sets=item["remainingSets"])
                for item in available_rows if item["key"] not in retained]
    regions = _exercise_parts(state)
    for order, item in enumerate(options, 1):
        item["order"] = order
        item["editableFields"] = [] if locked else _editable(item)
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
        option["changedFields"] = list(_changes(option, option["proposal"]))
        option["canApply"] = bool(option["changedFields"])
        if not option["canApply"]:
            option["reasons"] = []
        option["cue"] = _execution_hint(option)
        proposal = option["proposal"]
        if (catalog[option["exerciseId"]]["kind"] == "力量" and proposal.get("measure", "reps") == "reps"
                and proposal.get("phase", "work") == "work"):
            option["decision"] = strength_history.load_decision(
                option, recovery, preferences["fatigue"], references.get(option["exerciseId"]))
        if context.get("benchCue") and bench_feedback.eligible({**option["proposal"], "exerciseId": option["exerciseId"]}):
            option["benchCue"] = context["benchCue"]
        if option.get("setGroup") is None:
            option["estimatedMinutes"] = _estimated_minutes(option["proposal"])
    session_reasons = []
    if locked:
        session_reasons.append("已锁定本次安排，可照常开始。调整前请先在未来七天中解锁。")
    elif parts:
        session_reasons.append("已按本次选定的部位匹配动作。")
        covered = {part for option in options for part in regions[option["exerciseId"]]}
        skipped = [training_planner.BODY_PARTS[part] for part in parts if part not in covered]
        if skipped:
            session_reasons.append(f"按器材和时长暂未排入{'、'.join(skipped)}。")
    if manual_fatigue and any(item["canApply"] for item in options):
        session_reasons.append("本次疲劳较高，组数、重量或计时按较低档安排。")
    if limit is not None:
        session_reasons.append("总时长按动作、组间休息和换项估算。")
        if not options and candidates:
            session_reasons.append("可用时长不足以安排当前动作。")
    if deferred:
        session_reasons.append("未排入的动作暂缓，日历原计划保留。")
    if calendar and calendar["conflict"]:
        session_reasons.append("训练时间与日程冲突，请先在日程中核对可用时段。")
    if calendar and calendar["status"] in ("skipped", "done"):
        session_reasons.append("该日程已跳过或已勾选完成，练前请核对日程状态。")
    if any(item["equipmentAvailable"] is False for item in options):
        session_reasons.append("部分计划器械未列入档案，请先确认现场能否使用。")
    gaps = []
    for ok, label in ((context["goal"], "训练目标"), (equipment, "器械"), (limit, "可用时长"),
                      (recovery["avgSleepHours"] is not None, "近期睡眠"),
                      (preferences["fatigue"] or recovery["latestBodyFatigue"] or recovery["avgWorkoutFatigue"], "疲劳"),
                      (context["nutrition"]["mealCount"], "今日饮食")):
        if not ok:
            gaps.append(label)
    context["missing"] = gaps
    context["week"] = strength_history.week_progress(state["workouts"], target, state["today"], frequency)
    primary = next((row for row in options if row["proposal"].get("phase", "work") == "work"), None)
    context["mainExercise"] = {key: primary[key] for key in ("key", "exerciseId", "name")} if primary else None
    result = {"mode": state["mode"], "date": target, "items": options,
              "deferred": deferred,
              "methodReference": reference, "canStart": bool(pending_today and target == state["today"]),
              "inProgress": any(w["completedSets"] for w in state["workouts"] if w["date"] == state["today"]), "readiness": recovery,
              "scheduleNote": note, "missing": missing, "context": context, "preferences": preferences, "method":method,
              "partOptions": PART_OPTIONS, "sessionReasons": session_reasons,
              "estimatedMinutes": sum(option["estimatedMinutes"] for option in options) if options else None}
    # A new completed set, changed constraints or meal revision must invalidate
    # an old draft even when the rounded number displayed is unchanged.
    meals = [(row.get("id"), row.get("revision")) for row in state.get("meals", [])
             if row["date"] == state["today"]]
    source = [selected, state["today"], config, profile.get("trainingDays"), meals, database_revision]
    return {**result, "token": _digest([result, source])}


@contextmanager
def _atomic(db):
    # A failed write inside an already-open transaction must not leave half a
    # session behind, even if a caller catches the validation error.
    db.execute("SAVEPOINT next_training_change")
    try:
        yield
    except Exception:
        db.execute("ROLLBACK TO next_training_change")
        raise
    finally:
        db.execute("RELEASE next_training_change")


def _edited(item, changes):
    from .store import TRAIN_NUMS

    if not isinstance(changes, dict) or changes.keys() - set(item["editableFields"]):
        raise ValueError("只能修改尚未执行的训练字段。")
    proposal = dict(item["proposal"])
    for field, value in changes.items():
        if type(value) not in (int, float):
            raise ValueError("调整训练量时请填写数字。")
        bounds = TRAIN_NUMS.get(field, ("每组计时", .01, 86400))
        proposal[field] = number(value, *bounds)
    if "weight" in changes and proposal.get("weightUnknown"):
        proposal["weightUnknown"] = False
    if item["completedSets"] and proposal["sets"] > item["remainingSets"]:
        raise ValueError("已开始的动作只能在剩余组数内调整。")
    if "durationSeconds" in changes and "minutes" in proposal:
        proposal["minutes"] = round(proposal["durationSeconds"] / 60, 2)
    return proposal


def _review_selection(draft, choices, edits, *, estimate=False):
    changes = []
    estimated = []
    for item in draft["items"]:
        if item["key"] not in choices:
            if item["planned"]:
                # Keeping the calendar entry means keeping its actual remaining
                # dose, even if the unused suggestion would have been shorter.
                kept = _remaining(item)
                estimated.append({**item, "proposal": kept, "estimatedMinutes": _estimated_minutes(kept)})
            continue
        proposal = _edited(item, edits.get(item["key"], {}))
        delta = _changes(item, proposal)
        if not delta:
            raise ValueError("这项安排没有变化，可直接沿用原计划。")
        if item["completedSets"]:
            # This is one legacy row containing both planned and performed
            # sets. Never overwrite executed reps, load or completion status.
            delta = {"sets": item["completedSets"] + proposal["sets"]}
        before = None
        if item["planned"]:
            before = {}
            for key in delta:
                value = item["planned"].get(key)
                # A browser serializes 40.0 as 40. Canonicalize before signing
                # so a real JSON round trip does not invalidate the receipt.
                before[key] = int(value) if isinstance(value, float) and value.is_integer() else value
        changes.append((item, delta, before))
        estimated.append({**item, "proposal": proposal, "estimatedMinutes": _estimated_minutes(proposal)})
    if len(changes) != len(choices):
        raise workout_sets.StaleWorkout("训练计划或恢复记录已更新，请重新查看下一练后确认。")
    _estimate_grouped_sets(estimated)
    limit = draft["context"]["constraints"]["minutes"]
    minutes = sum(row["estimatedMinutes"] for row in estimated)
    if estimate:
        return dict(minutes=minutes, limit=limit, over=bool(limit and minutes > limit),
                    sets=sum(r["proposal"]["sets"] for r in estimated),
                    changes=len(changes), retained=len(estimated)-len(changes))
    if limit and minutes > limit:
        raise ValueError("调整后的训练超出可用时长，请减少组数或重新设置时间。")
    return changes


def _sync_pending(db, uid, day):
    return diary_guard.changing(db, uid) or db.execute("""SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?
        UNION ALL SELECT 1 FROM diary_decision WHERE user_id=? AND day=? AND state='queued'""",
                      (uid, day, uid, day)).fetchone()


def _grant_revision(db, uid):
    # This digest is folded into the local receipt only. No account identifier,
    # grant, personal notes or media are ever returned with a reversal.
    return _digest([uid, diary_guard.stamp(db, uid)])


def _selection(data):
    if not isinstance(data, dict):
        raise ValueError("请选择训练动作。")
    choices, token = data.get("items"), data.get("token")
    if (not isinstance(choices, list) or not 1 <= len(choices) <= 100
            or any(not isinstance(item, str) or not re.fullmatch(r"[pe][0-9]{1,19}", item) for item in choices)):
        raise ValueError("请选择本次要采纳的动作。")
    edits = data.get("edits", {})
    if (len(set(choices)) != len(choices) or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token)
            or not isinstance(edits, dict) or edits.keys() - set(choices)):
        raise ValueError("草案格式无效，请重新打开下一练。")
    return choices, token, edits


def review(db, uid, store, selected, data):
    """Recompute only. Do not allocate a receipt or reserve a calendar slot."""
    choices, token, edits = _selection(data)
    if set(data) - {"token", "items", "preferences", "edits"}:
        raise ValueError("请重新核对训练安排。")
    draft = preview_for_db(db, uid, store, selected, data.get("preferences"))
    if draft["token"] != token:
        raise workout_sets.StaleWorkout("训练计划或恢复记录已更新，请重新查看下一练后确认。")
    return _review_selection(draft, set(choices), edits, estimate=True)


def apply(db, uid, store, selected, data, *, require_context=False):
    """Only a verified server draft may change a plan in the caller's write transaction."""
    if (not isinstance(data, dict) or data.get("confirm") is not True
            or data.keys() - {"confirm", "token", "requestId", "items", "preferences", "edits"}):
        raise ValueError("请明确确认要采纳的训练安排。")
    choices, token, edits = _selection(data)
    request = _digest([uid, _request_key("下一练", data)])
    key = f"下一练/{request}"
    preferences = _preferences(data.get("preferences"))
    signature = _digest([selected, sorted(choices), token, preferences, edits, _grant_revision(db, uid)])
    try:
        existing = _previous_result(db, uid, key, signature)
    except ValueError as exc:
        raise workout_sets.StaleWorkout("授权或确认内容已变化，请核对最新日历。") from exc
    if existing is not None:
        current = db.execute("SELECT workout_id FROM next_training_undo WHERE user_id=? AND request_hash=? "
                             "AND status='pending' AND expires>=?", (uid, request, int(time())))
        if {row[0] for row in current} != set(existing["ids"]):
            raise workout_sets.StaleWorkout("此前的安排已撤回或更新，请先核对训练日历。")
        return existing
    draft = preview_for_db(db, uid, store, selected, preferences)
    if draft["token"] != token and not require_context:
        # Offline callers may supply a draft built from the in-memory state.
        # The HTTP route always requires database context and calendar version.
        draft = preview(store.state(db, uid, selected), selected, preferences)
    if draft["token"] != token:
        raise workout_sets.StaleWorkout("训练计划或恢复记录已更新，请重新查看下一练后确认。")
    if db.execute("SELECT 1 FROM week_task_locks WHERE user_id=? AND date=? AND task='training' AND locked=1 "
                  "UNION ALL SELECT 1 FROM daily_tasks WHERE user_id=? AND date=? AND task='training' "
                  "AND status IN ('skipped','done') LIMIT 1", (uid,draft["date"],uid,draft["date"])).fetchone():
        raise workout_sets.StaleWorkout("安排已锁定或结束，请先核对日历。")
    if _sync_pending(db, uid, draft["date"]):
        raise workout_sets.StaleWorkout("当天日记正在同步或待核对，请完成后再采纳。")
    changes = _review_selection(draft, set(choices), edits)
    at = int(time())
    undo_token = {"request": request, "date": draft["date"], "at": at, "rows": []}
    with _atomic(db):
        ids = []
        for item, delta, before in changes:
            record = item["recordId"]
            if record is None:
                delta.update(date=draft["date"], exerciseId=item["exerciseId"], completedSets=0)
            saved = store.write(db, uid, "workouts", "PUT" if record is not None else "POST", record, delta)
            ids.append(saved["id"])
            undo_token["rows"].append({"id": saved["id"], "before": before})
        receipt = _digest([_grant_revision(db, uid), undo_token])
        db.execute("DELETE FROM next_training_undo WHERE user_id=? AND expires<?", (uid, at))
        db.executemany("INSERT INTO next_training_undo VALUES (?,?,?,?,?,'pending')",
                       [(uid, request, rid, receipt, at + UNDO_SECONDS) for rid in ids])
        return {**_record_result(db, uid, key, signature, ids), "undoToken": undo_token}


def undo(db, uid, store, data):
    """Revert only unchanged, unexecuted work, never a user's subsequent edits."""
    if not isinstance(data, dict) or set(data) != {"confirm", "undoToken"} or data.get("confirm") is not True:
        raise ValueError("请明确确认要撤回的训练安排。")
    token = data["undoToken"]
    if (not isinstance(token, dict) or not isinstance(token.get("request"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", token["request"])):
        raise ValueError("无法核对撤回信息，请重新查看训练日历。")
    request = token["request"]
    rows = db.execute("SELECT workout_id,receipt,expires,status FROM next_training_undo "
                      "WHERE user_id=? AND request_hash=?", (uid, request)).fetchall()
    if not rows or _digest([_grant_revision(db, uid), token]) != rows[0]["receipt"]:
        raise ValueError("无法核对撤回信息，请重新查看训练日历。")
    if not token["at"] <= int(time()) <= rows[0]["expires"]:
        raise workout_sets.StaleWorkout("已超过十五分钟，请到训练日历手动核对。")
    statuses = {row["workout_id"]: row["status"] for row in rows}
    if len(statuses) != len(token["rows"]):
        raise workout_sets.StaleWorkout("撤回信息不完整，请重新查看训练日历。")
    if not {"pending", "changed"}.intersection(statuses.values()):
        restored = sum(status == "restored" for status in statuses.values())
        return dict(ok=True, restored=restored, skipped=len(rows)-restored, repeated=True)
    if _sync_pending(db, uid, token["date"]):
        raise workout_sets.StaleWorkout("当天日记正在同步或待核对，请完成后再撤回。")
    restored = 0
    with _atomic(db):
        for row in token["rows"]:
            ident = row["id"]
            if statuses.get(ident) != "pending":
                continue
            if row["before"] is None:
                store.write(db, uid, "workouts", "DELETE", ident, {})
            else:
                store.write(db, uid, "workouts", "PUT", ident, row["before"])
            db.execute("UPDATE next_training_undo SET status='restored' "
                       "WHERE user_id=? AND request_hash=? AND workout_id=?", (uid, request, ident))
            restored += 1
        db.execute("UPDATE next_training_undo SET status='skipped' "
                   "WHERE user_id=? AND request_hash=? AND status='changed'", (uid, request))
    return dict(ok=True, restored=restored, skipped=len(rows)-restored, repeated=False)
