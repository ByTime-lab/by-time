"""Read-only dated meal budget. A plan may reserve food, never add to intake."""
from collections import defaultdict
from datetime import date
import json
from math import fsum

from . import diary_targets, meal_plans, nutrition_totals
from .formulas import meal_totals


def _reservation(key, data):
    from .store import FOOD_MAP
    totals = meal_totals(data["items"], FOOD_MAP)
    return dict(key=key, name=meal_plans.SLOTS[key], start=data.get("start"), end=data.get("end"),
                totals={k: totals[k] for k in nutrition_totals.KEYS})


def _plans(db, uid, first, last):
    """Read once per chart window. Only explicitly accepted, unfulfilled slots reserve."""
    plans = defaultdict(list)
    rows = db.execute("""
        SELECT date,slot,data FROM planned_meals LEFT JOIN meal_plan_links USING(user_id,date,slot)
        WHERE user_id=? AND date BETWEEN ? AND ? AND meal_id IS NULL
        AND json_extract(data,'$.status')='planned' ORDER BY date,slot
    """, (uid, first, last))
    for day, key, raw in rows:
        plans[day].append(_reservation(key, json.loads(raw)))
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


def preview_revision(db, uid, selected, planning=None, *, previous=None):
    """Guard effective targets and, when moving, records on the original date."""
    from .next_meal import planning_targets
    from .diary_sync import digest
    targets, mode, _ = planning or planning_targets(db, uid, selected)
    evidence = ["meal-budget", uid, selected, targets, mode]
    if previous and previous != selected:
        from .meal_changes import day_revision
        evidence += [previous, day_revision(db, uid, previous), planning_targets(db, uid, previous)[:2]]
    return digest(evidence)


def preview(db, uid, selected, before, after, *, completing=None, reopening=None, previous=None):
    """Hypothetical write: a confirmed meal clears 'finished' and may change one plan."""
    from .next_meal import planning_targets
    planning = planning_targets(db, uid, selected)
    targets, mode, _ = planning
    plans = _plans(db, uid, selected, selected)[selected]

    def view(meals, reservations, release=None):
        values = nutrition_totals.summarize(meals)
        budget = _project(selected, values, targets, mode, False, reservations, release)
        return {**values, **{k: budget[k] for k in ("remaining", "available", "reserved")}}, budget

    initial, _ = view(before, plans)
    if reopening:
        key, data = reopening
        plans = [*plans, _reservation(key, data)]
    changed, budget = view(after, plans, completing)
    return dict(date=selected, targets=targets, targetMode=mode, before=initial, after=changed,
                budgetRevision=preview_revision(db, uid, selected, planning, previous=previous),
                planNames=[p["name"] for p in budget["plans"]], released=budget["released"],
                reopened=meal_plans.SLOTS[reopening[0]] if reopening else None)


def version(db, uid, selected, key, *, replace=False, targets=None, preferences=None):
    """Precondition for an open suggestion, never a sync credential or login token."""
    from . import diary_guard, meal_changes, next_meal
    from .diary_sync import digest
    if targets is None:
        targets, _, _ = next_meal.planning_targets(db, uid, selected)
    if preferences is None:
        preferences = next_meal.preferences(db, uid)
    return digest([uid, selected, key, replace, meal_changes.day_revision(db, uid, selected),
                   diary_guard.profile_revision(db, uid, planning=True), targets, preferences,
                   meal_plans.slot_revision(db, uid, selected, key)])
