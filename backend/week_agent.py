"""Rolling local workout proposals. A preview never reserves calendar slots."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from math import ceil
import re
from statistics import mean
from time import time

from . import (daily_tasks, day_fit, diary_guard, next_training, schedule, strength_history,
               training_planner, workout_sets)
from .body_heatmap import exercise_regions
from .daily_tasks import minutes
from .device_data import digest
from .workout_summary import load_totals, performed

SCHEMA = """
CREATE TABLE IF NOT EXISTS week_task_locks (
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    locked INTEGER NOT NULL CHECK(locked IN (0,1)), revision TEXT NOT NULL,
    PRIMARY KEY(user_id,date,task)
);
CREATE TABLE IF NOT EXISTS week_task_receipts (
    user_id INTEGER NOT NULL REFERENCES users(id), request_hash TEXT NOT NULL, signature TEXT NOT NULL,
    expires INTEGER NOT NULL, scope TEXT NOT NULL, snapshot TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(user_id,request_hash)
);
""" + daily_tasks._watch("training_windows", "window", "'training'", columns=("minutes",))

_SPORT = re.compile(r"篮球|羽毛球|足球|排球|网球|乒乓球|橄榄球|手球|壁球|冰球|球赛")
_RUN = re.compile(r"跑步|慢跑|长跑|短跑|越野跑|间歇跑|冲刺跑|马拉松")
_LOWER = {"quadriceps", "glutes", "hamstrings", "calves"}
_TASK = "training"
_UNDO_SECONDS = 15 * 60
_STALE = "日程、记录或同步授权已变化，请重新核对本周计划。"
_MISSING_TIME = "缺少活动时长或可排主项，请核对原记录"


def locked(db, uid, day, task="training"):
    row = db.execute("SELECT locked FROM week_task_locks WHERE user_id=? AND date=? AND task=?",
                     (uid, day, task)).fetchone()
    return bool(row and row[0])


def _day(anchor, offset):
    return (date.fromisoformat(anchor) + timedelta(days=offset)).isoformat()


def _category(row, catalog):
    name = row["name"]
    if _SPORT.search(name):
        return "sport"
    if _RUN.search(name):
        return "run"
    exercise = catalog[row["exerciseId"]]
    if exercise["kind"] == "力量" and row.get("measure", "reps") == "reps":
        return "strength"
    return "other"


def _parts(rows, catalog):
    parts = set()
    for r in rows:
        if r.get("phase", "work") != "work" or r.get("failed"):
            continue
        kind = _category(r, catalog)
        if kind in {"sport", "run"}:
            parts.add(kind)
        elif set(exercise_regions(r["exerciseId"])) & _LOWER:
            parts.add("lower")
    return parts


def _timed(row):
    # Seconds are per set. Legacy minutes describe the whole entry, so
    # never prorate them on a partially completed workout.
    if row.get("durationSeconds"):
        return row["durationSeconds"] * performed(row) * (2 if row.get("perSide") else 1) / 60
    if performed(row) == row["sets"]:
        return row.get("minutes")
    return None


def _mean(values):
    return round(mean(values), 2) if values else None


def _fatigue_by_day(rows, metrics):
    """One value per day. A daily entry takes precedence over individual sets."""
    reports = defaultdict(list)
    for r in rows:
        if r.get("fatigue") is not None:
            reports[r["date"]].extend([r["fatigue"]] * performed(r))
    daily = {d:_mean(values) for d,values in reports.items()}
    daily.update({m["date"]:m["fatigue"] for m in metrics if m.get("fatigue") is not None})
    return daily


def _weeks(rows, metrics, catalog, today):
    """Compare four observed weeks. Gaps are never rest days or a zero baseline."""
    sets, fatigue = [], []
    for index in (3,2,1,0):
        end = _day(today, -7 * index)
        start = training_planner.window_start(end, 7)
        actual = [r for r in rows if start <= r["date"] <= end and performed(r)
                  and r.get("phase", "work") == "work"]
        signals = _fatigue_by_day(actual, [m for m in metrics if start <= m["date"] <= end])
        sets.append(sum(performed(r) for r in actual if _category(r,catalog) == "strength") or None)
        fatigue.append(_mean(list(signals.values())))
    # Use an opt-in reduction only when both measures are above each
    # preceding week. No inference from volume alone or from missing data.
    reason = ""
    if (None not in sets and None not in fatigue and sets[-1] > max(sets[:-1])
            and fatigue[-1] > max(fatigue[:-1])):
        reason = f"近 7 天力量 {sets[-1]} 组，平均疲劳 {fatigue[-1]:g} 级，均高于此前三周各周记录"
    return dict(sets=sets, fatigue=fatigue, reason=reason)


def _load(rows, metrics, catalog, today, days):
    start = training_planner.window_start(today,days)
    actual = [r for r in rows if start <= r["date"] <= today and performed(r) and
              r.get("phase", "work") == "work"]
    groups = defaultdict(list)
    sources = []
    for row in actual:
        kind = _category(row, catalog)
        groups[kind].append(row)
        sources.append(dict(id=row["id"], date=row["date"], exerciseId=row["exerciseId"], name=row["name"],
                            type=kind, sets=performed(row), setRole=row.get("setRole"), perSide=bool(row.get("perSide")),
                            side=row.get("side"), weight=row["weight"] if kind=="strength" and not row.get("weightUnknown") else None,
                            reps=row["reps"] if kind=="strength" else None, minutes=_timed(row),
                            meters=(row["distanceMeters"] * performed(row) * (2 if row.get("perSide") else 1)
                                    if row.get("distanceMeters") else None)))
    valid = [m for m in metrics if start <= m["date"] <= today]
    sleep = [m["sleep"] for m in valid if m.get("sleep") is not None]
    signals = list(_fatigue_by_day(actual, valid).values())
    strength = groups["strength"]
    result = dict(start=start, end=today, days=len({r["date"] for r in actual}), sources=sources,
                  strengthSets=sum(map(performed, strength)), sleepDays=len(sleep), sleepHours=_mean(sleep),
                  fatigue=_mean(signals), fatigueDays=len(signals),
                  strengthReps=sum(r["reps"]*performed(r)*(2 if r.get("perSide") else 1) for r in strength),
                  **load_totals(strength))
    for kind in ("run", "sport", "other"):
        matches = groups[kind]
        times = [_timed(r) for r in matches]
        result[kind+"Days"] = len({r["date"] for r in matches})
        result[kind+"Minutes"] = round(sum(times), 2) if times and None not in times else None
        result[kind+"Unknown"] = times.count(None)
    run = [r for r in sources if r["type"] == "run"]
    result["runMeters"] = round(sum(r["meters"] for r in run), 2) if run and all(r["meters"] for r in run) else None
    return result


def _constraints(data, dates, catalog):
    if not isinstance(data, dict) or set(data) - {"ballDates", "unavailable", "minutes"}:
        raise ValueError("请核对本次七天的临时安排。")
    ball = data.get("ballDates", [])
    blocked = data.get("unavailable", {})
    limits = data.get("minutes", {})
    if (type(ball) is not list or len(ball) > 7 or any(type(day) is not str or day not in dates for day in ball)
            or type(blocked) is not dict or type(limits) is not dict or set(blocked) - dates or set(limits) - dates):
        raise ValueError("临时安排应在未来七天内。")
    equipment = {e["equipment"] for e in catalog.values()}
    if (any(type(v) is not int or not 5 <= v <= 180 for v in limits.values()) or
            any(type(names) is not list or len(names) > len(equipment) or
                any(type(n) is not str or n not in equipment for n in names) for names in blocked.values())):
        raise ValueError("请从器械列表中选择，时长应为五至一百八十分钟。")
    return dict(ballDates=sorted(set(ball)), unavailable={d:sorted(set(v)) for d,v in blocked.items()}, minutes=limits)


def _raw_slot(db, uid, day):
    task = db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",
                      (uid, day)).fetchone()
    length = db.execute("SELECT minutes FROM training_windows WHERE user_id=? AND date=?", (uid, day)).fetchone()
    return dict(task=list(task) if task else None, minutes=length[0] if length else None)


def _day_revision(db, uid, day):
    """All and only the affected training day. No private values in the receipt."""
    ids = [row[0] for row in db.execute("SELECT id FROM workouts WHERE user_id=? AND date=?", (uid, day))]
    markers = [tuple(r) for r in db.execute("SELECT task,revision FROM daily_task_revisions WHERE user_id=? "
                                           "AND date=? AND task='training'", (uid, day))]
    locks = [tuple(r) for r in db.execute("SELECT locked,revision FROM week_task_locks WHERE user_id=? "
                                         "AND date=? AND task='training'", (uid, day))]
    return digest([uid, day, diary_guard.stamp(db, uid), _raw_slot(db, uid, day), markers, locks,
                   daily_tasks.training_time_held(db, uid, day), workout_sets._versions(db, uid, ids)])


def _day_info(db, uid, day, rows, now, config, defaults, catalog, constraints):
    today = now.date().isoformat()
    state = dict(today=day, workouts=rows, metrics=[], meals=[])
    timeline = daily_tasks.timeline(db, uid, state, now, config)["items"]
    task = next(t for t in timeline if t["key"] == _TASK)
    at, duration = schedule.window(db, uid, day, config)
    spans = schedule._ranges(db, uid, day)
    latest = minutes(config["end"])
    # Only block times actually given by the user. A default reminder does
    # not prove a meal is fixed, nor an empty calendar that a day is free.
    meals = dict(db.execute("SELECT slot,json_extract(data,'$.end') FROM planned_meals WHERE user_id=? AND date=? "
                            "AND json_extract(data,'$.start') IS NOT NULL", (uid, day)))
    for item in timeline:
        name = item["key"]
        if not (item["customTime"] or name in meals or name in defaults):
            continue
        start = minutes(item["time"])
        if name == "bed":
            latest = min(latest, start)
        elif name in daily_tasks.MEALS and item["status"] != "skipped":
            end = minutes(meals[name]) if meals.get(name) else start + 30
            spans.append((start, max(start+1, end)))
    lock = db.execute("SELECT locked FROM week_task_locks WHERE user_id=? AND date=? AND task='training'",
                      (uid, day)).fetchone()
    parts = _parts(rows, catalog)
    sport = "sport" in parts
    if day in constraints["ballDates"]:
        parts.add("sport")
    pending = bool(next_training._sync_pending(db, uid, day))
    held = bool(task.get("timeHeld"))
    started = any(performed(r) or r.get("failed") or r.get("failedReps") for r in rows)
    active = task["status"] != "planned" or started
    default_locked = task["customTime"] and day >= today
    fixed = bool(lock[0]) if lock else default_locked
    permanent = active or held or sport or pending
    status = "fixed" if permanent or fixed else "adjustable" if task["customTime"] or "training" in defaults else "tentative"
    busy = sorted(spans)
    clock = None if held else at
    remaining = min(duration, constraints["minutes"].get(day, 180))
    current = now.hour*60 + now.minute + int(bool(now.second or now.microsecond)) if day == today else 0
    reason = "同步待核对" if held or pending else "球赛" if sport else "已开始" if started else ""
    return dict(date=day, task=_TASK, revision=task["revision"], state=status, status=task["status"],
                clock=clock, minutes=duration, limit=remaining, rows=rows, parts=parts, busy=busy, end=latest,
                now=current, reason=reason, locked=fixed, canLock=bool(rows) and not permanent, held=held or pending,
                blocked=constraints["unavailable"].get(day, []), manualSport=day in constraints["ballDates"],
                marker=_day_revision(db, uid, day))


def _blocked(day, workouts, catalog):
    return any(catalog[r["exerciseId"]]["equipment"] in day["blocked"] for r in workouts)


def _overlap(parts, adjacent):
    if "lower" in parts and "sport" in adjacent:
        return "相邻日有球赛，错开下肢训练"
    if "lower" in parts and "lower" in adjacent:
        return "下肢训练连续两天"
    if ("lower" in parts and "run" in adjacent) or ("run" in parts and "lower" in adjacent):
        return "跑步与下肢训练相邻"
    return ""


def _adjacent(days, target, skip=None):
    sides = set()
    for offset in (-1, 1):
        day = days.get(_day(target, offset))
        if not day or day["date"] == skip or day["status"] == "skipped":
            continue
        if day["date"] < target and day["missed"]:
            continue
        sides.update(day["parts"])
    return sides


def _required(rows):
    """Use the daily solver's whole-session estimate, including prep, setup and rest."""
    return day_fit.fit(rows, 180)["fullMinutes"]


