"""Local, read-only set evidence. Never manufacture a performance from unrelated maxima."""
from collections import defaultdict
from datetime import date, timedelta
from itertools import groupby

from .formulas import number, training_stats
from .workout_summary import load_totals, performed


def same_movement(left, right):
    """Variants have separate IDs. Left, right and a pair are distinct measurements."""
    return (type(left.get("exerciseId")) is int and type(right.get("exerciseId")) is int
            and left["exerciseId"] == right["exerciseId"]
            and left.get("measure", "reps") == right.get("measure", "reps")
            and left.get("perSide", False) == right.get("perSide", False)
            and left.get("side") == right.get("side"))


def _weight(row):
    return None if row.get("weightUnknown") else row.get("weight")


def _attempted(row):
    return bool(performed(row) or row.get("failed") or row.get("failedReps"))


def _session(row):
    if row.get("historySession"):
        return ("verified",row["historySession"])
    return ("linked",row["flowStart"]) if row.get("flowStart") else row.get("setGroup")


def _sessions(rows):
    """Order like the set editor. Legacy adjacent entries have no verified session ID."""
    # Keep movement boundaries *before* filtering. A second visit to the same
    # exercise after another movement must not complete the morning's sets.
    groups = {}
    previous = None
    # The desktop may receive both plans before either actual. Reorder only
    # the verified positions within their existing per-day slots. Keep local
    # rows in local order, and keep pending prescriptions out of history.
    ordered = sorted(enumerate(rows), key=lambda x: (x[1]["date"], x[1].get("id", x[0])))
    linked = iter(sorted((p for p in ordered if p[1].get("historyOrder")),
                         key=lambda p: (p[1]["date"],p[1]["historyOrder"])))
    for index, row in ordered:
        if row.get("historyOrder"):
            index, row = next(linked)
        if row.get("historyMissingReps") and row.get("failed"):
            # A failed rep logged without a count projects as an activity for
            # legacy consumers. Its 1 rep / 0 kg defaults are not actuals.
            row = {**row,"measure":"reps","reps":None,"weightUnknown":row.get("historyMissingWeight",True)}
        key = (row["date"], row["exerciseId"], _session(row))
        if key[-1] is None:
            if key != previous:
                start = index
            group = (*key, start)
        else:
            group = key
        groups.setdefault(group, []).append(row)
        previous = key
    for entries in reversed(groups.values()):
        yield sorted(entries, key=lambda row: (row.get("historyMovement",0),
                     row.get("historySet",row.get("setIndex", row.get("flowPosition",0))), row.get("historyOrder",0)))


def _dose(row):
    # Different unknowns and different feedback never collapse. Preserve each
    # source ID and set position even when adjacent successful sets do collapse.
    return (row.get("phase", "work"), row.get("setRole"), row.get("measure", "reps"),
            _weight(row), row.get("reps"), bool(row.get("perSide")), row.get("side"),
            row.get("durationSeconds"), row.get("distanceMeters"), row.get("minutes"),
            row.get("effort"), row.get("effortMax"), row.get("reserve"), row.get("fatigue"),
            row.get("rest"), row.get("planRestSeconds"), bool(row.get("failed")), row.get("failedReps"),
            row["sets"] != performed(row), row.get("targets"),
            row.get("id") if _session(row) is None else None)


def _block(rows):
    row = rows[0]
    measure = row.get("measure", "reps")
    completed = sum(map(performed, rows))
    weight = _weight(row)
    reps = row.get("reps") if measure == "reps" else None
    misses = sum(r.get("failedReps") or 0 for r in rows) or None
    attempts = sum(bool(r.get("failed") or r.get("failedReps")) for r in rows)
    sources = [dict(id=r.get("id"), setIndex=r.get("historySet",r.get("setIndex",r.get("flowPosition"))),
                    movementNumber=r.get("historyMovement"), plannedSets=r["sets"],
                    completedSets=performed(r), failedReps=r.get("failedReps")) for r in rows]
    return dict(exerciseId=row["exerciseId"], measure=measure, unit="kg" if measure == "reps" else None,
                phase=row.get("phase", "work"), setRole=row.get("setRole"), perSide=bool(row.get("perSide")),
                side=row.get("side"), weight=weight, weightUnknown=weight is None and measure == "reps",
                sets=completed, plannedSets=sum(r["sets"] for r in rows), reps=reps,
                successReps=completed * reps if reps is not None else None,
                failed=bool(row.get("failed")), failedAttempts=attempts, failedReps=misses,
                failureLabel=f"{misses} 次未完成" if misses else f"{attempts} 组未完成" if attempts else None,
                sources=sources, recordIds=[r["id"] for r in rows if "id" in r], **load_totals(rows),
                **{k: row.get(k) for k in ("effort", "effortMax", "reserve", "fatigue",
                                          "durationSeconds", "distanceMeters", "minutes", "rest","planRestSeconds")})


