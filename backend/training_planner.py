"""Deterministic local training drafts. Applying a draft is a separate user action."""
from datetime import date, timedelta
from itertools import islice
from statistics import mean, median

from . import planning, strength_history, training_methods
from .body_heatmap import REGIONS, exercise_regions


BODY_PARTS = {
    **{key: label for key,label,_ in REGIONS}, "aerobic": "有氧耐力", "mobility": "活动度",
}
SPLITS = {
    "legacy": ("按每周频率自适应", ()),
    "full-body": ("全身训练", (("quadriceps","hamstrings","chest","back","core"),)),
    "upper-lower": ("二分化", (("chest","back","shoulders","biceps","triceps"),
                             ("quadriceps","glutes","hamstrings","calves","core"))),
    "push-pull-legs": ("三分化", (("chest","shoulders","triceps"),
                                ("back","biceps","forearms"),
                                ("quadriceps","hamstrings","glutes","calves","core"))),
    "four-day": ("四分化", (("chest","shoulders","triceps"),
                           ("back","biceps","forearms"),
                           ("quadriceps","glutes","hamstrings","calves"),
                           ("core","aerobic","mobility"))),
    "five-day": ("五分化", (("chest","triceps"), ("back","biceps","forearms"),
                           ("quadriceps","glutes","hamstrings","calves"),
                           ("shoulders","triceps"), ("core","aerobic","mobility"))),
    "custom": ("自定义每日部位", ()),
}
TRIPLE_TEMPLATES = (
    {"name":"推／拉／腿", "days":SPLITS["push-pull-legs"][1]},
    {"name":"胸／背／腿", "days":(("chest","triceps"), ("back","biceps"),
                                 ("quadriceps","hamstrings","glutes","calves"))},
    {"name":"胸／肩／背", "days":(("chest","triceps"), ("shoulders",), ("back","biceps","forearms"))},
)


def goal(identifier, name, category, kind, legacy=None, focus=()):
    return dict(id=identifier, name=name, category=category, kind=kind, legacy=legacy, focusExerciseIds=list(focus))


GOALS = (
    goal("fat-loss","减脂","身体组成","endurance","减脂"),
    goal("muscle-gain","增肌","身体组成","hypertrophy","增肌"),
    goal("maintenance","维持体重","身体组成","general","维持体重"),
    goal("recomposition","改善身体组成","身体组成","hypertrophy"),
    goal("max-strength","提升最大力量","力量与运动表现","strength","提升力量"),
    goal("relative-strength","提升相对力量","力量与运动表现","strength"),
    goal("power","提升爆发力","力量与运动表现","power","提升爆发力"),
    goal("strength-endurance","提升力量耐力","力量与运动表现","strength-endurance"),
    goal("aerobic","提升有氧耐力","耐力与体能","endurance","提升耐力"),
    goal("running","跑步耐力","耐力与体能","endurance",focus=(10,)),
    goal("speed","短跑加速与速度","耐力与体能","power",focus=(82,)),
    goal("agility","敏捷与变向","耐力与体能","power",focus=(64,)),
    goal("hybrid","混合体能赛","专项运动","endurance",focus=(75,76,77,78,79,80,81)),
    goal("powerlifting","力量举三项","专项运动","strength",focus=(1,4,5)),
    goal("squat","深蹲专项","专项动作","strength",focus=(1,)),
    goal("bench","卧推专项","专项动作","strength",focus=(4,)),
    goal("deadlift","硬拉专项","专项动作","strength",focus=(5,)),
    goal("pull-up","引体向上专项","专项动作","strength",focus=(8,)),
    goal("overhead-press","推举专项","专项动作","strength",focus=(7,)),
    goal("rowing","划船机专项","专项动作","endurance",focus=(54,)),
    goal("movement-specialty","指定动作专项","专项动作","specialty"),
    goal("technique","改善运动技术","技术与活动","technique","改善运动技术"),
    goal("mobility","改善活动度","技术与活动","mobility"),
    goal("consistency","建立训练习惯","技术与活动","general"),
)
GOAL_BY_ID = {item["id"]: item for item in GOALS}
GOAL_BY_LEGACY = {item["legacy"]: item for item in GOALS if item["legacy"]}
DEFAULT_SETTINGS = dict(split="legacy", customDays=[], splitDays={}, goal=None, specialtyExerciseId=None, method="auto")
CARDIO = {"有氧", "恢复"}

