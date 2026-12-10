"""下一练草案与经确认的本机深蹲记录。"""
from datetime import date, timedelta
from hashlib import sha256
import json
import re

from . import planning, training_planner
from .formulas import number


SQUAT_EXERCISES = {1, 13, 27}
PHASES = ("descent", "hold", "ascent")
PLAN_FIELDS = ("sets", "reps", "weight", "measure", "durationSeconds", "minutes", "phase")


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


def _option(row, actual, recovery, seasoned):
    record = row.get("id")
    baseline = {key: row[key] for key in PLAN_FIELDS if row.get(key) is not None}
    proposal = dict(baseline)
    reasons = [row["reason"]] if record is None else []
    if actual and actual["sets"] < proposal["sets"]:
        proposal["sets"] = actual["sets"]
        reasons.append(f"上次同动作实际完成 {actual['sets']} 组，按已完成的量重新起步。")
    if recovery["status"] == "cautious" and row.get("phase", "work") == "work":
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
            reasons.append("按近期实际训练和恢复记录减量，依据列在上方。")
    if not reasons:
        reasons.append("当前资料支持沿用已排的安排。")
    return {"key": f"p{record}" if record is not None else f"e{row['exerciseId']}", "recordId": record,
            "exerciseId": row["exerciseId"], "name": row["name"], "planned": baseline if record is not None else None,
            "actual": actual, "proposal": proposal, "reasons": reasons, "canApply": record is None or proposal != baseline}


def preview(state, selected):
    today = date.fromisoformat(state["today"])
    start = max(today, date.fromisoformat(selected))
    if start > today + timedelta(days=90):
        raise ValueError("下一练的起始日期应在未来九十天内。")
    active = training_planner.working_rows(state["workouts"], today.isoformat())
    last = max((date.fromisoformat(row["date"]) for row in active), default=None)
    if last is not None:
        start = max(start, last + timedelta(days=1))
    upcoming = [row for row in state["workouts"] if row["date"] >= start.isoformat()
                and not row["completedSets"] and not row.get("failed") and row.get("phase", "work") != "warmup"]
    note = ""
    recovery = training_planner.readiness(active, state["metrics"], today.isoformat())
    seasoned = planning.has_experience(state["profile"].get("experience", ""))
    if upcoming:
        target = min(row["date"] for row in upcoming)
        options = [_option(row, _latest_actual(active, row["exerciseId"]), recovery, seasoned)
                   for row in upcoming if row["date"] == target]
        missing = []
        note = "沿用日历中最近的一次既有计划日期。"
    else:
        settings = training_planner.settings(state["profile"])
        frequency = len(settings["customDays"]) if settings["split"] == "custom" else state["profile"].get("trainingDays")
        if last is not None and frequency:
            start = max(start, last + timedelta(days=max(1, 7 // frequency)))
            note = f"上次完成训练在 {last.isoformat()}，按每周 {frequency} 天的频率安排。"
        target = start.isoformat()
        draft = training_planner.recommend(state, target)["draft"]
        existing = {(row["date"], row["exerciseId"]) for row in state["workouts"]}
        candidates = [row for row in draft["workouts"] if (row["date"], row["exerciseId"]) not in existing]
        if candidates:
            target = min(row["date"] for row in candidates)
        options = [_option(row, _latest_actual(active, row["exerciseId"]), recovery, seasoned)
                   for row in candidates if row["date"] == target]
        missing = draft["missing"]
    result = {"mode": state["mode"], "date": target, "items": options, "readiness": recovery,
              "scheduleNote": note, "missing": missing}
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
    signature = _digest({"date": selected, "items": sorted(choices), "token": token})
    existing = _previous_result(db, uid, key, signature)
    if existing is not None:
        return existing
    draft = preview(store.state(db, uid, selected), selected)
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
