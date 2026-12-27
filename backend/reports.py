"""只读报告。共享、预览和导出的数值来自同一档案和日期范围。"""
from collections import Counter, defaultdict
from datetime import date, timedelta

from .store import day
from . import nutrition_totals
from .workout_summary import movements, performed as _performed


def _workout(workout):
    return {k: workout.get(k) for k in ("exerciseId", "name", "weight", "sets", "reps",
                                       "minutes", "volume", "e1rm", "phase", "measure", "durationSeconds",
                                       "distanceMeters", "perSide", "failed", "rest")} | {
        "actualSets": _performed(workout),
    }


def _meal(meal):
    names = [d["name"] for d in (meal.get("dishes") or []) if d.get("name")]
    names = names or meal.get("dishNames") or []
    portions = [d.get("portionGrams") for d in meal.get("dishes",[]) if d.get("name")]
    known = nutrition_totals.complete(meal, "kcal")
    value = nutrition_totals.meal_values(meal).get("kcal")
    return {"name": meal["name"], "dishes": names, "portions": portions,
            "kcal": value, "known": known}


def _daily_loads(workouts, end):
    # Compare each day's maximum actual load with the previous recorded best,
    # so two entries on the same day don't create an artificial improvement.
    daily = defaultdict(dict)
    for w in workouts:
        if (w["date"] > end or _performed(w) <= 0 or w["weight"] <= 0 or w.get("failed")
                or w.get("phase", "work") != "work" or w.get("measure", "reps") != "reps"):
            continue
        key = w["exerciseId"]
        d = w["date"]
        if d not in daily[key] or daily[key][d]["weight"] < w["weight"]:
            daily[key][d] = w
    return daily.values()


def _best_improvements(daily_loads, start):
    improvements = []
    for by_day in daily_loads:
        record = prior = before_gain = None
        for d, w in sorted(by_day.items()):
            if prior is not None and d >= start and w["weight"] > prior:
                if record is None:
                    before_gain = prior
                record = {"exerciseId": w["exerciseId"], "name": w["name"], "date": d, "previous": before_gain,
                          "weight": w["weight"], "delta": round(w["weight"]-before_gain, 2)}
            prior = max(prior or 0, w["weight"])
        if record:
            improvements.append(record)
    return sorted(improvements, key=lambda r: (r["date"], r["name"]), reverse=True)


def _load_changes(daily_loads, start):
    """Compare the first and last performances, or use the latest prior date."""
    changes = []
    for by_day in daily_loads:
        dates = sorted(by_day)
        inside = [d for d in dates if d >= start]
        if not inside:
            continue
        after = inside[-1]
        if len(inside) > 1:
            before = inside[0]
        elif dates[0] == after:
            continue
        else:
            before = dates[-2]
        a, b = by_day[before], by_day[after]
        changes.append({"exerciseId":b["exerciseId"], "name":b["name"],"firstDate":before,"lastDate":after,"first":a["weight"],
                        "last":b["weight"],"delta":round(b["weight"]-a["weight"],2)})
    return sorted(changes, key=lambda r:(r["delta"]==0,-abs(r["delta"]),r["name"]))


def build_report(state, start, end, bucket="day"):
    """Gather dated details and aggregate real observations, leaving gaps as null."""
    start, end = day(start), day(end)
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    span = (last-first).days + 1
    if not 1 <= span <= 366:
        raise ValueError("请选择有效的起止日期，单次最多导出三百六十六天。")
    confirmed = set(state.get("completedMealDays", []))
    if bucket not in ("day", "week", "year"):
        raise ValueError("请选择按日、按周或按年。")
    workouts = state["workouts"]
    meals_by_day = defaultdict(list)
    workouts_by_day = defaultdict(list)
    weights = {}
    for m in state["meals"]:
        if start <= m["date"] <= end:
            meals_by_day[m["date"]].append(_meal(m))
    for w in workouts:
        if start <= w["date"] <= end:
            workouts_by_day[w["date"]].append(_workout(w))
    for m in state["metrics"]:
        if start <= m["date"] <= end and m.get("weight") is not None:
            weights[m["date"]] = m["weight"]
    days = []
    totals = Counter()
    trend = {}
    actions = movements(w for w in workouts if start <= w["date"] <= end)
    dish_counts = Counter()
    for i in range(span):
        d = (first + timedelta(days=i)).isoformat()
        meals, workouts_today = meals_by_day[d], workouts_by_day[d]
        logged = [w for w in workouts_today if w["actualSets"] > 0]
        kcal = sum(m["kcal"] for m in meals if m["kcal"] is not None)
        has_energy = any(m["kcal"] is not None for m in meals)
        partial = any(not m["known"] for m in meals)
        valid = has_energy and d in confirmed and not partial
        load = sum(w["volume"] or 0 for w in logged)
        days.append({"date": d,"meals": meals,"workouts": workouts_today,
                     "weight": weights.get(d)})
        totals.update(validDays=int(valid), partialDays=int(bool(meals) and not valid), meals=len(meals), mealDays=int(bool(meals)), energyDays=int(has_energy),
                      incompleteMeals=sum(not m["known"] for m in meals), kcal=kcal,
                      trainingDays=int(bool(logged)),
                      volume=load, sets=sum(w["actualSets"] for w in logged))
        key = d[:7] if bucket == "year" else d
        t = trend.setdefault(key, {"date": key, "energyDays": 0, "partial": False,
                                    "kcal": 0, "trained": False, "volume": 0})
        t["validDays"] = t.get("validDays", 0) + int(valid)
        t["partial"] |= bool(meals) and not valid
        if valid or bucket != "year":
            t["energyDays"] += has_energy
            t["kcal"] += kcal
        t["trained"] |= bool(logged)
        t["volume"] += load
        dish_counts.update(name for m in meals for name in m["dishes"])

    for t in trend.values():
        t["kcal"] = round(t["kcal"]/t["energyDays"]) if t["energyDays"] else None
        t["volume"] = round(t["volume"], 1) if t["trained"] else None
    recorded_weights = sorted(weights.items())
    first_weight, last_weight = recorded_weights[0] if recorded_weights else (None, None), recorded_weights[-1] if recorded_weights else (None, None)
    totals["volume"] = round(totals["volume"], 1)
    totals["kcal"] = round(totals["kcal"])
    totals["workoutCount"] = len(actions)
    for phase in ("warmup", "work", "mobility"):
        totals[phase] = sum(m[phase] for m in actions)
    if bucket != "day":
        actions.sort(key=lambda m: (-m["count"], -m["sets"], m["name"]))
    loads = _daily_loads(workouts, end)
    return {"start": start, "end": end, "mode": state["mode"], "days": days, "summary": dict(totals),
            "trend": list(trend.values()), "weight": {"firstDate": first_weight[0], "first": first_weight[1],
            "lastDate": last_weight[0], "last": last_weight[1], "count": len(recorded_weights),
            "change": round(last_weight[1] - first_weight[1], 2) if len(recorded_weights)>1 else None},
            "movements": actions,
            "dishes": [{"name":name,"count":count} for name,count in sorted(dish_counts.items(),
                key=lambda element: (-element[1], element[0]))],
            "improvements": _best_improvements(loads, start), "loadChanges": _load_changes(loads, start)}