# Ordered variants of the principal training patterns. These are local program
# defaults; equipment and an explicitly selected specialty take precedence.
HORIZONTAL_PULL = (6, 29, 9, 45)
VERTICAL_PULL = (8, 44)
HIP_HINGE = (2, 35, 5, 55, 56)
MAIN_LIFTS = {
    "chest": (4, 28, 16, 15),
    "back": HORIZONTAL_PULL + VERTICAL_PULL,
    "shoulders": (7, 30),
    "quadriceps": (1, 37, 49, 27, 13, 3, 17),
    "hamstrings": HIP_HINGE,
    "glutes": (5, 2, 35, 55, 38, 14),
}
LIFT_ORDER = {part: {exercise: index for index, exercise in enumerate(lifts)}
              for part, lifts in MAIN_LIFTS.items()}


def settings(profile):
    saved = profile.get("trainingPlanner") or {}
    return {**DEFAULT_SETTINGS, **saved}


def _validate_day_parts(days):
    for parts in days:
        if (not isinstance(parts,list) or not 1<=len(parts)<=len(BODY_PARTS)
                or any(not isinstance(part,str) or part not in BODY_PARTS for part in parts)
                or len(set(parts))!=len(parts)):
            raise ValueError("请为每个训练日选择不重复的部位。")


def update_settings(profile, data, exercise_ids):
    fields = DEFAULT_SETTINGS.keys()
    if not isinstance(data, dict) or not data or any(key not in fields for key in data):
        raise ValueError("训练规划设置格式有误。")
    current = settings(profile)
    updated = {**current, **data}
    split = updated["split"]
    picked = updated["goal"]
    specialty = updated["specialtyExerciseId"]
    custom = updated["customDays"]
    if not isinstance(split, str) or split not in SPLITS:
        raise ValueError("请选择有效的训练分化。")
    if not isinstance(updated["method"], str) or updated["method"] not in training_methods.OPTIONS:
        raise ValueError("请选择有效的训练方法。")
    if picked is not None and (not isinstance(picked, str) or picked not in GOAL_BY_ID):
        raise ValueError("请选择有效的训练目标。")
    if specialty is not None and (type(specialty) is not int or specialty not in exercise_ids):
        raise ValueError("请从动作库选择专项动作。")
    if picked == "movement-specialty" and specialty is None:
        raise ValueError("指定动作专项需要先选择一个动作。")
    if not isinstance(custom, list) or len(custom)>7 or (split=="custom" and not custom):
        raise ValueError("自定义分化需要安排一至七个训练日。")
    _validate_day_parts(custom)
    overrides = updated["splitDays"]
    if not isinstance(overrides,dict):
        raise ValueError("分化部位设置格式有误。")
    for key, days in overrides.items():
        if key not in SPLITS or not SPLITS[key][1]:
            raise ValueError("只能调整有固定训练日数的分化。")
        if not isinstance(days,list) or len(days)!=len(SPLITS[key][1]):
            raise ValueError("分化部位日数需要与所选分化一致。")
        _validate_day_parts(days)
        # Preserve previously saved layouts until the user edits that split.
        if len({day[0] for day in days}) != len(days) and days != current["splitDays"].get(key):
            raise ValueError(f"{SPLITS[key][0]}的主要部位不能重复。")
    return updated


def preview(state, selected, data):
    profile = state["profile"]
    exercise_ids = {exercise["id"] for exercise in state["exercises"] if not exercise.get("custom")}
    config = update_settings(profile, data, exercise_ids)
    return recommend({**state, "profile": {**profile, "trainingPlanner": config}}, selected)


def catalog():
    return {
        "splits": [{"id": key, "name": label, "days": days,
                    **({"presets":TRIPLE_TEMPLATES} if key=="push-pull-legs" else {})}
                   for key,(label,days) in SPLITS.items()],
        "bodyParts": [{"id": key, "name": label} for key,label in BODY_PARTS.items()],
        "goals": list(GOALS),
        **training_methods.catalog(),
    }


def window_start(end, days=28):
    """Inclusive trailing window shared by the diary and local training drafts."""
    return (date.fromisoformat(end) - timedelta(days=days-1)).isoformat()


def working_rows(workouts, end):
    earliest = window_start(end)
    return [row for row in workouts if earliest<=row["date"]<=end
            and row.get("completedSets",0)>0 and not row.get("failed") and row.get("phase","work")=="work"]