def _short(rows, limit):
    """No silent removal of an exercise, warm-up or individually recorded set."""
    initial = _required(rows)
    if not initial:
        return None
    cap = min(limit, initial-1, max(5, ceil(initial * .7)))
    fit = day_fit.fit(rows, cap, strategy="balance")
    if not fit["feasible"] or len(fit["kept"]) != len(rows) or not fit["removed"]:
        return None
    if any(r.get("setGroup") or r.get("phase","work") != "work" or r.get("measure","reps") != "reps"
           or r.get("setRole") == "top" for r in fit["removed"]):
        return None
    return fit["kept"]


def _candidate(db, uid, source, days, target, catalog, *, shorten=False):
    from .store import can_move_workout
    day = days[target]
    original = source["date"]
    same = original == target
    if day["state"] == "fixed" or day["manualSport"] or not same and day["rows"]:
        return None
    if not same and not source.get("new") and not can_move_workout(db, uid, original, target):
        return None
    if _blocked(day, source["rows"], catalog) or _overlap(source["parts"], _adjacent(days, target, original)):
        return None
    limit = day["limit"]
    rows = _short(source["rows"], limit) if shorten else source["rows"]
    if not rows:
        return None
    required = _required(rows)
    if required is None or required > limit:
        return None
    length = max(5, required) if shorten else min(source["minutes"], limit)
    # A shorter window with all exercises intact can still fit an unchanged plan.
    length = max(length, required)
    earliest = max(minutes(day["clock"]), day["now"])
    at = schedule.first_free(day["busy"], earliest, day["end"], length)
    if at is None and not shorten and length > max(5, required):
        length = max(5, required)
        at = schedule.first_free(day["busy"], earliest, day["end"], length)
    if at is None:
        return None
    clock = schedule.clock(at)
    if same and not shorten and not source.get("new") and clock == source["clock"] and length == source["minutes"]:
        return None
    budget = day_fit.fit(rows, length)
    if not budget["feasible"] or budget["removed"]:
        return None
    return dict(date=target, clock=clock, minutes=length, required=required, rows=rows,
                assumptions=budget["assumptions"])


