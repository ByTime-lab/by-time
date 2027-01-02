"""One bounded read of today's diary. No imports, assignments or remote lookups."""
from datetime import timedelta
from itertools import islice
from statistics import mean

from . import (daily_tasks, day_fit, diary_guard, focus_clock, meal_budget, meal_changes, metric_changes,
               next_training, planning, reminders, schedule, strength_history, training_planner,
               week_agent, workout_sets)
from .diary_sync import digest

ROW_KEYS=("id","name","exerciseId","sets","reps","weight","weightUnknown","completedSets","done",
          "failed","failedReps","side","perSide","setGroup","setIndex","flowStart","flowPosition","flowSize","phase","setRole","measure",
          "rest","planRestSeconds","flowAnchor","flowMove","minimumOpenSets","historyOrder","minutes","durationSeconds","distanceMeters","effort","reserve","fatigue","equipment")


def project(row):
    """Only exercise facts. Do not copy free-text remarks, symptoms or video data."""
    return {k:row[k] for k in ROW_KEYS if row.get(k) is not None}


def _profile(profile):
    choice=training_planner.settings(profile)["goal"]
    goal=training_planner.GOAL_BY_ID.get(choice) or next(
        (training_planner.GOAL_BY_LEGACY[key] for key in profile.get("goals",[])
         if key in training_planner.GOAL_BY_LEGACY),None)
    return goal["name"] if goal else None


def _recovery(metrics,today):
    days=[{k:row[k] for k in ("id","date","sleep","fatigue","sleepQuality") if row.get(k) is not None}
          for row in reversed(metrics) if any(row.get(k) is not None for k in ("sleep","fatigue","sleepQuality"))]
    nights=[day["sleep"] for day in days if "sleep" in day]
    todays=next((row for row in metrics if row["date"]==today),{})
    return dict(days=days, sleepCount=len(nights), average=round(mean(nights),2) if nights else None,
                sleep=todays.get("sleep"), hasSleep=any(todays.get(k) is not None for k in metric_changes.SLEEP),
                fatigue=next((day["fatigue"] for day in days if "fatigue" in day),None))


