"""The training companion is a local view, never another store of body data."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta


# Progress rewards participation. No weight, body fat or lifting goal unlocks a stage.
STAGES = ((0, "初遇"), (1, "起步"), (8, "同行"), (24, "默契"), (60, "星耀"))


def _clamp(value, bound):
    return round(min(bound, max(-bound, value)), 3)


def _look(level, strength, height, weight, fat, fatigue):
    # Bounded art parameters, not health cutoffs or clinical scores.
    ratio = weight / (height / 100) ** 2 if weight and height else None
    relative = strength and strength["relative"]
    return {
        "stage": level,
        "build": _clamp((ratio - 23) / 50, .23) if ratio else 0,
        "height": _clamp((height - 170) / 300, .09) if height else 0,
        "softness": _clamp((fat - 22) / 80, .22) if fat is not None else 0,
        "power": 0 if not strength else 1 + (strength["gain"] >= 5) + (strength["gain"] >= 15),
        "load": _clamp((relative - 1) / 3, .31) if relative is not None else 0,
        "mood": "idle" if fatigue is None else "rest" if fatigue >= 7 else "steady" if fatigue >= 4 else "bright",
    }


def _lift(daily, end):
    """Use the most frequently practiced recent lift. Never compare unlike lifts."""
    start = (date.fromisoformat(end) - timedelta(days=41)).isoformat()
    candidates = []
    for key, days in daily.items():
        recent = [d for d in days if start <= d <= end]
        if recent:
            candidates.append((len(recent), max(recent), -key))
    if not candidates:
        return None
    _, last, negative_key = max(candidates)
    values = daily[-negative_key]
    initial = values[min(values)]["e1rm"]
    current = values[last]
    return {"exercise": current["name"], "date": last, "estimate": current["e1rm"],
            "baseline": initial, "baselineDate": min(values),
            "gain": round(100 * (current["e1rm"] / initial - 1), 1)}


def summarize(state, *, current_only=False):
    today = state["today"]
    profile = state["profile"]
    measurements = defaultdict(list)
    dates, training_days = set(), set()
    daily = defaultdict(dict)
    for row in state["metrics"]:
        if row["date"] <= today:
            for key in ("weight", "bodyFat", "fatigue"):
                if row.get(key) is not None:
                    measurements[key].append((row["date"], row.get("id", 0), row[key]))
                    dates.add(row["date"])
    for rows in measurements.values():
        rows.sort()
    for work in state["workouts"]:
        d = work["date"]
        if (d > today or work.get("phase", "work") != "work" or work.get("failed")
                or not work.get("completedSets", 0)):
            continue
        dates.add(d)
        training_days.add(d)
        if work.get("fatigue") is not None:
            measurements["trainingFatigue"].append((d, work.get("id", 0), work["fatigue"]))
        if work.get("e1rm") and not work.get("perSide") and work.get("measure", "reps") == "reps":
            records = daily[work["exerciseId"]]
            if d not in records or work["e1rm"] > records[d]["e1rm"]:
                records[d] = work
    measurements["trainingFatigue"].sort()
    days = sorted(training_days)

    def snapshot(end):
        end_day = date.fromisoformat(end)
        def latest(key, cutoff=end):
            rows = measurements[key]
            # The record id resolves multiple updates on one day.
            index = bisect_right(rows, (cutoff, float("inf")))
            if not index:
                return None, None
            d, _, value = rows[index - 1]
            if key in ("fatigue", "trainingFatigue") and (end_day - date.fromisoformat(d)).days > 1:
                return None, None
            return value, d

        weight, weight_day = latest("weight")
        if weight is None and end == today:
            weight = profile.get("weight")
        fat, fat_day = latest("bodyFat")
        fatigue, fatigue_day = latest("fatigue")
        fatigue_source = "日常自评" if fatigue is not None else None
        training_fatigue, training_day = latest("trainingFatigue")
        if training_day and (not fatigue_day or training_day > fatigue_day):
            fatigue, fatigue_day, fatigue_source = training_fatigue, training_day, "训练自评"
        height = profile.get("height")
        strength = _lift(daily, end)
        if strength:
            # Never regrade an earlier lift using a later weigh-in.
            at_lift, weighed = latest("weight", strength["date"])
            if at_lift is None and strength["date"] == today:
                at_lift = profile.get("weight")
            strength.update(relative=round(strength["estimate"] / at_lift, 2) if at_lift else None,
                            weightDate=weighed)
        count = bisect_right(days, end)
        level = max(i for i, (threshold, _) in enumerate(STAGES) if count >= threshold)
        return {
            "date": end, "days": count, "stage": STAGES[level][1],
            "strength": strength, "weight": weight, "height": height, "weightDate": weight_day,
            "bodyFat": fat, "bodyFatDate": fat_day, "fatigue": fatigue,
            "fatigueDate": fatigue_day, "fatigueSource": fatigue_source,
            "appearance": _look(level, strength, height, weight, fat, fatigue),
        }

    if current_only:
        return {"current": snapshot(today)}

    # Keep the last recorded day of each previous week and today's snapshot.
    # If all data is in this week also provide the earliest recorded day.
    weeks = {}
    for d in sorted(dates | {today}):
        weeks[date.fromisoformat(d).isocalendar()[:2]] = d
    history = sorted(set(list(weeks.values())[-8:] + ([min(dates)] if dates and len(weeks)==1 else [])))
    snapshots = [snapshot(d) for d in history]
    return {"current": snapshots[-1], "history": snapshots,
            "stages": [{"days": threshold, "name": name} for threshold, name in STAGES]}