def _average(rows, key):
    if key == "effort":
        # Unequal group sizes must not change the result when sets are logged separately.
        # Keep top singles in actual volume, separate them from the following back-off work.
        lighter = {}
        rated = []
        for row in reversed(rows):
            name = (row["date"],row.get("exerciseId",row.get("name")))
            weight = row.get("weight") or 0
            if row.get("reps")==1 and weight>lighter.get(name,float("inf")):
                continue
            if (row.get("reps") or 0)>1 and weight:
                lighter[name] = min(lighter.get(name,weight),weight)
            if row.get("effort") is not None:
                rated.extend([row.get("effortMax") or row["effort"]]*row.get("completedSets",0))
        return round(mean(rated),2) if rated else None
    values = [row[key] for row in rows if row.get(key) is not None]
    return round(mean(values),1) if values else None


def readiness(workouts, metrics, end, *, attempts=None):
    first = window_start(end,14)
    session_days = sorted({row["date"] for row in workouts if first<=row["date"]<=end},reverse=True)[:3]
    active_rows = [row for row in workouts if row["date"] in session_days]
    recovery_window = window_start(end,7)
    recovery = sorted((row for row in metrics if recovery_window<=row["date"]<=end),
                      key=lambda row:row["date"],reverse=True)
    sleep_rows = [row for row in recovery if row.get("sleep") is not None or row.get("sleepQuality") is not None][:3]
    effort = _average(active_rows,"effort")
    workout_fatigue = _average(active_rows,"fatigue")
    sleep = _average(sleep_rows,"sleep")
    sleep_quality = _average(sleep_rows,"sleepQuality")
    latest_signals = {key: next((row for row in recovery if row.get(key) is not None), None)
                      for key in ("soreness", "motivation", "fatigue")}
    soreness, motivation, body_fatigue = (latest_signals[key][key] if latest_signals[key] else None
                                         for key in ("soreness", "motivation", "fatigue"))
    reasons = []
    # Failed-only attempts do not create completed sessions. Explicit misses
    # still matter to a short-term recommendation, including in such sessions.
    missed = max((r["date"] for r in (workouts if attempts is None else attempts)
                  if recovery_window <= r["date"] <= end and r.get("failedReps")
                  and r.get("phase", "work") == "work"), default=None)
    if missed:
        reasons.append(f"{missed} 正式组有未完成次数，本次先减量")
    if sleep is not None and sleep<6:
        reasons.append("最近记录的平均睡眠少于 6 小时")
    if sleep_quality is not None and sleep_quality<=4:
        reasons.append("最近的主观睡眠质量较低")
    if effort is not None and effort>=8.5:
        reasons.append("最近完成训练的平均主观强度较高")
    if workout_fatigue is not None and workout_fatigue>=8 or body_fatigue is not None and body_fatigue>=8:
        reasons.append("近期有较高的主观疲劳记录")
    if soreness is not None and soreness>=7:
        reasons.append("最近记录的主观酸痛较高")
    if motivation is not None and motivation<=3:
        reasons.append("最近训练意愿偏低")
    known = any(value is not None for value in (effort,workout_fatigue,sleep,sleep_quality,soreness,motivation,body_fatigue))
    sessions = []
    for day in session_days:
        rows = [row for row in active_rows if row["date"] == day]
        sessions.append({"date": day, "completedSets": sum(row["completedSets"] for row in rows),
                         "effort": _average(rows, "effort"), "fatigue": _average(rows, "fatigue")})
    evidence = {"sessions": sessions,
                "sleep": [{"date": row["date"], "hours": row.get("sleep"), "quality": row.get("sleepQuality")}
                          for row in sleep_rows],
                "signals": [{"date": row["date"], "kind": key, "value": row[key]}
                            for key, row in latest_signals.items() if row]}
    return dict(status="cautious" if reasons else "baseline" if known else "unknown",
                recentSessions=len(session_days), recentWorkingSets=sum(row["completedSets"] for row in active_rows),
                avgEffort=effort, avgWorkoutFatigue=workout_fatigue, avgSleepHours=sleep,
                avgSleepQuality=sleep_quality, latestSoreness=soreness, latestMotivation=motivation,
                latestBodyFatigue=body_fatigue, reasons=reasons, evidence=evidence)


def _parts_for(exercise):
    if exercise["kind"] in CARDIO:
        return ("aerobic",)
    if exercise["kind"]=="活动度":
        return ("mobility",)
    return exercise_regions(exercise["id"])


