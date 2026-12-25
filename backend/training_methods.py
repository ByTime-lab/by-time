"""Public research summaries and conservative, editable local training templates.

Ratings describe the cited outcome, never a user's predicted response. No learned
weights or private recommender code are present here.
"""


def entry(key, name, grade, outcome, trial, finding, caveat, primary, review):
    return dict(id=key, name=name, grade=grade, outcome=outcome, trial=trial, finding=finding,
                caveat=caveat, primary=primary, review=review)


SPLIT_EVIDENCE = entry(
    "split", "全身或分化", "中等", "周训练量相近时的力量和肌肉增长",
    "五十名未做过抗阻训练的女性参加十二周对照试验，比较每周两次全身和四次上下肢分化。",
    "十四项研究合并后，周训练量相近时，两种安排的力量和肌肉增长未见明确差异。",
    "先看每周能练几天、器械和个人偏好。结论不能推出任意分化等效。", 35568897, 38595233)

METHODS = (
    entry("strength", "多组力量", "较强", "较高负荷与最大力量",
          "十八名有经验男性在八周内比较较高与较低负荷，较高负荷组的深蹲最大力量增长更多。",
          "网络荟萃分析纳入一百七十八项力量研究，较高负荷的方案整体排名较前。",
          "不根据排名自动加重。初学者先掌握动作，缺少对应次数的历史负重时需手选。", 25853914, 37414459),
    entry("volume", "多组增肌", "较强", "多组抗阻与肌肉增长",
          "三十四名有训练经验的男性比较每个动作一、三和五组。部分部位在训练量较高时肌肉增长更多。",
          "网络荟萃分析纳入一百一十九项肌肉增长研究，排名靠前的方案多采用多组。",
          "不同部位的反应并不相同。无法由此认定组数越多越好，也没有唯一最佳次数。", 30153194, 37414459),
    entry("wave", "波动周期", "中等", "有经验者的最大力量",
          "二十名男性做十二周卧推和腿举。等量条件下，逐日变换负荷的组比每四周调整的组进步更多。",
          "等量研究汇总显示，有经验人群可能更受益，增肌方面未见稳定优势。",
          "只在同一主项重复出现时交替次数。有训练经验及同动作实绩才启用。", 11991778, 35044672),
    entry("effort", "主观强度调节", "有限", "相对固定百分比排课的额外力量收益",
          "二十一名有经验男性参加深蹲和卧推研究，按主观强度与按最大力量百分比排课的两组均有改善。",
          "综合研究提示自我调节有潜力，但不同调节方式与动作的结果不能直接互换。",
          "主观强度依赖记录质量。仅用于保守调整，缺少感受记录时不猜测。", 29628895, 40791980),
    entry("circuit", "循环抗阻", "中等", "一般体能与力量",
          "三十三名健康男性参加八周研究。高阻循环组和传统组的部分力量指标改善相近，循环组每课用时更短。",
          "四十五项研究的汇总支持改善力量和心肺适能，具体节时效果取决于方案。",
          "只轮换熟悉的动作，按需休息。不把论文的高阻、短休息原样套入新手课表。", 21659889, 33924785),
    entry("interval", "有氧间歇", "中等", "最大摄氧量",
          "四十名有一定训练基础的男性参加等量跑步试验。两种间歇组在最大摄氧量上改善更多。",
          "随机试验的汇总支持多种间歇方式改善心肺适能，结果随人群和方案变化。",
          "仅在有同项有氧基础时提供节奏变化，不照搬比赛强度，也不预设心率区间。", 17414804, 30733142),
    entry("block", "区块周期", "有限", "训练有素骑行者的耐力表现",
          "十五名训练有素的骑行者参加十二周试验，比较集中安排与分散安排高强度课。",
          "汇总显示部分有氧指标可能受益，但研究小、方法学质量偏低，不能直接外推到力量训练。",
          "只展示骑行专项的保守准备周。不会自动排连续高强度课或承诺完整周期效果。", 23134196, 31802956),
)
BY_ID = {row["id"]: row for row in METHODS}
OPTIONS = {"auto", *BY_ID}
AEROBIC = {"aerobic", "running", "rowing"}
STRENGTH = {"strength","hypertrophy","strength-endurance","general","specialty"}


