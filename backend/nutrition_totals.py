"""One definition of known subtotals and dated balances for meals, charts and reports."""
from math import fsum


KEYS = ("kcal", "protein", "carbs", "fat")


def meal_values(meal):
    # The older totals projection fills absent label values with zeros.
    # A partial dish may still contribute a measured portion.
    if "labelValues" in meal:
        return meal["labelValues"] or {}
    totals = meal.get("totals") or {}
    if meal.get("totalsKnown", True) or meal.get("items") or any(totals.values()):
        return totals
    return {}


def complete(meal, key):
    if "labelValues" in meal:
        return meal_values(meal).get(key) is not None
    return bool(meal.get("totalsKnown", True) and meal_values(meal).get(key) is not None)


def summarize(meals):
    rows = list(meals)
    known, full = {}, {}
    for key in KEYS:
        values = [meal_values(m).get(key) for m in rows]
        numbers = [v for v in values if v is not None]
        known[key] = round(fsum(numbers), 2) if numbers else None
        full[key] = bool(rows) and all(complete(m, key) for m in rows)
    estimated = any(
        m.get("labelSource") in ("photo", "estimate", "照片估算", "估算", "口述估算")
        or any(d.get("amountSource") in ("recipe", "photo", "estimate", "reference")
               or d.get("referenceDishId") for d in (m.get("dishes") or []))
        for m in rows
    )
    return dict(known=known, completeByNutrient=full, estimated=estimated, mealCount=len(rows),
                unknownMeals=sum(not all(complete(m, k) for k in KEYS) for m in rows))


def balance(targets, known):
    """Signed difference. A negative amount is useful to display even if it cannot be allocated."""
    return {k: None if targets.get(k) is None or known.get(k) is None
            else round(targets[k] - known[k], 2) for k in KEYS}