def _cycle(config, frequency):
    split = config["split"]
    if split=="custom":
        return config["customDays"]
    if split in config["splitDays"]:
        return config["splitDays"][split]
    if split=="legacy":
        split = "full-body" if frequency<=2 else "upper-lower" if frequency<=4 else "push-pull-legs"
    return SPLITS[split][1]


def _working_reference(exercise_id, rows, reps=1):
    """The median can lower the latest supported dose, never increase it."""
    plan = {"exerciseId": exercise_id, "reps": reps}
    recent = list(islice(strength_history.recent_loads(rows, plan), 3))
    if not recent:
        return 0, None
    loads = [r["weight"] for r in recent if r["weight"] is not None]
    sets = [r["sets"] for r in recent]
    return (min(recent[0]["weight"], median(loads)) if recent[0]["weight"] else 0,
            min(sets[0], int(median(sets))))


def _resume_cycle(groups, workouts, parts, end):
    if len(groups)<2 or not workouts:
        return 0
    latest = max(row["date"] for row in workouts)
    if (date.fromisoformat(end) - date.fromisoformat(latest)).days>7:
        return 0
    focus = {parts[row["exerciseId"]][0] for row in workouts if row["date"]==latest and parts.get(row["exerciseId"])}
    scores = [len(focus.intersection(group)) for group in groups]
    high = max(scores)
    return (scores.index(high)+1)%len(groups) if high and scores.count(high)==1 else 0


def _prescription(exercise, goal_kind, seasoned, history, cautious):
    kind = exercise["kind"]
    if kind in CARDIO:
        return 1, 1, 0, 10 if cautious else 20 if seasoned else 12
    if kind=="活动度":
        return 1, 6, 0, None
    sets = 3 if seasoned else 2
    reps = {"strength":5, "power":5, "strength-endurance":12,
            "hypertrophy":10, "technique":6, "specialty":6}.get(goal_kind,8)
    weight, prior_sets = _working_reference(exercise["id"], history, reps)
    if prior_sets is not None:
        sets = min(sets,prior_sets)
    if cautious:
        sets -= 1
        weight = int(weight*9)/10
    return max(1,sets), reps, weight, None


TEST_LIFTS = {"squat-max": 1, "bench-max": 4, "deadlift-max": 5}


def lift_references(state, scope, active):
    """Same recent performance window as the diary. Never turn a test into a completed set."""
    earliest = (date.fromisoformat(scope) - timedelta(days=29)).isoformat()
    latest = {}
    for row in active:
        if (row["exerciseId"] in TEST_LIFTS.values() and row.get("weight") and not row.get("weightUnknown")
                and 1 <= row.get("reps", 0) <= 10 and not row.get("perSide") and not row.get("side")
                and row.get("measure","reps")=="reps" and row.get("phase", "work") == "work"
                and not row.get("failed") and not row.get("failedReps")
                and row.get("completedSets") and earliest <= row["date"] <= scope
                and row["date"] >= latest.get(row["exerciseId"], {}).get("date", "")):
            latest[row["exerciseId"]] = row
    for test in state.get("liftTests", []):
        eid = TEST_LIFTS.get(test["metric"])
        if eid and earliest <= test["date"] <= scope and test["date"] >= latest.get(eid, {}).get("date", ""):
            latest[eid] = dict(date=test["date"], weight=test["value"], reps=1, tested=True)
    return latest


def apply_lift_reference(row, reference, reduced):
    if not reference or reference["reps"]!=1 or not row.get("reps") or row["reps"]>12:
        return
    ratio=.7 if row["reps"]<=5 else .65 if row["reps"]<=8 else .6
    cap=int(reference["weight"]*(ratio*(.9 if reduced else 1))/2.5)*2.5
    row["weight"]=min(row.get("weight") or cap,cap)
    row["reason"]=row["reason"].replace("，待确认负重","").replace("，负重参考近三次同动作记录","")
    row["reason"]+=f'，参考 {reference["date"]} 实测单次 {reference["weight"]:g} 公斤，按目标次数下调试用重量'