def _with_volume(row):
    """Pure planner callers may pass prepared rows without the store's derived values."""
    if "volume" in row or _weight(row) is None or row.get("measure", "reps") != "reps":
        return row
    volume, _ = training_stats(row["weight"], performed(row), row["reps"], True)
    return {**row, "volume": volume * (2 if row.get("perSide") else 1)}


def _only(values):
    values = set(values)
    return values.pop() if len(values) == 1 else None


def summarize(entries):
    """Describe one ordered session. A mixed list never has a scalar load."""
    rows = [_with_volume(r) for r in entries]
    done = [r for r in rows if performed(r)]
    first = rows[0]
    blocks = [_block(list(run)) for _, run in groupby(rows, _dose)]
    attempts = sum(b["failedAttempts"] for b in blocks)
    local = any(row.get("historyPending") for row in rows)
    return dict(date=first["date"], exerciseId=first["exerciseId"], name=first.get("name"),
                setGroup=first.get("setGroup"), verifiedSession=not local and _session(first) is not None,
                **({"pendingSync":True} if local else {}), measure=first.get("measure", "reps"),
                perSide=bool(first.get("perSide")), side=first.get("side"),
                recordIds=[r["id"] for r in rows if "id" in r], blocks=blocks,
                failedAttempts=attempts, failedReps=sum(b["failedReps"] or 0 for b in blocks) or None,
                failureLabel=f"有 {attempts} 条记录包含未完成尝试" if attempts else None,
                sets=sum(map(performed, done)), plannedSets=sum(r["sets"] for r in rows if not r.get("failed")),
                reps=_only(r["reps"] for r in done if r.get("measure", "reps") == "reps"),
                weight=_only(_weight(r) for r in done), weightUnknown=any(_weight(r) is None for r in done),
                durationSeconds=_only(r.get("durationSeconds") for r in done), **load_totals(rows))


def _loads(rows, reps):
    """One observed dose only. A longer set may bound a shorter one, not vice versa."""
    grouped = defaultdict(list)
    for index, row in enumerate(rows):
        # Successful reps still count towards history and volume. A set
        # containing a missed rep must not set the next prescription.
        if performed(row) and not row.get("failedReps") and row["reps"] >= reps:
            legacy = index if _session(row) is None else None
            grouped[(row.get("setRole"), _weight(row), row["reps"], legacy)].append(row)
    for (role, weight, completed_reps, _), entries in grouped.items():
        yield dict(weight=weight, weightUnknown=weight is None, setRole=role,
                   sets=sum(map(performed, entries)), reps=completed_reps,
                   date=entries[0]["date"], recordIds=[r["id"] for r in entries if "id" in r])


def _support(rows, reps, plan=None):
    # If two loads have equal support, start with the lighter one. One heavy
    # set never becomes proof for several working sets.
    loads = list(_loads(rows, reps))
    if plan and not plan.get("weightUnknown") and plan.get("weight") is not None:
        exact = next((r for r in loads if r["weight"] == plan["weight"]
                      and r["sets"] >= plan.get("sets", 1)), None)
        if exact:
            return exact
    return max(loads, key=lambda r: (r["weight"] is not None, r["sets"], -(r["weight"] or 0)), default=None)


def _comparable(rows, plan):
    return [r for r in rows if r.get("phase", "work") == "work" and same_movement(r, plan)
            and (not plan.get("setRole") or r.get("setRole") == plan["setRole"])]


def recent_loads(history, plan):
    """Recent independent bounds for local multi-set programming, newest first."""
    for session in _sessions(history):
        if plan.get("date") and session[0]["date"] >= plan["date"]:
            continue
        support = _support(_comparable(session, plan), plan["reps"])
        if support:
            yield support