def _proposal(source, kind, candidate=None):
    """Public explanation and private write intent are separate. The browser returns only a key."""
    rows = candidate["rows"] if candidate else []
    date_from = source["date"]
    after = {k:candidate[k] for k in ("date","clock","minutes","required")} if candidate else None
    initial = [] if source.get("new") else source["rows"]
    old_sets = sum(r["sets"] for r in initial)
    new_sets = sum(r["sets"] for r in rows)
    target = after["date"] if after else date_from
    key = f"{date_from}/{kind}/{target}"
    summaries = []
    for i, row in enumerate(rows):
        old = initial[i] if initial else {}
        summaries.append(dict(name=row["name"], exerciseId=row["exerciseId"], sets=row["sets"],
                              beforeSets=old.get("sets"), phase=row.get("phase", "work"),
                              weight=None if row.get("weightUnknown") else row.get("weight"),
                              reps=row["reps"] if row.get("measure","reps") == "reps" else None,
                              perSide=bool(row.get("perSide")), side=row.get("side"), setRole=row.get("setRole"),
                              durationSeconds=row.get("durationSeconds"), rest=row.get("rest")))
    impact = ("原日标记跳过，保留原计划，不计入实绩。" if kind == "skip" else
              "只添加这一天，不改变其他日程。" if kind == "add" else
              ("原日标记跳过，" if target != date_from else "") +
              (f"少练 {old_sets-new_sets} 组，不另行补练。" if kind == "shorten" else
               "保留原有组次和重量。"))
    public = {"key":key, "kind":kind, "from":None if not initial else {
                  "date":date_from, "clock":source["clock"], "minutes":source["minutes"]},
              "to":after, "beforeSets":old_sets, "afterSets":new_sets, "workouts":summaries, "impact":impact,
              "assumptions":candidate["assumptions"] if candidate else []}
    return public, rows