def snapshot(store,db,uid,now,keep=None,*,equipment=None):
    today=now.date().isoformat()
    start=training_planner.window_start(today)
    end=(now.date()+timedelta(days=6-now.weekday())).isoformat()
    profile=store.read_profile(db,uid)
    goal=_profile(profile)
    training=training_planner.settings(profile)
    frequency=len(training["customDays"]) if training["split"]=="custom" else profile.get("trainingDays")
    catalog=store.exercise_map(db,uid)
    available=planning.available_equipment(profile["equipment"],catalog.values()) if profile.get("equipment") else None
    config=schedule.settings(db,uid)
    plans=schedule.overrides(db,uid)
    at,duration=schedule.window(db,uid,today,config)
    movements=store.records(db,uid,"workouts",start,end)
    rows=day_fit.ordered([dict(r,equipment=catalog[r["exerciseId"]]["equipment"])
                          for r in movements if r["date"]==today])
    meals=store.records(db,uid,"meals",today,today)
    metrics=metric_changes.decorate(db,uid,store.records(db,uid,"metrics",
                                    training_planner.window_start(today,7),today))
    agenda=daily_tasks.timeline(db,uid,dict(workouts=rows,meals=meals,metrics=metrics,today=today),now,config)
    tasks={r["key"]:r for r in agenda["items"]}
    task=tasks["training"]
    progress=focus_clock.planning(db,uid,today) if task["status"]=="active" else None
    dinner=tasks["dinner"]
    busy=[dict(start=max(a,0),end=min(b,1440),source="本机忙闲")
          for a,b in schedule._ranges(db,uid,today) if b>0 and a<1440]
    budget=meal_budget.for_day(db,uid,today,meals)
    accepted={p["key"]:p for p in budget["plans"]}
    for name in ("breakfast","lunch"):
        item=tasks[name]
        if item["actual"] or item["status"]!="planned":
            continue
        entry=accepted.get(name,{})
        if not (entry or item["customTime"] or name in plans):
            continue
        start_at=daily_tasks.minutes(item["time"])
        span=meal_minutes(entry)
        busy.append(dict(start=start_at,end=start_at+span,source=item["label"]))
    pending=[r for r in rows if not r.get("failed") and r["completedSets"]<r["sets"]]
    # Match day_fit: explicit main stays fixed; otherwise use the first
    # available working set. An empty kit deliberately means bodyweight only.
    gear=available if equipment is None else equipment
    def matches(r):
        if r.get("phase","work")!="work":
            return False
        if keep is not None:
            return r["exerciseId"]==keep
        tool=r.get("equipment")
        return gear is None or not tool or tool=="徒手" or tool in gear
    lift=next((r for r in pending if matches(r)),None)
    if lift is None:
        lift=next((r for r in rows if matches(r)),None)
    past=[r for r in movements if r["date"]<today]
    previous=strength_history.latest_actual(past,lift) if lift else None
    recent=list(islice(strength_history.recent_loads(past,lift),3)) if lift and lift.get("measure","reps")=="reps" else []
    scope=diary_guard.journal_version(db,uid)
    clock=now.astimezone()
    info=dict(
        date=today,timezone=clock.strftime("%z"),asOf=clock.isoformat(timespec="minutes"),
        source="本机日记与已录入的时段", goal=goal,
        range=dict(start=start,end=today), week=strength_history.week_progress(movements,today,today,frequency),
        equipment=sorted(available) if available is not None else None,
        equipmentChoices=sorted({w["equipment"] for w in pending if w["equipment"]!="徒手"}),
        recovery=_recovery(metrics,today), busy=busy, budget=budget, previous=previous, recent=recent,
        tasks=[dict(key=t["key"],label=t["label"],clock=t["time"],status=t["status"],
                    actual=t["actual"],revision=t["revision"]) for t in agenda["items"]],
        training=dict(clock=at,minutes=duration,revision=task["revision"],status=task["status"],
                      elapsed=progress["elapsed"] if progress else None,
                      done=agenda["completed"],total=agenda["total"],next=agenda["exercise"],
                      locked=week_agent.locked(db,uid,today), held=bool(task.get("timeHeld")),
                      main=project(lift) if lift else None,rows=[project(r) for r in rows]),
        dinner=dict(clock=dinner["time"],minutes=meal_minutes(accepted.get("dinner",{})),
                    movable=dinner["status"]=="planned" and not dinner["actual"],
                    accepted="dinner" in accepted,status=dinner["status"],revision=dinner["revision"]),
        bed=tasks["bed"]["time"],end=config["end"],syncPending=bool(next_training._sync_pending(db,uid,today)),
        muted=reminders.muted(db,uid,today),alerts={k:config[reminders.TYPES[k][0]] for k in ("training","dinner")})
    # Changes in a referenced fact invalidate consent even when its visible value was edited back.
    dependencies=[uid,scope,progress["version"] if progress else None,
                  diary_guard.profile_revision(db,uid,planning=True),schedule.preference_revision(db,uid),
                  meal_changes.day_revision(db,uid,today),week_agent._scope(db,uid,[today]),
                  workout_sets._versions(db,uid,[w["id"] for w in past]),
                  [tuple(r) for r in db.execute("""SELECT b.id,v.revision FROM busy_spans b JOIN busy_revisions v
                  ON b.id=v.busy_id WHERE user_id=? AND substr(b.start,1,10)<=? AND substr(b.end,1,10)>=?
                  ORDER BY b.id""",(uid,today,today))],
                  {k:v for k,v in info.items() if k!="asOf"}]
    info["version"]=digest(dependencies)
    if progress and progress["due"] is not None:
        # An accepted preview retains the larger, original rest allowance. A timer
        # extension changes the version, the ticking second alone does not.
        info["training"]["restDue"]=progress["due"]
    return info


def meal_minutes(entry):
    return (daily_tasks.minutes(entry["end"])-daily_tasks.minutes(entry["start"])
            if entry.get("start") and entry.get("end") else 30)
