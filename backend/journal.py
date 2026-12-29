"""有生效日期的能量目标、完成确认与按实际训练量生成的练后复盘。"""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256

from .workout_summary import comparison, load_totals, movements, performed
from . import diary_targets

TABLES = """
CREATE TABLE IF NOT EXISTS energy_targets(user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,kcal INTEGER NOT NULL,source TEXT NOT NULL,PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS meal_days(user_id INTEGER NOT NULL REFERENCES users(id),date TEXT NOT NULL,PRIMARY KEY(user_id,date));
"""


def write_target(db,uid,d,kcal,source):
    db.execute("INSERT INTO energy_targets VALUES(?,?,?,?) ON CONFLICT(user_id,date) DO UPDATE SET kcal=excluded.kcal,source=excluded.source",(uid,d,kcal,source))


def history(db,uid):
    return [dict(date=d,energyTarget=k,source=s) for d,k,s in db.execute("SELECT date,kcal,source FROM energy_targets WHERE user_id=? ORDER BY date",(uid,))]


def target_changes(db, uid, start, end):
    """Re-evaluate the canonical day rules only at effective-date boundaries.

    A coverage row for each sync day does not imply a new target each day.
    A legacy confirmation or edit affects only its matching full macro row.
    """
    if start == end:
        return {start}
    dates = db.execute("""
        SELECT date FROM energy_targets WHERE user_id=:uid AND date>:start AND date<=:end
        UNION SELECT date FROM meal_macro_targets WHERE user_id=:uid AND date>:start AND date<=:end
        UNION SELECT date FROM diary_target_modes WHERE user_id=:uid AND date>:start AND date<=:end
        UNION SELECT date FROM diary_macro_changes WHERE user_id=:uid AND date>:start AND date<=:end
        UNION SELECT min(date) FROM diary_target_coverage WHERE user_id=:uid
    """, dict(uid=uid, start=start, end=end))
    return {start, *(day for day, in dates if day)}


def energy_days(db,uid,meals,end,days):
    from . import next_meal, nutrition_totals, meal_changes
    last = date.fromisoformat(end)
    dates = [(last - timedelta(days=i)).isoformat() for i in reversed(range(days))]
    if not dates:
        return []
    grouped = defaultdict(list)
    for meal in meals:
        if dates[0] <= meal["date"] <= dates[-1]:
            grouped[meal["date"]].append(meal)
    complete = {r[0] for r in db.execute("SELECT date FROM meal_days WHERE user_id=? AND date BETWEEN ? AND ?",
                                         (uid, dates[0], dates[-1]))}
    changes = target_changes(db, uid, dates[0], dates[-1])
    revisions = (meal_changes.day_revisions(db, uid, dates) if len(dates) > 1 else
                 {dates[0]: meal_changes.day_revision(db, uid, dates[0])})
    result = []
    for d in dates:
        data = nutrition_totals.summarize(grouped[d])
        if d in changes:
            # An automatic recommendation is not a saved historical target.
            mode = diary_targets.mode_on(db, uid, d)
            if mode == "自动":
                current = evidence = dict.fromkeys(nutrition_totals.KEYS)
            else:
                current, evidence = next_meal.dated_targets(db, uid, d, with_evidence=True)
        targets = current.copy()
        t = targets["kcal"]
        low, high = (round(t*.9), round(t*1.1)) if t is not None else (None, None)
        value = data["known"]["kcal"]
        if not grouped[d]:
            status = "empty"
        elif d not in complete:
            status = "partial"
        elif t is None or not data["completeByNutrient"]["kcal"]:
            status = "unknown"
        else:
            status = "below" if value < low else "above" if value > high else "within"
        # A partial subtotal is useful but is not an exact allowance.
        known_gap = nutrition_totals.balance(targets, data["known"])
        remaining = {key: gap if data["completeByNutrient"][key] else None for key, gap in known_gap.items()}
        above = (max(0, round(value - high, 2))
                 if high is not None and data["completeByNutrient"]["kcal"] else None)
        grades = {"kcal": status}
        for nutrient in next_meal.MACROS:
            target = targets.get(nutrient)
            actual = data["known"][nutrient]
            if status in ("empty", "partial"):
                grades[nutrient] = status
            elif not target or not data["completeByNutrient"][nutrient]:
                grades[nutrient] = "unknown"
            else:
                grades[nutrient] = ("below" if actual < round(target*.9, 2)
                                    else "above" if actual > round(target*1.1, 2) else "within")
        result.append(dict(date=d, kcal=round(value) if value is not None else None,
                           target=t, targets=targets, targetMode=mode, low=low, high=high,
                           targetEvidence={k: v.copy() if v else None for k, v in evidence.items()},
                           aboveKcal=above, nutrientStatus=grades,
                           remaining=remaining, knownRemaining=known_gap,
                           status=status, completed=d in complete, revision=revisions[d],
                           nutritionComplete=all(data["completeByNutrient"].values()), **data))
    from . import meal_budget
    meal_budget.attach(db, uid, result)
    return result