def _issue(day, days, today, catalog, cautious, comparison=None):
    rows = day["rows"]
    if day["status"] != "planned" or not rows or day["held"] or day["reason"] in ("球赛", "已开始"):
        return ""
    required = _required(rows)
    if required is None:
        return _MISSING_TIME
    if day["missed"]:
        return "原计划未开始"
    if day["manualSport"]:
        return "当天有临时球赛"
    if _blocked(day, rows, catalog):
        return "当天器械不可用"
    conflict = _overlap(day["parts"], _adjacent(days,day["date"]))
    if conflict:
        return conflict
    if required > day["limit"] or day["limit"] < day["minutes"]:
        return "训练时长超过当天上限"
    start = minutes(day["clock"])
    if (start < day["now"] or schedule.first_free(day["busy"], start, day["end"], day["minutes"]) != start):
        return "原时段已过或与日程冲突"
    if day["state"] != "fixed" and day["date"] <= _day(today,1):
        if comparison and comparison["reason"] and any(_category(r,catalog)=="strength" for r in rows):
            return comparison["reason"] + "，按恢复反馈可少练几组"
        if cautious:
            return "近期恢复反馈提示可减量"
    return ""


def _choices(db, uid, source, days, dates, catalog, reason):
    recovery = "恢复反馈" in reason
    # Preserve the original day if it can fit, then move forward only.
    targets = [d for d in dates if d >= source["date"]]
    for short in (True, False) if recovery else (False, True):
        if recovery and not short:
            continue
        for day in targets:
            match = _candidate(db, uid, source, days, day, catalog, shorten=short)
            if match:
                yield _proposal(source, "shorten" if short else "move", match)
                break
    if not recovery:
        yield _proposal(source,"skip")


