"""Read-only, profile-scoped activity and recovery series for the insights card."""
from collections import defaultdict
from datetime import date, timedelta
import json

from . import daily_tasks, diary_reviews, journal, nutrition_totals
from .store import day


def _completed(row):
    if row.get("failed"):
        return 0
    return row.get("completedSets", row["sets"] if row.get("done") else 0)


def _formal(row):
    return row.get("phase", "work") == "work" and _completed(row) > 0


def _dose(row):
    """Only a measured success at exactly the same dose is a load comparison."""
    if (not _formal(row) or row.get("measure", "reps") != "reps" or row.get("weightUnknown")
            or row.get("weight") is None):
        return None
    return row["exerciseId"], row["reps"], row.get("perSide", False), row.get("setRole"), row.get("side")


def _prior(db, uid, start, wanted):
    """Scan the date index backwards once, stopping after the last matching day.

    Retain one numeric reference per dose, never a second copy of the history.
    A missing exercise can require the full index, including pre-grouped records.
    """
    result = {}
    if not wanted:
        return result
    current = None
    exercises = sorted({key[0] for key in wanted})
    # Common case: years of unrelated workouts, or a newly tried movement.
    # Filter in SQLite instead of decoding every unused set and note in Python.
    if len(exercises) > 256:
        exercises = []
    constraint = (" AND json_extract(data,'$.exerciseId') IN (" + ",".join("?"*len(exercises)) + ")"
                  if exercises else "")
    for rid, when, raw in db.execute(
            "SELECT id,date,data FROM workouts WHERE user_id=? AND date<?" + constraint + " ORDER BY date DESC,id DESC",
            (uid, start, *exercises)):
        if current != when and len(result) == len(wanted):
            break
        current = when
        row = json.loads(raw)
        key = _dose(row)
        if key not in wanted:
            continue
        best = result.get(key)
        if best is None or (best["date"] == when and row["weight"] >= best["weight"]):
            result[key] = dict(date=when, id=rid, weight=row["weight"])
    return result


def _links(db, uid, when, records):
    # Reuse the diary's exact-ID / manual / unambiguous day matching. A video
    # linked to ten sets is still one analysis. Never copy review text or paths.
    targets = {"meal": [], "work": [
        dict(id=w["id"], name=w["name"], group=w.get("setGroup"))
        for w in records if _completed(w) or w.get("failed")]}
    return [(set(r["linked"]), len(r["reps"]) if r["kind"] == "动作视频" else None,
             r.get("via") == "同日匹配")
            for r in diary_reviews._links(db, uid, when, targets) if r["kind"] != "餐食照片"]


def _moves(records, prior, reviews):
    groups, latest = {}, {}
    for row in records:
        key = _dose(row)
        previous = prior.get(key)
        if key is not None and (key not in latest or row["weight"] > latest[key]["weight"]):
            latest[key] = dict(date=row["date"], id=row["id"], weight=row["weight"])
        # A compact legacy entry may be several sets. Keep its editable ID and
        # count, not a guessed assignment of completion to individual sets.
        index = row.get("setIndex")
        group = (("row", row["id"]) if row.get("setGroup") is None
                 else ("group", row["setGroup"], row["exerciseId"]))
        move = groups.setdefault(group, dict(exerciseId=row["exerciseId"], name=row["name"], rows=[]))
        measure = row.get("measure", "reps")
        data = dict(id=row["id"], index=index, sets=row["sets"], completedSets=_completed(row),
                    phase=row.get("phase", "work"), measure=measure, failed=bool(row.get("failed")),
                    weight=None if row.get("weightUnknown") else row.get("weight"),
                    previous=None if previous is None else
                    {**previous, "delta": round(row["weight"]-previous["weight"], 4)})
        if measure == "reps":
            data["reps"] = row["reps"]
        if _formal(row) and row.get("videoTiming"):
            data["hasTiming"] = True
        for field in ("setRole", "perSide", "side", "failedReps", "durationSeconds", "distanceMeters", "minutes",
                      "rest", "effort", "effortMax", "reserve", "targets"):
            if row.get(field) is not None:
                data[field] = row[field]
        move["rows"].append(data)
    # No row from today's workout may be the previous session of another row.
    prior.update(latest)
    for move in groups.values():
        move["rows"].sort(key=lambda item: item["index"] or 0)
        ids = {r["id"] for r in move["rows"]}
        matches = [(reps, inferred) for linked, reps, inferred in reviews if not ids.isdisjoint(linked)]
        clips = [reps for reps, _ in matches if reps is not None]
        move.update(reviewCount=len(matches), videos=len(clips),
                    videoReps=clips[0] if len(clips) == 1 else None,
                    completedSets=sum(r["completedSets"] for r in move["rows"]),
                    inferred=any(inferred for _, inferred in matches))
    return list(groups.values())