def latest_actual(history, plan):
    if plan.get("phase", "work") != "work":
        return None
    fallback = None
    for session in _sessions(history):
        if session[0]["date"] >= plan["date"]:
            continue
        rows = _comparable(session, plan)
        if not any(map(_attempted, rows)):
            continue
        if plan.get("measure", "reps") != "reps":
            data = summarize(rows)
            return dict(data, comparable=bool(data["sets"]), reference={
                k: data[k] for k in ("sets", "durationSeconds", "weight", "weightUnknown", "recordIds")})
        reference = _support(rows, plan["reps"], plan)
        if reference:
            return dict(summarize(rows), comparable=True, reference=reference,
                        newerAttempt=summarize(fallback) if fallback else None)
        if fallback is None:
            fallback = rows
    return dict(summarize(fallback), comparable=False, reference=None) if fallback else None


def week_progress(workouts, selected, today, goal=None):
    """Calendar week of the proposed session. Never turn a plan into a completed day."""
    anchor = date.fromisoformat(selected)
    monday = anchor - timedelta(days=anchor.weekday())
    start, end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    dates, pending = set(), set()
    for row in workouts:
        key = row["date"]
        if not start <= key <= end or row.get("phase", "work") != "work" or row.get("failed"):
            continue
        count = performed(row)
        if key <= today and count:
            dates.add(key)
        if key >= today and count < row["sets"]:
            pending.add(key)
    return dict(start=start, end=end, current=start <= today <= end, goal=goal, done=len(dates),
                dates=sorted(dates), pending=sorted(pending))


def load_decision(item, recovery, fatigue=None, single=None):
    """Explain this specific local proposal. Never claim a planned increase was observed."""
    actual, proposal = item["actual"], item["proposal"]
    ref = actual and actual.get("reference")
    block_ids = ref["recordIds"] if ref else []
    blocks = actual["blocks"] if actual else []
    feedback = [b for b in blocks if not ref or any(i in block_ids for i in b["recordIds"])]
    effort = max((b["effortMax"] or b["effort"] for b in feedback if b["effort"] is not None), default=None)
    reserve = min((b["reserve"] for b in feedback if b["reserve"] is not None), default=None)
    kg = None if proposal.get("weightUnknown") else proposal.get("weight")
    base = ref and ref["weight"]
    planned = item["planned"]
    original = planned.get("weight") if planned and not planned.get("weightUnknown") else None
    single = (single if single and single["reps"] == 1 and not item["planned"] and
              proposal["reps"] <= 12 and kg else None)
    reasons = []
    if item["completedSets"]:
        action = "remaining"
        reasons.append("已开始，保留原定负重和剩余组。")
    elif kg is None:
        action = "unknown"
        reasons.append("本次负重待填，未用未知重量估算。")
    elif single and (ref is None or base is None):
        action = "trial"
        reasons.append(f"{single['date']} 实测单次 {single['weight']:g} 公斤，折减后的试用重量没有多组实绩。")
    elif planned and (base is None or kg > base):
        action = "calendar"
        reasons.append("沿用日历中的目标负重，尚无足够的同条件实绩。")
    elif base is None:
        action = "unknown"
        reasons.append("近期没有可比的正式组。")
    else:
        action = "reduce" if kg < base or original is not None and kg < original else "hold"
        if original is not None and kg < original:
            reasons.append(f"原定 {original:g} 公斤，建议改为 {kg:g} 公斤。")
        reasons.append(f"上次 {base:g} 公斤完成 {ref['sets']} 组，每组 {ref['reps']} 次。")
        heavier = [b for b in blocks if b["sets"] and b["weight"] and b["weight"] > base]
        if heavier:
            top = max(heavier, key=lambda b: b["weight"])
            reasons.append(f"另有 {top['weight']:g} 公斤 {top['sets']} 组，单独计算。")
        if not item["planned"] and not single:
            reasons.append("按近三次可比记录取中位数，且不超过最近一次。")
        elif single:
            reasons.append(f"另按 {single['date']} 实测单次 {single['weight']:g} 公斤限制试用重量。")
        elif action == "hold" and original == base:
            reasons.append("日历原定负重与可比实绩一致。")
    newer = actual and actual.get("newerAttempt")
    if newer and not newer.get("failedAttempts"):
        reasons.append(f"{newer['date']} 有尝试，未达到本次每组次数。")
    interrupted = newer if newer and newer.get("failedAttempts") else actual
    if interrupted and interrupted.get("failureLabel"):
        reasons.append(f"{interrupted['date']} {interrupted['failureLabel']}，不以这些组作为负重依据。")
    if fatigue is not None:
        reasons.append(f"本次疲劳 {fatigue:g} 级。")
    if recovery.get("reasons"):
        reasons.append("，".join(recovery["reasons"]) + "。")
    return dict(action=action, reason="".join(reasons), date=actual and actual["date"],
                recordIds=block_ids, maxEffort=effort, minReserve=reserve,
                recheck="按同一动作和侧别完成目标组次，记下主观强度或剩余次数，下次结合实际完成量与恢复记录复核。")