def nutrition_trends(days):
    from . import nutrition_totals
    return nutrition_totals.periods(days, (1, 7, 14, 28))


def nutrition_chart(days, meals):
    """Local drill-down via the same known nutrients as the daily ledger."""
    from . import nutrition_totals
    dates = {day["date"] for day in days}
    keys = nutrition_totals.KEYS
    sources = {}
    for meal in meals:
        if meal["date"] in dates:
            values = nutrition_totals.meal_values(meal)
            sources[str(meal["id"])] = {
                "actual": {key: values.get(key) for key in keys},
                "complete": {key: nutrition_totals.complete(meal, key) for key in keys},
            }
    return dict(trends=nutrition_trends(days), sources=sources)


def review(state):
    from .store import EX_MAP

    day = state["selectedDate"]
    today = defaultdict(list)
    previous = defaultdict(list)
    for w in state["workouts"]:
        if w["date"] == day:
            today[w["exerciseId"]].append(w)
        elif w["date"] < day and performed(w):
            previous[w["exerciseId"], w.get("phase", "work")].append(w)
    recorded = [w for group in today.values() for w in group if performed(w)]
    actions = movements(recorded)
    sets = sum(m["sets"] for m in actions)
    load = load_totals(recorded)
    done = sum(all(performed(w) == w["sets"] for w in group) for group in today.values())
    title = f"{len(actions)} 个动作 · {sets} 组" if actions else "当天还没有完成的训练"
    items = []
    discomfort = any(w.get("pain") and w["pain"].strip() not in ("无", "无不适", "没有", "无疼痛") for w in recorded)
    tired = any((w.get("fatigue") or 0) >= 8 for w in recorded)
    if discomfort:
        items.append("已记录不适。请暂停引起不适的动作，持续或明显的疼痛应咨询专业人员。")
    elif tired:
        items.append("本次疲劳较高，下次训练前留意恢复情况。")
    headline = [day, title]
    if load["knownVolume"] is not None:
        label = "已知负重训练量" if load["unknownSets"] else "负重训练量"
        headline.append(f"{label} {load['knownVolume']:g} 公斤")
    if load["unknownSets"]:
        headline.append(f"{load['unknownSets']} 组负重未填")
    lines = [" · ".join(headline)]
    custom_count = 0
    for m in actions:
        eid = m["exerciseId"]
        m["planned"] = sum(w["sets"] for w in today[eid])
        prior = previous[eid, m["phase"]]
        m["change"] = None
        if prior:
            d = max(w["date"] for w in prior)
            before = movements(w for w in prior if w["date"] == d)[0]
            m["change"] = comparison(m, before, d)
        m["text"] = m["detail"]
        if m["change"]:
            m["text"] += "　" + m["change"]["text"]
        # Never forward a stored label, custom name, notes or discomfort details.
        # Each preview uses its own anonymous order, independent of database IDs.
        if eid in EX_MAP:
            label = EX_MAP[eid]["name"]
        else:
            custom_count += 1
            label = f"自定义动作 {custom_count}"
        lines.append(label + "　" + m["text"])
    out = "\n".join(lines)
    return dict(date=day, total=len(today), done=done, logged=len(actions), sets=sets,
                **load, title=title, items=items, comparisons=actions,
                warmup=sum(m["warmup"] for m in actions), work=sum(m["work"] for m in actions),
                mobility=sum(m["mobility"] for m in actions), outboundSummary=out,
                previewToken=sha256(out.encode()).hexdigest())