def _show_day(day, issue):
    return dict(date=day["date"], task=_TASK, revision=day["revision"], state=day["state"],
                status=day["status"], reason=issue or day["reason"], conflict=bool(issue),
                clock=day["clock"], minutes=day["minutes"], limit=day["limit"], locked=day["locked"],
                canLock=day["canLock"], names=list(dict.fromkeys(w["name"] for w in day["rows"])),
                sport="sport" in day["parts"], manualSport=day["manualSport"],
                recordIds=[w["id"] for w in day["rows"]])


def _new_sessions(db, uid, today, dates, days, catalog, profile, records, metrics, quota, excluded):
    """Use the existing training draft for empty days, never replace saved activities."""
    if quota <= 0:
        return
    tests = [dict(row) for row in db.execute(
        "SELECT date,metric,value FROM performance_benchmarks WHERE user_id=? AND date BETWEEN ? AND ? "
        "AND metric IN ('squat-max','bench-max','deadlift-max') ORDER BY date,id",
        (uid,_day(today,-29),today))]
    state = dict(profile=profile, exercises=list(catalog.values()), workouts=records,
                 metrics=metrics, today=today, liftTests=tests)
    draft = training_planner.recommend(state, today)["draft"]
    sessions = defaultdict(list)
    for row in draft["workouts"]:
        candidate = {k:row[k] for k in (*next_training.PLAN_FIELDS, "name", "exerciseId") if row.get(k) is not None}
        exercise = catalog[row["exerciseId"]]
        if not candidate["weight"] and exercise["kind"]=="力量" and exercise["equipment"]!="徒手":
            candidate["weightUnknown"] = True
        candidate["completedSets"] = 0
        candidate["date"] = row["date"]
        sessions[row["date"]].append(candidate)
    pool = {day for day in dates if day not in excluded and not days[day]["rows"]}
    projected = dict(days)
    # A partial acceptance reruns the planner. Account for each already
    # scheduled main lift once, including intentional repeat days in a split.
    scheduled = Counter(next((r["exerciseId"] for r in days[d]["rows"]
                              if r.get("phase", "work") == "work"), None) for d in dates)
    for preferred, rows in sessions.items():
        if not pool or not quota:
            break
        main = next((r["exerciseId"] for r in rows if r.get("phase", "work") == "work"), None)
        if main is not None and scheduled[main]:
            scheduled[main] -= 1
            continue
        parts = _parts(rows, catalog)
        # Existing dates win. Additions can shift around them, never shift them.
        for day in sorted(pool, key=lambda d: (abs(dates.index(d) - dates.index(preferred)), d)):
            source = dict(projected[day], rows=rows, new=True, parts=parts)
            candidate = _candidate(db, uid, source, projected, day, catalog)
            if not candidate:
                continue
            proposal, payload = _proposal(source, "add", candidate)
            actual = [w for w in records if w["date"] <= today]
            for projected_row, row in zip(proposal["workouts"],payload):
                if _category(row, catalog) == "strength":
                    projected_row["reference"] = next(strength_history.recent_loads(actual,dict(row,date=day)),None)
            yield day, (proposal, payload)
            pool.remove(day)
            quota -= 1
            projected[day] = source
            break