def _best_dose(entries, target):
    # Only a verified set group or one source with several completed sets can
    # prove a multi-set performance. Do not join separate legacy entries.
    groups = defaultdict(list)
    for row in entries:
        if not performed(row) or _weight(row) is None:
            continue
        group = (row.get("setRole"), row["weight"], row["reps"],
                 row["id"] if _session(row) is None else None)
        groups[group].append(row)
    best = None
    for (role, weight, reps, _), rows in groups.items():
        sets = sum(map(performed, rows))
        kg = round(weight - target["weight"], 2)
        ds = sets - target["sets"]
        dr = reps - target["reps"]
        # Equal weight to each relative difference. Extra successful sets
        # already meet the request. Never rank an unknown as a real zero.
        score = round(abs(kg) / max(1, target["weight"]) + abs(dr) / target["reps"]
                      + max(0, -ds) / target["sets"], 10)
        if best is None or score < best["score"]:
            best = dict(complete=kg == 0 and dr == 0 and ds >= 0, score=score,
                        sets=sets, weight=weight, reps=reps, setRole=role,
                        recordIds=[r["id"] for r in rows], weightDelta=kg, setsDelta=ds, repsDelta=dr)
    return best


def _target(data):
    from .store import TRAIN_NUMS
    if data["kind"] == "last" and not {"weight", "reps", "sets"}.intersection(data):
        return None
    target = {}
    for key in ("weight", "reps", "sets"):
        value = data.get(key)
        if type(value) not in (int, float):
            raise ValueError("请同时填写重量、组数和每组次数。")
        target[key] = number(value, *TRAIN_NUMS[key])
        if target[key] != value:
            raise ValueError("重量最多保留两位小数。")
    return target


def query(db, uid, store, data):
    """Exact, nearest or latest in the active profile. No estimates, notes or media."""
    from .store import day
    from .workout_sets import revision

    fields = {"exerciseId", "kind", "from", "to", "weight", "reps", "sets", "setRole", "side", "perSide"}
    if (not isinstance(data, dict) or data.keys() - fields or data.get("kind") not in ("last", "closest", "complete")
            or type(data.get("exerciseId")) is not int or data.get("setRole") not in (None, "top", "backoff")
            or type(data.get("perSide", False)) is not bool or data.get("side") not in (None, "left", "right")
            or data.get("side") and data.get("perSide")):
        raise ValueError("请核对动作、侧别和查询条件。")
    exercise = store.exercise_map(db, uid).get(data["exerciseId"])
    if exercise is None:
        raise ValueError("请从当前动作库选择。")
    target = _target(data)
    today = date.today().isoformat()
    last = day(data["to"]) if "to" in data else today
    first = day(data["from"]) if "from" in data else None
    if last > today or (first and first > last):
        raise ValueError("查询起止日请按先后填写，最晚查到今天。")

    workouts = store.records(db, uid, "workouts")
    if first is None:
        first = min((r["date"] for r in workouts if r["date"] <= last), default=last)
    result = {"from": first, "to": last, "kind": data["kind"], "exerciseId": data["exerciseId"],
              "name": exercise["name"], "perSide": bool(data.get("perSide")), "side": data.get("side"),
              "setRole": data.get("setRole"), "target": target, "session": None, "nearest": None,
              "workoutRevision": revision(db, uid, workouts)}
    best = None
    for entries in _sessions([r for r in workouts if first <= r["date"] <= last]):
        rows = _comparable(entries, data)
        if not any(map(_attempted, rows)):
            continue
        comparison = _best_dose(rows, target) if target else None
        if data["kind"] == "last" or comparison and comparison["complete"]:
            result["session"] = dict(summarize(rows), comparison=comparison)
            return result
        if comparison and (best is None or comparison["score"] < best[1]["score"]):
            best = (rows, comparison)
    if best:
        field = "session" if data["kind"] == "closest" else "nearest"
        result[field] = dict(summarize(best[0]), comparison=best[1])
    return result
