"""只读训练摘要。动作按编号归并，计量只取已完成部分，不推断目标或强度。"""
from collections import defaultdict
from itertools import groupby
from math import fsum


def performed(row):
    if row.get("failed"):
        return 0
    return row.get("completedSets", row["sets"] if row.get("done") else 0)


def load_totals(rows):
    """A recorded zero is measurable. A missing load is neither zero nor a completed subtotal."""
    measured = []
    unknown = 0
    for row in rows:
        count = performed(row)
        if not count or row.get("phase", "work") != "work" or row.get("measure", "reps") != "reps":
            continue
        if row.get("weightUnknown") or row.get("weight") is None or row.get("volume") is None:
            unknown += count
        else:
            measured.append(row["volume"])
    known = round(fsum(measured), 2) if measured else None
    return dict(volume=None if unknown else known, knownVolume=known, unknownSets=unknown)


def _calendar_day(rows):
    # Warm-up and working rows share one exercise identity. A failed attempt
    # remains visible without making the day a completed training day.
    completed = [r for r in rows if performed(r)]
    pending = {r["exerciseId"] for r in rows if not r.get("failed") and performed(r) < r["sets"]}
    return dict(exerciseCount=len({r["exerciseId"] for r in completed}),
                completedSets=sum(map(performed, completed)), pendingExercises=len(pending),
                attempts=sum(1 for r in rows if r.get("failed")), **load_totals(completed))


def calendar_totals(state):
    """One pass over the ledger. Calendar drill-down must agree with review and exports."""
    from . import nutrition_totals
    days, months, meals = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in state["workouts"]:
        days[row["date"]].append(row)
        if performed(row):
            months[row["date"][:7]].append(row)
    for row in state["meals"]:
        meals[row["date"]].append(row)
    intake = {}
    for day, rows in meals.items():
        data = nutrition_totals.summarize(rows)
        intake[day] = dict(kcal=data["known"]["kcal"], complete=data["completeByNutrient"]["kcal"],
                           estimated=data["estimated"], count=data["mealCount"])
    return dict(days={day:_calendar_day(rows) for day, rows in days.items()},
                months={month:load_totals(rows) for month, rows in months.items()}, intake=intake)


def _phase(w):
    phase = w.get("phase", "work")
    return (w.get("setRole") or phase) if phase == "work" else phase


def _dose(w):
    weight = None if w.get("weightUnknown") else w.get("weight")
    return (_phase(w), w.get("measure", "reps"), weight, w.get("reps"),
            w.get("durationSeconds"), w.get("distanceMeters"), bool(w.get("perSide")), w.get("minutes"),
            w.get("side"), w.get("failedReps"), w.get("effort"), w.get("effortMax"), w.get("reserve"), w.get("rest"))


def _runs(rows):
    # Keep the order of ramps and drop sets. Only consecutive identical doses collapse.
    for dose, group in groupby(rows, _dose):
        phase, measure, weight, reps, seconds, meters, side, minutes, limb, misses, rpe, upper, rir, rest = dose
        blocks = list(group)
        count = sum(map(performed, blocks))
        # Legacy minutes apply to a whole entry. Seconds and distance describe one set.
        parts = []
        if measure == "reps":
            parts.append(f"{reps} 次")
        if seconds:
            parts.append(f"{seconds:g} 秒")
        if meters:
            parts.append(f"{meters:g} 米")
        if side and parts:
            parts[0] += "／侧"
        detail = f"{count} 组"
        if parts:
            detail += " × " + " · ".join(parts)
        if minutes and not seconds:
            detail += f" · {minutes * len(blocks):g} 分钟"
        if weight is None and measure == "reps":
            detail = "负重未填 · " + detail
        elif weight:
            detail = f"{weight:g} 公斤 · " + detail
        if limb:
            detail = ("左侧" if limb=="left" else "右侧") + " · " + detail
        if misses:
            detail += f" · {'每组' if count>1 else ''}未完成 {misses} 次"
        optional = {"side":limb,"failedReps":misses,"effort":rpe,"effortMax":upper,"reserve":rir,"rest":rest}
        yield dict(phase=phase, sets=count, weight=weight, weightUnknown=weight is None and measure == "reps",
                   detail=detail, reps=reps if measure == 'reps' else None,
                   seconds=seconds or (round(minutes*60, 2) if minutes and count==len(blocks) else None),
                   meters=meters, perSide=side, **{k:v for k,v in optional.items() if v is not None})