def _build(store, db, uid, now, constraints):
    today = now.date().isoformat()
    dates = [_day(today,i) for i in range(7)]
    catalog = store.exercise_map(db, uid)
    limits = _constraints(constraints, set(dates), catalog)
    profile = store.read_profile(db, uid)
    defaults = schedule.overrides(db, uid)
    config = {**schedule.DEFAULT, **defaults}
    start = training_planner.window_start(today)
    records = store.records(db, uid, "workouts", start, _day(today,7))
    metrics = store.records(db, uid, "metrics", start, today)
    loads = {str(length):_load(records, metrics, catalog, today, length) for length in (7,28)}
    comparison = _weeks(records, metrics, catalog, today)
    active = training_planner.working_rows(records,today)
    readiness = training_planner.readiness(active,metrics,today,attempts=records)
    train = training_planner.settings(profile)
    frequency = len(train["customDays"]) if train["split"]=="custom" else profile.get("trainingDays")
    goal = training_planner.GOAL_BY_ID.get(train["goal"]) or next(
        (training_planner.GOAL_BY_LEGACY[value] for value in profile.get("goals",[])
         if value in training_planner.GOAL_BY_LEGACY), None)
    grouped = defaultdict(list)
    for row in records:
        grouped[row["date"]].append(row)
    days = {}
    for offset in range(-7,8):
        day = _day(today, offset)
        rows = next_training._calendar_order(grouped[day])
        info = _day_info(db, uid, day, rows, now, config, defaults, catalog, limits)
        if profile.get("sessionMinutes") is not None:
            info["limit"] = min(info["limit"], profile["sessionMinutes"])
        info["missed"] = day < today and info["status"] == "planned" and bool(rows)
        days[day] = info
    changes, intents, display, blocked = [], {}, [], []
    reserved = set()
    projected, available = dict(days), dict(days)
    for day, info in days.items():
        if day > dates[-1] or day < today and not info["missed"]:
            continue
        issue = _issue(info, projected, today, catalog, readiness["status"]=="cautious", comparison)
        view = _show_day(info, issue)
        if day >= today:
            display.append(view)
        if not issue:
            continue
        if info["state"]=="fixed" or issue == _MISSING_TIME:
            blocked.append(view)
            continue
        choices = []
        for public, rows in _choices(db, uid, info, available, dates, catalog, issue):
            choices.append(public)
            intents[public["key"]] = (public, rows)
            if public["to"]:
                reserved.add(public["to"]["date"])
        if choices:
            changes.append(dict(view, choices=choices))
            # The first feasible option is the visible proposal. Reserve its
            # destination in memory to avoid double-booking, but don't offer
            # any change which needs an earlier proposal to have been saved.
            destination = choices[0]["to"]
            if destination and destination["date"] != day:
                target = destination["date"]
                projected[day] = dict(info, rows=[], parts=set(), status="skipped", missed=False)
                projected[target] = available[target] = dict(info, date=target, missed=False)
    occupied = sum(bool(days[d]["rows"]) or days[d]["manualSport"] for d in dates)
    # Missed sessions take priority. Generating a replacement for an unresolved
    # session would create two plausible copies of the same training.
    if frequency and not changes and not blocked:
        for day, (public, rows) in _new_sessions(db, uid, today, dates, days, catalog, profile, records,
                                                 metrics, frequency - occupied, reserved):
            intents[public["key"]] = (public, rows)
            changes.append(dict(_show_day(days[day],""), reason="按训练目标补齐可用训练日",
                                choices=[public], names=list(dict.fromkeys(w["name"] for w in rows))))
    total = len(changes)
    summary = f"{total} 项可调整" if total else ("请核对训练安排" if blocked else
              "已安排的训练无需调整" if occupied else "暂无可排入的训练，先核对训练目标与器械")
    all_views = dict(summary=summary, date=today, goal=goal and goal["name"], frequency=frequency,
                     days=display, changes=changes, blocked=blocked, constraints=limits,
                     equipment=sorted({r["equipment"] for r in catalog.values()} - {"徒手","未指定"}),
                     load=loads, recovery=readiness["reasons"],comparison=comparison,
                     goalKind=goal and goal["kind"])
    # Bind identity, confirmed versions, task settings and source rows. Do not
    # expose the contents of a schedule or free-text notes in the browser.
    marks = [d["marker"] for d in days.values()]
    spans = [tuple(r) for r in db.execute("SELECT revision FROM busy_spans JOIN busy_revisions ON busy_id=id "
                                         "WHERE user_id=? AND end>? AND start<? ORDER BY id",
                                         (uid, today+"T00:00:00",_day(today,7)))]
    proofs = workout_sets._versions(db, uid, [r["id"] for r in records])
    token = digest([uid, diary_guard.profile_revision(db, uid, planning=True), schedule.preference_revision(db, uid),
                    all_views, marks, spans, proofs])
    return dict(all_views, token=token), intents


