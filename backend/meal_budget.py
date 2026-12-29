"""Read-only dated meal budget. A plan may reserve food, never add to intake."""
from collections import defaultdict
from datetime import date
import json
from math import fsum

from . import diary_targets, meal_plans, nutrition_totals
from .formulas import meal_totals


def _plans(db, uid, first, last):
    """Read once per chart window. Only explicitly accepted, unfulfilled slots reserve."""
    from .store import FOOD_MAP
    plans = defaultdict(list)
    rows = db.execute("""
        SELECT date,slot,data FROM planned_meals LEFT JOIN meal_plan_links USING(user_id,date,slot)
        WHERE user_id=? AND date BETWEEN ? AND ? AND meal_id IS NULL
        AND json_extract(data,'$.status')='planned' ORDER BY date,slot
    """, (uid, first, last))
    for day, key, raw in rows:
        entry = json.loads(raw)
        totals = meal_totals(entry["items"], FOOD_MAP)
        plans[day].append(dict(key=key, name=meal_plans.SLOTS[key],
                               start=entry.get("start"), end=entry.get("end"),
                               totals={k: totals[k] for k in nutrition_totals.KEYS}))
    rank = {k: i for i, k in enumerate(meal_plans.SLOTS)}
    for rows in plans.values():
        rows.sort(key=lambda p: rank[p["key"]])
    return plans


def _project(day, intake, targets, mode, completed, plans, replace=None):
    released = None
    if replace is not None:
        released = next((p for p in plans if p["key"] == replace), None)
        if not released or completed:
            raise ValueError("这餐计划已变化，请刷新后再选择。")
        plans = [p for p in plans if p is not released]
    keys = nutrition_totals.KEYS
    actual = intake["known"].copy()
    full = intake["completeByNutrient"].copy()
    if not intake["mealCount"]:
        status = "empty"
    elif all(v is None for v in actual.values()):
        status = "unknown"
    elif not all(full.values()):
        status = "partial"
    else:
        status = "estimated" if intake["estimated"] else "complete"
    reserved = {k: round(fsum(p["totals"][k] for p in plans), 2) for k in keys}
    known_gap = nutrition_totals.balance(targets, actual)
    gap = {k: v if full[k] else None for k, v in known_gap.items()}
    # Before the first meal a user may plan the whole day. No empty day becomes a zero.
    available = nutrition_totals.balance(targets if status == "empty" else gap, reserved)
    return dict(date=day, targets=targets.copy(), targetMode=mode, actual=actual,
                remaining=gap, reserved=reserved, available=available,
                knownRemaining=known_gap, knownAvailable=nutrition_totals.balance(known_gap, reserved),
                plans=plans, released=released, mealCount=intake["mealCount"],
                completeByNutrient=full, completed=completed, estimated=intake["estimated"], status=status)


def attach(db, uid, days):
    """Enrich a pre-grouped window without reloading meals or dating today's targets backwards."""
    if not days:
        return
    plans = _plans(db, uid, days[0]["date"], days[-1]["date"])
    today = date.today().isoformat()
    automatic = None
    for item in days:
        day, mode, targets = item["date"], item["targetMode"], item["targets"]
        if mode == "自动" and day >= today:
            # Planning uses the latest observations. Chart grading still requires saved targets.
            if automatic is None:
                automatic, _ = diary_targets.automatic(db, uid, today)
            targets = automatic
        item["budget"] = _project(day, item, targets, mode, item["completed"], plans[day])


def for_day(db, uid, selected, meals, *, replace=None, intake=None, planning=None):
    """Return a projection for one day. A replacement is a preview only."""
    from .next_meal import planning_targets
    if intake is None:
        intake = nutrition_totals.summarize(m for m in meals if m["date"] == selected)
    targets, mode, _ = planning or planning_targets(db, uid, selected)
    completed = db.execute("SELECT 1 FROM meal_days WHERE user_id=? AND date=?", (uid, selected)).fetchone()
    plans = _plans(db, uid, selected, selected)
    return _project(selected, intake, targets, mode, bool(completed), plans[selected], replace)


def version(db, uid, selected, key, *, replace=False, targets=None, preferences=None):
    """Precondition for an open suggestion, never a sync credential or login token."""
    from . import diary_guard, meal_changes, next_meal
    from .diary_sync import digest
    if targets is None:
        targets, _, _ = next_meal.planning_targets(db, uid, selected)
    if preferences is None:
        preferences = next_meal.preferences(db, uid)
    return digest([uid, selected, key, replace, meal_changes.day_revision(db, uid, selected),
                   diary_guard.profile_revision(db, uid, planning=True), targets, preferences])
