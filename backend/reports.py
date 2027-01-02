"""只读报告。共享、预览和导出的数值来自同一档案和日期范围。"""
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import fsum

from .store import day, EX_MAP
from . import nutrition_totals
from .workout_summary import load_totals, movements, performed as _performed


def _workout(workout):
    unknown = bool(workout.get("weightUnknown") or workout.get("weight") is None)
    return {k: workout.get(k) for k in ("exerciseId", "name", "sets", "reps",
                                       "minutes", "phase", "measure", "durationSeconds",
                                       "distanceMeters", "perSide", "failed", "rest")} | {
        "actualSets": _performed(workout),
        "weightUnknown": unknown,
        "weight": None if unknown else workout["weight"],
        "volume": None if unknown else workout.get("volume"),
        "e1rm": None if unknown else workout.get("e1rm"),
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
        if (w["date"] > end or _performed(w) <= 0
                or w.get("phase", "work") != "work" or w.get("measure", "reps") != "reps"):
            continue
        # A single limb, both sides and an unlabelled set have distinct
        # baselines. A stronger right arm cannot set a left-arm record.
        key = (w["exerciseId"], bool(w.get("perSide")), w.get("side"))
        d = w["date"]
        # A missing load makes the day's maximum unverified. Preserve the
        # date so it cannot be silently replaced by a different endpoint.
        if w.get("weightUnknown") or w.get("weight") is None:
            daily[key].setdefault(d, {"weight": None})["incomplete"] = True
        elif w["weight"] > 0:
            best = daily[key].setdefault(d, {"weight": None})
            if best["weight"] is None or w["weight"] > best["weight"]:
                best.update(exerciseId=w["exerciseId"], name=w["name"], weight=w["weight"],
                            perSide=key[1], side=key[2])
    return daily.values()


def _lift_label(row):
    if row.get("side") in ("left", "right"):
        label = "左侧" if row["side"] == "left" else "右侧"
        return {"name": row["name"] + f"（{label}）", "side": row["side"]}
    if row.get("perSide"):
        return {"name": row["name"] + "（每侧）", "perSide": True}
    return {"name": row["name"]}


def _best_improvements(daily_loads, start):
    improvements = []
    for by_day in daily_loads:
        record = prior = before_gain = None
        for d, w in sorted(by_day.items()):
            # An unknown earlier peak rules out all later personal-record
            # claims, but does not erase a verified earlier gain. A pair
            # of fully measured endpoints is still handled by _load_changes.
            if w.get("incomplete") or w["weight"] is None:
                break
            if prior is not None and d >= start and w["weight"] > prior:
                if record is None:
                    before_gain = prior
                record = {"exerciseId": w["exerciseId"], **_lift_label(w), "date": d, "previous": before_gain,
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
        if a.get("incomplete") or b.get("incomplete"):
            continue
        changes.append({"exerciseId":b["exerciseId"], **_lift_label(b),"firstDate":before,"lastDate":after,"first":a["weight"],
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
    workouts_by_period = defaultdict(list)
    weights = {}
    for m in state["meals"]:
        if start <= m["date"] <= end:
            meals_by_day[m["date"]].append(_meal(m))
    for w in workouts:
        if start <= w["date"] <= end:
            workouts_by_day[w["date"]].append(w)
    for m in state["metrics"]:
        if start <= m["date"] <= end and m.get("weight") is not None:
            weights[m["date"]] = m["weight"]
    days = []
    totals = Counter()
    trend = {}
    in_range = [w for group in workouts_by_day.values() for w in group]
    actions = movements(in_range)
    all_intakes = []
    complete_intakes = []
    dish_counts = Counter()
    for i in range(span):
        d = (first + timedelta(days=i)).isoformat()
        meals, workouts_today = meals_by_day[d], workouts_by_day[d]
        logged = [w for w in workouts_today if _performed(w)]
        kcal = round(fsum(m["kcal"] for m in meals if m["kcal"] is not None), 2)
        has_energy = any(m["kcal"] is not None for m in meals)
        partial = any(not m["known"] for m in meals)
        valid = has_energy and d in confirmed and not partial
        if has_energy:
            all_intakes.append(kcal)
        if valid:
            complete_intakes.append(kcal)
        days.append({"date": d,"meals": meals,"workouts": [_workout(w) for w in workouts_today],
                     "weight": weights.get(d), **load_totals(logged)})
        totals.update(validDays=int(valid), partialDays=int(bool(meals) and not valid), meals=len(meals), mealDays=int(bool(meals)), energyDays=int(has_energy),
                      incompleteMeals=sum(not m["known"] for m in meals),
                      trainingDays=int(bool(logged)), sets=sum(_performed(w) for w in logged))
        key = d[:7] if bucket == "year" else d
        workouts_by_period[key].extend(logged)
        t = trend.setdefault(key, {"date": key, "energyDays": 0, "partial": False,
                                    "kcal": 0, "trained": False})
        t["validDays"] = t.get("validDays", 0) + int(valid)
        t["partial"] |= bool(meals) and not valid
        if valid or bucket != "year":
            t["energyDays"] += has_energy
            t["kcal"] += kcal
        t["trained"] |= bool(logged)
        dish_counts.update(name for m in meals for name in m["dishes"])

    for t in trend.values():
        t["kcal"] = round(round(t["kcal"], 2)/t["energyDays"]) if t["energyDays"] else None
        t.update(load_totals(workouts_by_period[t["date"]]))
    recorded_weights = sorted(weights.items())
    first_weight, last_weight = recorded_weights[0] if recorded_weights else (None, None), recorded_weights[-1] if recorded_weights else (None, None)
    totals["kcal"] = round(fsum(all_intakes)) if all_intakes else None
    totals["averageKcal"] = round(fsum(complete_intakes)/len(complete_intakes)) if complete_intakes else None
    totals["workoutCount"] = len(actions)
    for phase in ("warmup", "work", "mobility"):
        totals[phase] = sum(m[phase] for m in actions)
    if bucket != "day":
        actions.sort(key=lambda m: (-m["count"], -m["sets"], m["name"]))
    loads = _daily_loads(workouts, end)
    return {"start": start, "end": end, "mode": state["mode"], "days": days,
            "summary": {**totals, **load_totals(in_range)},
            "trend": list(trend.values()), "weight": {"firstDate": first_weight[0], "first": first_weight[1],
            "lastDate": last_weight[0], "last": last_weight[1], "count": len(recorded_weights),
            "change": round(last_weight[1] - first_weight[1], 2) if len(recorded_weights)>1 else None},
            "movements": actions,
            "dishes": [{"name":name,"count":count} for name,count in sorted(dish_counts.items(),
                key=lambda element: (-element[1], element[0]))],
            "improvements": _best_improvements(loads, start), "loadChanges": _load_changes(loads, start)}


def load_card(store, db, uid, start, end, bucket, fields):
    """Fetch only the selected sections for a local, read-only card."""
    keys = set(fields.split(",")) if fields else set()
    if not keys <= {"training", "pr", "load", "nutrition", "trend", "weight"}:
        raise ValueError("请重新选择卡片内容。")
    start, end = day(start), day(end)
    meals, weights, workouts, confirmed = [], [], [], []
    if {"nutrition", "trend"} & keys:
        meals = store.records(db, uid, "meals", start, end)
        confirmed = [r[0] for r in db.execute(
            "SELECT date FROM meal_days WHERE user_id=? AND date BETWEEN ? AND ?", (uid,start,end))]
    if "weight" in keys:
        weights = [dict(date=r[0], weight=r[1]) for r in db.execute(
            "SELECT date,json_extract(data,'$.weight') FROM body_metrics "
            "WHERE user_id=? AND date BETWEEN ? AND ? ORDER BY date", (uid,start,end))]
    if {"training", "pr", "load", "trend"} & keys:
        workouts = store.records(db, uid, "workouts", None if {"pr", "load"} & keys else start, end)
    result = card_report(dict(mode="demo" if uid==1 else "personal", meals=meals, metrics=weights,
                              completedMealDays=confirmed, workouts=workouts), start, end, bucket)
    result["cardFields"] = sorted(keys)
    if "pr" not in keys:
        result["improvements"] = []
    if "load" not in keys:
        result["loadChanges"] = []
    return result


def card_report(state, start, end, bucket="day"):
    """A share preview never needs a free-text name, a plan or a diary ID."""
    # Resolve names from the built-in catalog only. Local exercise titles
    # and ingredient/dish text can contain identifying information.
    workouts = []
    for w in state["workouts"]:
        if _performed(w) and w["date"] <= end:
            public = {k: w[k] for k in ("date", "exerciseId", "sets", "completedSets", "done", "reps",
                "phase", "measure", "perSide", "minutes", "distanceMeters", "durationSeconds",
                "setRole", "weightUnknown", "weight", "volume") if k in w}
            if w.get("side") in ("left", "right"):
                public["side"] = w["side"]
            public["name"] = EX_MAP.get(w["exerciseId"], {}).get("name", "自定义动作")
            workouts.append(public)
    report = build_report({**state, "workouts": workouts}, start, end, bucket)
    report.pop("dishes")
    for item in report["days"]:
        item["meals"] = len(item["meals"])
        item["workouts"] = [{k: w[k] for k in ("exerciseId","volume","weightUnknown","actualSets","measure","phase")}
                            for w in item["workouts"]]
    return report