def _lock(db, uid, data, preview):
    if type(data.get("locked")) is not bool or type(data.get("date")) is not str:
        raise ValueError("请选择要锁定的训练。")
    allowed = [r for r in (*preview["days"], *preview["changes"], *preview["blocked"])
               if r["date"]==data["date"] and r["canLock"] and r["locked"] != data["locked"]]
    if not allowed:
        raise workout_sets.StaleWorkout(_STALE)
    db.execute("INSERT INTO week_task_locks VALUES(?,?,'training',?,lower(hex(randomblob(16)))) "
               "ON CONFLICT(user_id,date,task) DO UPDATE SET locked=excluded.locked, revision=excluded.revision",
               (uid,data["date"],int(data["locked"])))
    return dict(ok=True, date=data["date"], locked=data["locked"])


def _scope(db, uid, affected):
    # A subsequent sync can acquire ownership without changing any set.
    # Reversing a local create or move at that point needs a fresh review.
    ownership = []
    for day in affected:
        ids = [tuple(r) for r in db.execute("""
            SELECT i.local_id,i.stable_id FROM diary_identity i JOIN workouts w
            ON w.user_id=i.user_id AND i.local_id=CAST(w.id AS TEXT)
            WHERE i.user_id=? AND i.kind='work' AND w.date=? ORDER BY i.local_id""", (uid, day))]
        versions = [tuple(r) for r in db.execute("""
            SELECT local_id,remote_id,fingerprint,server_hash,protected FROM diary_base
            WHERE user_id=? AND day=? AND kind='work' ORDER BY local_id""", (uid, day))]
        ownership.append((day, ids, versions))
    return digest([uid, diary_guard.stamp(db,uid), ownership, [_day_revision(db,uid,d) for d in affected]])


def _safe(db, uid, dates):
    if any(next_training._sync_pending(db, uid, d) or daily_tasks.training_time_held(db, uid, d) for d in dates):
        raise workout_sets.StaleWorkout(_STALE)


def _restore_group(db, row):
    if row.get("setGroup") is not None:
        db.execute("INSERT OR IGNORE INTO workout_set_members VALUES (?,?,?,?)",
                   (row["id"], row["setGroup"], row["setIndex"], row.get("phaseOverride")))


def _window(db, uid, day, length):
    if length is None:
        db.execute("DELETE FROM training_windows WHERE user_id=? AND date=?", (uid,day))
    else:
        db.execute("INSERT INTO training_windows VALUES(?,?,?) ON CONFLICT(user_id,date) "
                   "DO UPDATE SET minutes=excluded.minutes WHERE minutes!=excluded.minutes", (uid,day,length))


def _apply(store, db, uid, choice, rows, key, signature, today):
    """A saved change owns only its exact slots and the affected, unstarted sets."""
    original = choice["from"] and choice["from"]["date"]
    destination = choice["to"] and choice["to"]["date"]
    affected = sorted({original,destination} - {None})
    _safe(db, uid, affected)
    slots = {d:_raw_slot(db, uid, d) for d in affected}
    previous = {r["id"]:r for r in store.records(db,uid,"workouts",original,original)} if original else {}
    if any(performed(r) or r.get("failed") for r in previous.values()):
        raise workout_sets.StaleWorkout(_STALE)
    created, changed = [], []
    for row in rows:
        if choice["kind"]=="add":
            result = store.write(db,uid,"workouts","POST",None,{**row,"date":destination})
            created.append(result["id"])
        else:
            before = previous[row["id"]]
            if row["sets"] != before["sets"] or original != destination:
                changed.append(dict(id=row["id"], date=original, sets=before["sets"]))
                store.write(db,uid,"workouts","PUT",row["id"],{"date":destination, "sets":row["sets"]})
                _restore_group(db,before)
    if original and original != destination:
        daily_tasks.update(db,uid,original,dict(task=_TASK, status="skipped"))
    if destination:
        daily_tasks.update(db,uid,destination,dict(task=_TASK, clock=choice["to"]["clock"], status=None))
        _window(db,uid,destination,choice["to"]["minutes"])
    snapshot = dict(slots=slots, created=created, changed=changed)
    # No names, private notes, media or exercise payloads in the receipt.
    result = dict(ok=True, date=today, kind=choice["kind"], dates=affected, before=choice["from"], after=choice["to"],
                  beforeSets=choice["beforeSets"], afterSets=choice["afterSets"], undoToken=key)
    db.execute("INSERT INTO week_task_receipts VALUES(?,?,?,?,?,?,?)",
               (uid,key,signature,int(time())+_UNDO_SECONDS,_scope(db,uid,affected),
                json.dumps(snapshot),json.dumps(result)))
    return dict(result, repeated=False)