_LABELS = {"warmup": "热身", "top": "顶单", "backoff": "回退", "mobility": "活动度", "work": "正式"}


def _description(runs):
    parts = []
    for phase, group in groupby(runs, lambda r: r["phase"]):
        blocks = list(group)
        count = sum(b["sets"] for b in blocks)
        prefix = _LABELS[phase] + " " if phase != "work" or len(runs) > 1 else ""
        if len(blocks) == 1:
            value = blocks[0]["detail"]
        else:
            weights = [b["weight"] for b in blocks if b["weight"] is not None]
            missing = sum(b["sets"] for b in blocks if b["weightUnknown"])
            value = f"{count} 组"
            if weights and (max(weights) or missing):
                low, high = min(weights), max(weights)
                load = f"{low:g}–{high:g}" if low != high else f"{high:g}"
                value += f" · {load} 公斤"
            if missing:
                value += f" · {missing} 组负重未填"
        parts.append(prefix + value)
    return "　".join(parts)


def _metrics(rows):
    """Only compare like measurements from the same phase (work includes top and back-off)."""
    def sides(w):
        return 2 if w.get("perSide") else 1

    phase = next(p for p in ("work", "warmup", "mobility") if any(w.get("phase", "work") == p for w in rows))
    same = [w for w in rows if w.get("phase", "work") == phase]
    timed = sum((w.get("durationSeconds") or 0) * performed(w) * sides(w)
                if w.get("durationSeconds") else (w.get("minutes") or 0) * 60 for w in same)
    distance = sum((w.get("distanceMeters") or 0) * performed(w) * sides(w) for w in same)
    reps = sum(w["reps"] * performed(w) * sides(w) for w in same if w.get("measure", "reps") == "reps")
    efforts = [w.get("effortMax") or w["effort"] for w in same if w.get("effort") is not None]
    load = load_totals(same)
    known_peak = max((w["weight"] for w in same if not w.get("weightUnknown") and w.get("weight") is not None),
                     default=None)
    limbs = {w.get("side") for w in same}
    per_side = {bool(w.get("perSide")) for w in same}
    measures = {w.get("measure", "reps") for w in same}
    comparable = len(per_side) == len(measures) == len(limbs) == 1
    return dict(phase=phase, peak=known_peak if comparable and not load["unknownSets"] else None,
                knownPeak=known_peak if comparable else None,
                perSide=next(iter(per_side)) if len(per_side) == len(limbs) == 1 else None,
                **({"side":next(iter(limbs))} if len(limbs)==1 and None not in limbs else {}),
                measure=next(iter(measures)) if len(measures) == 1 else None,
                effort=max(efforts, default=None), seconds=round(timed, 2), meters=round(distance, 2),
                reps=reps, **load)


def movements(rows):
    exercises = defaultdict(list)
    for w in rows:
        if performed(w):
            exercises[w["exerciseId"]].append(w)
    result = []
    for eid, entries in exercises.items():
        counts = defaultdict(int)
        for w in entries:
            counts[w.get("phase", "work")] += performed(w)
        runs = list(_runs(entries))
        result.append(dict(exerciseId=eid, name=entries[0]["name"], count=len({w["date"] for w in entries}),
                           sets=sum(counts.values()), warmup=counts["warmup"], work=counts["work"],
                           mobility=counts["mobility"], detail=_description(runs), runs=runs, **_metrics(entries)))
    return result


def comparison(current, prior, prior_date):
    """Values from one comparable previous day. Missing or changed units get no delta."""
    if current.get("unknownSets") or prior.get("unknownSets") or current.get("side")!=prior.get("side"):
        return None
    if any(current.get(key) is None or current[key] != prior.get(key) for key in ("perSide", "measure")):
        return None
    for field, label, unit in (("volume", "负重训练量", "公斤"), ("meters", "距离", "米"),
                               ("seconds", "时长", "秒"), ("reps", "次数", "次"), ("sets", "组数", "组")):
        a, b = current[field], prior[field]
        if not (a or b):
            continue
        if not (a and b):
            return None
        change = round(a - b, 2)
        wording = ("增加 " if change > 0 else "减少 ") + f"{abs(change):g} {unit}" if change else "持平"
        return dict(metric=label, unit=unit, previous=b, current=a, delta=change, date=prior_date,
                    text=f"较 {prior_date}，{label}{wording}")