def recommend(state, selected, *, manual_fatigue=False):
    profile = state["profile"]
    config = settings(profile)
    # Imported custom actions have no validated programming or muscle assignment.
    exercises = [exercise for exercise in state["exercises"] if not exercise.get("custom")]
    workouts = state["workouts"]
    declared_goals = [key for key in profile.get("goals",[]) if key in GOAL_BY_LEGACY]
    inferred_goal = GOAL_BY_LEGACY[declared_goals[0]] if declared_goals else None
    selected_goal = GOAL_BY_ID.get(config["goal"]) or inferred_goal
    custom = config["split"]=="custom"
    frequency = len(config["customDays"]) if custom else profile.get("trainingDays")
    base_goal = selected_goal and selected_goal["legacy"] or "维持体重"
    energy_profile = {**profile,"trainingDays":frequency}
    if config["goal"]:
        energy_profile["goals"] = [base_goal]
    legacy = planning.suggest(energy_profile,exercises,workouts,selected)
    scope = min(state.get("today",selected),selected)
    active = working_rows(workouts,scope)
    recovery = readiness(active,state["metrics"],scope,attempts=workouts)
    result = {"settings":config, "catalog":catalog(),
              "draft":{**legacy,"goal":selected_goal,"explicitGoals":declared_goals,
                       "workouts":[],"days":[],"readiness":recovery}}
    draft = result["draft"]
    seasoned = planning.has_experience(profile.get("experience",""))
    draft["method"] = training_methods.choose(config["method"], selected_goal, seasoned, active, recovery,
                                              manual_fatigue=manual_fatigue)
    draft["notes"] = [note for note in legacy["notes"] if not note.startswith("起步草案")]
    if not frequency:
        return result
    if not selected_goal:
        draft["notes"].append("选择一项训练目标后可生成分化草案。")
        return result
    drafts, days = draft["workouts"], draft["days"]
    groups = _cycle(config,frequency)
    count = frequency if custom else min(frequency,6)
    if frequency>count:
        draft["notes"].append("本次最多安排六个训练日，保留至少一天机动。")
    available = planning.available_equipment(profile.get("equipment",""),exercises)
    refs=lift_references(state,scope,active)
    # No equipment entry is not a ban. Infer only the exact lifts performed recently.
    inferred=set(refs) if not profile.get("equipment","").strip() else set()
    candidates = [exercise for exercise in exercises if exercise["equipment"] in available or exercise["id"] in inferred]
    parts = {exercise["id"]:_parts_for(exercise) for exercise in exercises}
    first_group = 0 if custom else _resume_cycle(groups,active,parts,scope)
    if first_group:
        draft["notes"].append("根据上次完成训练的主要部位，从分化的下一组开始。")
    preferred = [config["specialtyExerciseId"]] if config["specialtyExerciseId"] else selected_goal["focusExerciseIds"]
    familiar=[]
    if selected_goal["id"]=="fat-loss" and config["split"]=="legacy" and not preferred:
        familiar=sorted((eid for eid,r in refs.items() if eid in {x["id"] for x in candidates}
                         and r["date"] < (date.fromisoformat(scope)-timedelta(days=1)).isoformat()),
                        key=lambda eid:(refs[eid]["date"],eid))
        if familiar:
            preferred=familiar[:1]
    if not preferred and draft["method"]["active"] in ("block","interval"):
        preferred = [eid for eid in (10,52,54) if training_methods.has_endurance(active, eid, draft["method"]["active"])]
    historical = {row["exerciseId"] for row in active}
    goal_kind = selected_goal["kind"]
    priorities = ([selected_goal["legacy"]] if selected_goal["legacy"] else []) + declared_goals
    for index in range(count):
        offset = index*7//count
        day = (date.fromisoformat(selected)+timedelta(days=offset)).isoformat()
        group_index = (index+first_group) % len(groups)
        scheduled = list(groups[group_index])
        if (config["split"] == "legacy" and goal_kind in ("endurance","mobility")) or (
                not custom and goal_kind=="endurance" and selected_goal["id"] in ("running","rowing")):
            target = "aerobic" if goal_kind=="endurance" else "mobility"
            scheduled = [target] + [key for key in scheduled if key!=target]
        if familiar and index==0:
            primary=parts[familiar[0]][0]
            scheduled=[primary]+[key for key in scheduled if key!=primary]
        session, missing = [], []
        picked = set()
        cautious = recovery["status"]=="cautious" and offset<=1

        def select(part, variants=None):
            ranks = LIFT_ORDER.get(part, {})
            choices = [exercise for exercise in candidates
                       if part in parts[exercise["id"]] and exercise["id"] not in picked
                       and (variants is None or exercise["id"] in variants)]
            if part in ("glutes", "hamstrings") and picked.intersection(HIP_HINGE):
                choices = [exercise for exercise in choices
                           if exercise["id"] not in HIP_HINGE or exercise["id"] in preferred]

            def order(exercise):
                eid = exercise["id"]
                return (eid not in preferred,
                        goal_kind=="power" and (exercise["kind"]!="爆发力" or parts[eid][0]!=part),
                        ranks.get(eid, len(ranks)), parts[eid][0]!=part,
                        tuple(key not in exercise["goals"] for key in priorities), eid not in historical, eid)

            return min(choices, key=order, default=None)

        def add(part, exercise, principal):
            eid = exercise["id"]
            picked.add(eid)
            role = "专项" if eid in preferred else "主项" if principal or eid in LIFT_ORDER.get(part, {}) else "辅助"
            session.append((role, part, exercise))

        for position, part in enumerate(scheduled):
            if len(session) >= 6 or len(drafts) + len(session) >= 50:
                break
            exercise = select(part)
            if exercise is None:
                if not any(part in parts[eid] for eid in picked):
                    missing.append(BODY_PARTS[part])
                continue
            add(part, exercise, position == 0)
            if position == 0 and part == "back":
                if exercise["id"] in HORIZONTAL_PULL:
                    other = select(part, VERTICAL_PULL)
                elif exercise["id"] in VERTICAL_PULL:
                    other = select(part, HORIZONTAL_PULL)
                else:
                    other = None
                if other is not None and len(drafts) + len(session) < 50:
                    add(part, other, True)

        for role, part, exercise in sorted(session, key=lambda item: {"专项": 0, "主项": 1, "辅助": 2}[item[0]]):
            eid = exercise["id"]
            sets,reps,weight,minutes = _prescription(exercise,goal_kind,seasoned,active,cautious)
            note = f"{BODY_PARTS[part]}训练"
            if eid in preferred:
                note += "，优先照顾所选专项"
            if weight:
                note += "，负重参考近三次同动作记录"
            elif exercise["equipment"]!="徒手" and exercise["kind"] not in CARDIO:
                note += "，待确认负重"
            if cautious:
                note += "，按近期感受与睡眠采用较轻训练量"
            row = dict(date=day,exerciseId=eid,name=exercise["name"],sets=sets,reps=reps,
                       weight=weight,minutes=minutes,reason=note,role=role)
            if minutes:
                row.update(measure="seconds",durationSeconds=minutes*60)
            if exercise["kind"]=="活动度":
                row["phase"] = "mobility"
            drafts.append(row)
        days.append(dict(date=day,splitDay=group_index+1,bodyPartIds=scheduled,bodyParts=[BODY_PARTS[key] for key in scheduled],
                         missingBodyParts=missing))
    if recovery["status"]=="unknown":
        draft["notes"].append("缺少训练感受或睡眠记录，本次采用基础组数，负重仅参考有记录的同一动作。")
    if recovery["status"]=="cautious":
        draft["notes"].append("近期信号提示先减量：草案头两天的组数或训练时长按较低档安排。")
    if preferred and not any(row["exerciseId"] in preferred for row in drafts):
        draft["notes"].append("所选专项在现有器材或分化中没有适合的安排，可补充器材或调整训练部位。")
    if any(len(item["bodyPartIds"])>6 for item in days):
        draft["notes"].append("单次优先安排顺序靠前的部位，最多六个动作。")
    by_id = {exercise["id"]: exercise for exercise in exercises}
    training_methods.adapt(draft, by_id, active)
    for row in draft["workouts"]:
        # A training method can change the target repetition count. Verify the
        # final dose as well as the initial one, before the single-test cap.
        if by_id[row["exerciseId"]]["kind"] == "力量":
            weight, sets = _working_reference(row["exerciseId"], active, row["reps"])
            if sets is not None:
                row["sets"] = min(row["sets"], sets)
            if row["weight"]:
                row["weight"] = min(row["weight"], weight)
            if not row["weight"] and by_id[row["exerciseId"]]["equipment"] != "徒手":
                row["reason"] = row["reason"].replace("，负重参考近三次同动作记录", "")
                if "手选" not in row["reason"] and any(r["exerciseId"] == row["exerciseId"] for r in active):
                    row["reason"] += "，缺少可比重量，需手选"
        apply_lift_reference(row, refs.get(row["exerciseId"]), manual_fatigue or recovery["status"]=="cautious")
    return result