def _receipt(db, uid, key):
    return db.execute("SELECT * FROM week_task_receipts WHERE user_id=? AND request_hash=?", (uid,key)).fetchone()


def _check(db, uid, receipt, today):
    if not receipt or not 0 < receipt["expires"] - time() <= _UNDO_SECONDS:
        raise workout_sets.StaleWorkout("撤销或重试已过期，请打开训练日记核对。")
    result = json.loads(receipt["result"])
    if result.get("date") != today or receipt["scope"] != _scope(db,uid,result["dates"]):
        raise workout_sets.StaleWorkout(_STALE)
    _safe(db, uid, result["dates"])
    return result


def _undo(store, db, uid, key, today):
    if not isinstance(key,str) or not re.fullmatch("[a-f0-9]{64}",key):
        raise ValueError("撤销凭据无效。")
    receipt = _receipt(db,uid,key)
    result = _check(db,uid,receipt,today)
    dates = result["dates"]
    if result.get("undone"):
        return dict(result,repeated=True)
    snapshot = json.loads(receipt["snapshot"])
    current = {r["id"]:r for d in dates for r in store.records(db,uid,"workouts",d,d)}
    for ident in snapshot["created"]:
        if performed(current[ident]) or current[ident].get("failed"):
            raise workout_sets.StaleWorkout(_STALE)
        store.write(db,uid,"workouts","DELETE",ident,{})
    for row in snapshot["changed"]:
        before = current[row["id"]]
        if performed(before) or before.get("failed"):
            raise workout_sets.StaleWorkout(_STALE)
        store.write(db,uid,"workouts","PUT",row["id"],{"date":row["date"], "sets":row["sets"]})
        _restore_group(db,before)
    for d, slot in snapshot["slots"].items():
        if slot["task"] is None:
            db.execute("DELETE FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",(uid,d))
        else:
            clock,status = slot["task"]
            daily_tasks.update(db,uid,d,dict(task=_TASK,clock=clock,status=status))
        _window(db,uid,d,slot["minutes"])
    response = dict(ok=True,undone=True,date=today,dates=dates)
    db.execute("UPDATE week_task_receipts SET scope=?, snapshot='{}', result=? WHERE user_id=? AND request_hash=?",
               (_scope(db,uid,dates),json.dumps(response),uid,key))
    return dict(response,repeated=False)


def dispatch(store, db, uid, action, data, *, now=None):
    """Read first. Rebuild on confirmation under the caller's write transaction."""
    allowed = {"preview":{"constraints"}, "lock":{"constraints","confirm","token","date","locked"},
               "apply":{"constraints","confirm","token","requestId","choice"}, "undo":{"confirm","undoToken"}}
    if (not isinstance(data,dict) or action not in allowed or set(data) - allowed[action] or
            action!="preview" and data.get("confirm") is not True):
        raise ValueError("请先核对并确认本次周计划操作。")
    now = now or datetime.now()
    today = now.date().isoformat()
    if action == "preview":
        return _build(store,db,uid,now,data.get("constraints",{}))[0]
    with next_training._atomic(db):
        if action == "undo":
            return _undo(store,db,uid,data.get("undoToken"),today)
        if action == "apply":
            run = next_training._request_key("week",data)
            key = digest([uid,run])
            signature = digest([uid,data])
            previous = _receipt(db,uid,key)
            if previous:
                if previous["signature"] != signature:
                    raise workout_sets.StaleWorkout(_STALE)
                result = _check(db,uid,previous,today)
                if result.get("undone"):
                    raise workout_sets.StaleWorkout("本次变更已撤销，请重新核对。")
                return dict(result,repeated=True)
        preview, intents = _build(store,db,uid,now,data.get("constraints",{}))
        if preview["token"] != data.get("token"):
            raise workout_sets.StaleWorkout(_STALE)
        if action == "lock":
            return _lock(db,uid,data,preview)
        option = data.get("choice")
        if not isinstance(option,str) or option not in intents:
            raise ValueError("请选择当前可用的方案。")
        db.execute("DELETE FROM week_task_receipts WHERE user_id=? AND expires<?", (uid,int(time())))
        return _apply(store,db,uid,*intents[option],key,signature,today)