def catalog():
    return {"methods": list(METHODS), "splitEvidence": SPLIT_EVIDENCE}


def choose(requested, goal, seasoned, history, readiness, *, manual_fatigue=False):
    """Resolve the method separately from exercise selection and body-part rotation."""
    kind, identifier = (goal["kind"], goal["id"]) if goal else (None, None)
    fatigued = manual_fatigue or readiness["status"] == "cautious"
    automatic = requested == "auto"
    key = requested
    if automatic:
        key = {"strength":"strength", "hypertrophy":"volume", "strength-endurance":"circuit"}.get(kind)
        if fatigued and kind in STRENGTH and readiness.get("avgEffort") is not None:
            key = "effort"
    guide = BY_ID.get(key)
    if guide is None:
        return {"requested":requested, "active":"base", "name":"基础安排", "guide":None,
                "reason":"沿用目标与分化，暂不叠加专项负荷。" if goal else "选择目标后再匹配训练方法。"}
    message = {
        "strength":"主要力量动作优先较少次数，保留充分组间休息。",
        "volume":"力量动作以多组中等次数为起点，按近期完成量封顶。",
        "wave":"同一主项按出现顺序交替安排，次数较多时主动降重。",
        "effort":"按最近的同动作主观强度调整训练量，不自动加重。",
        "circuit":"每个动作先做一组，再轮换下一项。按自身情况休息。",
        "interval":"只在一次有基础的有氧课中交替节奏，其他课保持平稳。",
        "block":"骑行准备周只突出第一节骑行课，后续骑行降低时长。"
    }[key]
    fallback = None
    if goal is None:
        fallback = "请先选择训练目标。"
    elif key in ("interval","block") and identifier not in AEROBIC:
        fallback = "当前目标不是有氧专项。"
    elif key in ("interval","wave","block") and (fatigued or not seasoned):
        fallback = "恢复信号偏低，暂缓周期变化。" if fatigued else "先积累训练经验。"
    elif key in ("interval","block") and readiness["status"] == "unknown":
        fallback = "缺少近期感受和恢复记录。"
    elif key in ("interval","block") and not any(has_endurance(history, i, key) for i in (10,52,54)):
        fallback = "需有多次同项计时记录，区块周期仅限骑行。"
    elif key == "block" and identifier != "aerobic":
        fallback = "当前专项与骑行研究人群不同。"
    elif key in ("strength","volume","wave","circuit","effort") and kind not in STRENGTH:
        fallback = "当前目标不适用这项抗阻模板。"
    elif key == "wave" and kind != "strength":
        fallback = "波动模板仅用于最大力量类目标。"
    elif key == "effort" and not any(row.get("effort") is not None for row in history):
        fallback = "还没有正式组主观强度。"
    elif key == "circuit" and fatigued:
        fallback = "近期恢复不足，暂停循环安排。"
    if fallback:
        message = fallback + " 本次沿用基础安排。"
    elif automatic:
        message = "按目标与恢复匹配。" + message
    if fatigued and not fallback:
        message += " 恢复调整优先。"
    return {"requested":requested, "active":"base" if fallback else key,
            "name":"基础安排" if fallback else guide["name"], "guide":guide, "reason":message}


def has_endurance(history, exercise, key):
    if exercise not in ((52,) if key=="block" else (10,52,54)):
        return False
    sessions = {row["date"] for row in history if row["exerciseId"]==exercise and
                (row.get("durationSeconds") or (row.get("minutes") or 0)*60)>=1200}
    return len(sessions) >= (4 if key=="block" else 2)