def _training(db, uid, when, records, metric, has_task):
    # A checked task is not a workout. Keep task status alongside the diary's
    # current checklist, and do not backfill today's defaults onto past dates.
    if not records and not has_task:
        return None, None, None
    state = dict(today=when, workouts=records, metrics=[metric] if metric else [], meals=[])
    agenda = daily_tasks.timeline(db, uid, state, clocks={})
    item = next(row for row in agenda["items"] if row["key"] == "training")
    task = None
    if item["manual"] or item["customTime"] or agenda["total"]:
        task = dict(status=item["status"], manual=item["manual"],
                    clock=item["time"] if item["customTime"] else None)
    return task, agenda["total"] if records else None, agenda["completed"] if records else None


def _row(db, uid, when, metric, records, prior, has_task, has_reviews):
    task, total, completed = _training(db, uid, when, records, metric, has_task)
    reviews = _links(db, uid, when, records) if has_reviews else []
    formal = [row for row in records if _formal(row)]
    counted = [row for row in formal if row.get("measure", "reps") == "reps"]
    measured = [row["volume"] for row in counted if _dose(row) is not None]
    missing = sum(_completed(row) for row in counted if _dose(row) is None)
    known = round(sum(measured), 2) if measured else None
    return dict(date=when, metricId=metric.get("id"), weight=metric.get("weight"), waist=metric.get("waist"),
                sleep=metric.get("sleep"),
                sleepQuality=metric.get("sleepQuality"), fatigue=metric.get("fatigue"),
                completedWorkouts=metric.get("completedWorkouts"), task=task, totalSets=total, completedSets=completed,
                formalSets=sum(_completed(row) for row in formal) if records else None,
                failedSets=sum(row["sets"] for row in records if row.get("failed")),
                volume=known if not missing else None, knownVolume=known, unknownSets=missing,
                moves=_moves(records, prior, reviews), reviewCount=len(reviews))


def _summary(rows):
    sleeps = [r["sleep"] for r in rows if r["sleep"] is not None]
    intake = [dict(date=r["date"], **r.get("nutrition", {})) for r in rows]
    period = nutrition_totals.periods(intake, (len(rows),))[rows[-1]["date"]][str(len(rows))]
    work = [r for r in rows if r["moves"]]
    tasks = [r["task"] for r in rows if r["task"]]
    return dict(sleepDays=len(sleeps), averageSleep=sum(sleeps)/len(sleeps) if sleeps else None,
                weightDays=sum(r["weight"] is not None for r in rows),
                waistDays=sum(r["waist"] is not None for r in rows),
                intakeDays=period["recordedDays"], validKcalDays=period["valid"]["kcal"],
                averageKcal=period["mean"]["kcal"],
                workDays=sum(r["completedSets"] > 0 for r in work), recordedDays=len(work), taskDays=len(tasks),
                doneTasks=sum(t["status"] == "done" for t in tasks),
                totalSets=sum(r["totalSets"] for r in work) if work else None,
                completedSets=sum(r["completedSets"] for r in work) if work else None,
                formalSets=sum(r["formalSets"] for r in work) if work else None,
                volumeDays=sum(r["volume"] is not None for r in work))


def report(store, db, uid, end, days=7):
    """The caller opens one read transaction for a consistent cross-table snapshot."""
    if type(uid) is not int or uid not in (1, 2):
        raise ValueError("请选择有效的档案。")
    if type(days) not in (str, int) or str(days) not in ("1", "7", "28"):
        raise ValueError("请选择单日、七天或二十八天。")
    count = int(days)
    last = date.fromisoformat(day(end))
    first = last - timedelta(days=count-1)
    if first.year < 1900 or last > date.today():
        raise ValueError("请选择有效的历史日期。")
    start = first.isoformat()
    metrics = {r["date"]: r for r in store.records(db, uid, "metrics", start, end)}
    meals = store.records(db, uid, "meals", start, end)
    energy = journal.energy_days(db, uid, meals, end, count)
    records = store.records(db, uid, "workouts", start, end)
    by_day = defaultdict(list)
    for record in records:
        by_day[record["date"]].append(record)
    prior = _prior(db, uid, start, {_dose(row) for row in records} - {None})
    tasks = {r[0] for r in db.execute(
        "SELECT date FROM daily_tasks WHERE user_id=? AND date BETWEEN ? AND ? AND task='training'",
        (uid, start, end))}
    reviews = {r[0] for r in db.execute(
        "SELECT DISTINCT day FROM diary_reviews WHERE user_id=? AND day BETWEEN ? AND ?",
        (uid, start, end))} if uid == 2 else set()
    rows = []
    for offset in range(count):
        when = (first+timedelta(days=offset)).isoformat()
        rows.append(_row(db, uid, when, metrics.get(when, {}), by_day[when], prior,
                         when in tasks, when in reviews))
        budget = energy[offset]["budget"]
        if budget["mealCount"] or budget["plans"]:
            # Date is the navigation key. Keep names, photos, slot identities, meal
            # versions and user-provided text out of this numeric overview.
            rows[-1]["nutrition"] = {key: budget[key] for key in
                ("targets", "targetMode", "actual", "remaining", "available", "reserved", "mealCount",
                 "status", "estimated", "completeByNutrient", "completed")}
            rows[-1]["nutrition"]["planCount"] = len(budget["plans"])
    return dict(mode="personal" if uid == 2 else "demo", start=start, end=end, days=count,
                rows=rows, summary=_summary(rows))
