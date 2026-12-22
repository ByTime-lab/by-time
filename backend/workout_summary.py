"""只读训练摘要。动作按编号归并，计量只取已完成部分，不推断目标或强度。"""
from collections import defaultdict
from itertools import groupby


def performed(row):
    if row.get("failed"):
        return 0
    return row.get("completedSets", row["sets"] if row.get("done") else 0)


def _phase(w):
    phase = w.get("phase", "work")
    return (w.get("setRole") or phase) if phase == "work" else phase


def _dose(w):
    return (_phase(w), w.get("measure", "reps"), w.get("weight") or 0, w.get("reps"),
            w.get("durationSeconds"), w.get("distanceMeters"), bool(w.get("perSide")), w.get("minutes"))


def _runs(rows):
    # Keep the order of ramps and drop sets. Only consecutive identical doses collapse.
    for dose, group in groupby(rows, _dose):
        phase, measure, weight, reps, seconds, meters, side, minutes = dose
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
        if weight:
            detail = f"{weight:g} 公斤 · " + detail
        yield dict(phase=phase, sets=count, weight=weight, detail=detail, reps=reps if measure == 'reps' else None,
                   seconds=seconds or (round(minutes*60, 2) if minutes and count==len(blocks) else None),
                   meters=meters, perSide=side)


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
            low, high = min(b["weight"] for b in blocks), max(b["weight"] for b in blocks)
            load = f"{low:g}–{high:g}" if low != high else f"{high:g}"
            value = f"{count} 组" + (f" · {load} 公斤" if high else "")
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
    return dict(phase=phase, peak=max(w.get("weight") or 0 for w in same),
                effort=max(efforts, default=None), seconds=round(timed, 2), meters=round(distance, 2),
                reps=reps, volume=round(sum(w.get("volume") or 0 for w in same) if phase == "work" else 0, 2))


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