def adapt(draft, exercises, active):
    """Apply editable display templates only to new workouts, never calendar entries."""
    method = draft["method"]
    key = method["active"]
    rows = draft["workouts"]
    if key == "base" or not rows:
        return
    seen, applied = {}, False
    for row in rows:
        eid = row["exerciseId"]
        movement = exercises[eid]
        same = [r for r in active if r["exerciseId"]==eid and r.get("measure","reps")=="reps"]
        is_main = row["role"] in ("主项","专项")
        reason = ""
        if key in ("interval","block"):
            if (movement["kind"]!="有氧" or not has_endurance(active, eid, key)
                    or row.get("durationSeconds", 0)<1200):
                continue
            if not applied:
                reason = ("有氧间歇" if key=="interval" else "区块准备周主课") + "，先轻松运动四分钟，三轮两分钟稍快、两分钟放松，最后四分钟放松"
                row.update(minutes=20, durationSeconds=1200, notes=reason)
            elif key=="block":
                reason = "区块准备周维护课，轻松骑行，时长下调"
                row.update(minutes=12, durationSeconds=720, notes=reason)
            else:
                continue
        elif movement["kind"]=="力量":
            if key=="strength":
                row.update(reps=5 if is_main else 8, rest=180 if is_main else 90)
                reason = "主项保留较长休息" if is_main else "辅助动作侧重控制"
            elif key=="volume":
                row.update(reps=10, rest=90)
                reason = "组数不超过近期完成量" if same else "先从中等次数开始"
            elif key=="effort":
                rated = [r for r in same if r.get("effort") is not None]
                if not rated:
                    continue
                last = max(r["date"] for r in rated)
                effort = max(r.get("effortMax") or r["effort"] for r in rated if r["date"]==last)
                row["rest"] = 150 if effort>=8 else 120
                reason = f"上次主观强度 {effort:g} 级"
                if effort>=8:
                    # Do not double-reduce a first session already adjusted for fatigue.
                    row["sets"] = min(2, row["sets"])
                    reason += "，最多两组并延长休息"
                else:
                    reason += "，维持当前训练量"
            elif key=="wave":
                if not is_main or len({r["date"] for r in same}) < 2:
                    continue
                if sum(r["exerciseId"]==eid for r in rows) < 2:
                    continue
                # Reopening “next workout” should continue a completed strength day
                # rather than always resetting to the first day of the preview.
                last = max(r["date"] for r in same)
                prior = {r.get("reps") for r in same if r["date"]==last}
                slot = seen.get(eid, 1 if prior=={4} else 0)
                if slot%2:
                    row.update(reps=6, rest=120, weight=int(row["weight"]*9)/10)
                    reason = "波动周期的轻量日，不按低次数的重量硬做"
                else:
                    row.update(reps=4, rest=180)
                    reason = "波动周期的力量日，保留原负重上限"
                seen[eid] = slot+1
            elif key=="circuit":
                if sum(r["date"]==row["date"] and exercises[r["exerciseId"]]["kind"]=="力量" for r in rows)<2:
                    continue
                row.update(sets=min(row["sets"],2), rest=90, reps=8)
                reason = "依次完成各动作一组，再按剩余组数轮换"
                row["notes"] = reason
            if reason and row["weight"]:
                safe = [r["weight"] for r in same if r.get("reps",0)>=row["reps"] and r.get("weight",0)>0]
                if not safe:
                    row["weight"] = 0
                    row["reason"] = row["reason"].replace("，负重参考近三次同动作记录","")
                    reason += "，没有对应次数的负重记录，需手选"
                else:
                    row["weight"] = min(row["weight"],max(safe))
        if reason:
            row["reason"] += " · " + reason
            applied = True
    if not applied:
        method.update(active="base",name="基础安排",
                      reason={"wave":"需要同一主项在近期完成过两天，且本周重复安排。",
                              "effort":"本次动作没有对应的主观强度记录。",
                              "circuit":"没有可轮换的多项力量动作。",
                              "interval":"本次没有符合条件的有氧项目。",
                              "block":"当前器械、分化或历史记录不支持骑行准备周。"
                             }.get(key,"当前分化没有匹配动作。")+" 本次沿用基础安排。")
