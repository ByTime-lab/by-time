"""只读、可解释的生活方式提示；不调用外部模型，不改变训练或营养目标。"""
from datetime import date, timedelta
from math import fsum

from .workout_summary import load_totals, performed


def evaluate(profile,summary,metrics,workouts,selected):
    today = next((m for m in reversed(metrics) if m["date"] == selected), {})
    pain = any(w.get("pain") and w["pain"].strip() not in ("无","没有","无不适","无疼痛") for w in workouts)
    tired = (today.get("fatigue") or 0)>=8 or (today.get("soreness") or 0)>=8
    short_sleep = today.get("sleep") is not None and today["sleep"] < 6
    empty = not summary["total"] and not summary.get("mealCount",summary["kcal"]) and not today
    if pain:
        title,body="先留意训练中的不适。","已有动作记录了不适，先暂停引发疼痛的动作。持续或明显的疼痛应向专业人员咨询。"
    elif tired or short_sleep:
        title,body="给身体多一点恢复时间。","当天记录显示疲劳较高或睡眠较短。训练前重新评估状态，优先选择轻松、可控的活动。"
    elif empty:
        title,body="从第一条记录开始。","记下今天的一餐或晨起体重。随着记录增加，这里会显示与你的训练和饮食有关的提示。"
    elif summary["total"] and summary["done"]<summary["total"]:
        title,body="保持训练节奏，关注恢复。","先核对今天的训练安排，按实际完成情况打卡。训练后记录疲劳感，方便下次回顾。"
    elif summary["total"]:
        title,body="今日训练已完成。","回顾各组实际使用的重量和次数，补记训练感受，给下一次训练留下依据。"
    else:
        title,body="让每一条记录都有用。","把今天的饮食与恢复记录补充完整，再结合一周的变化回顾训练安排。"
    if summary.get("nutritionIncomplete"):
        nutrition=("营养标签里还有缺项，已记录的热量会保留。" if summary.get("missingMacros") else
                   "有些菜品只记录了名称。补充食材分量后，可以估算全天摄入。")
    elif summary.get("mealCount", summary["kcal"]):
        nutrition=f"已记入 {summary['kcal']:,.0f} 千卡、蛋白质 {summary['protein']:.0f} 克。先确认分量及烹调油是否完整。"
    else:
        nutrition="今天还没有餐食记录。可以先记录一餐，再核对食物分量。"
    if pain or tired or short_sleep:
        training=body
    elif workouts:
        training=f"已完成 {summary['done']} 项，共 {summary['total']} 项。核对训练记录后，再决定是否调整下一次安排。"
    else:
        training="今天尚未安排训练。可在训练页添加动作、组数和次数。"
    if today.get("sleep") is not None:
        recovery=f"当天已记睡眠 {today['sleep']:g} 小时。结合疲劳和酸痛感回顾状态，单日记录不足以判断长期趋势。"
    else:
        recovery="可在身体记录中补充昨夜睡眠与主观疲劳，便于回顾恢复情况。"
    if "减脂" in profile["goals"] and "增肌" in profile["goals"]:
        recovery += " 已同时选择减脂和增肌，建议明确当前优先目标。"
    return dict(title=title,body=body,items=[nutrition,training,recovery],source="本地规则")


def reply(text,state):
    coach=state["coach"]
    if any(word in text for word in ("痛","不适","受伤")):
        return "如果动作引起疼痛，先暂停该动作。持续或明显的不适请向专业人员咨询，本工具无法进行诊断。"
    if any(word in text for word in ("视频","姿势","技术","动作分析")):
        return "可以从首页打开「深蹲分析」，估算视频里的深蹲次数和下蹲、起身时长。请结合原视频核对。"
    if any(word in text for word in ("吃","热量","能量","蛋白","饮食","营养","餐","碳水")):
        return coach["items"][0]
    if any(word in text for word in ("恢复","睡","累","疲劳","休息","酸")):
        return coach["items"][2]
    if any(word in text for word in ("训练","力量","计划","运动","重量")):
        return coach["items"][1]
    if any(word in text for word in ("体重","趋势","减脂","减重")):
        change=state["summary"]["weightChange"]
        if change is None:
            return "近三十天的体重记录不足两天。尽量在相似条件下称重，再回顾一段时间的趋势。"
        return f"近三十天内首末两次记录的体重差为 {change:+g} 千克。建议结合测量条件及连续多日记录一起回顾。"
    return coach["body"]+" 当前可根据记录回答饮食、训练、体重和恢复方面的问题。"


def weekly(state):
    last=state["selectedDate"]
    first=(date.fromisoformat(last)-timedelta(days=6)).isoformat()
    meals=[m for m in state["meals"] if first<=m["date"]<=last]
    workouts=[w for w in state["workouts"] if first<=w["date"]<=last]
    metrics=[m for m in state["metrics"] if first<=m["date"]<=last]
    all_days={m["date"] for m in meals}
    from . import nutrition_totals
    complete=all_days.intersection(state.get("completedMealDays", []))
    complete.difference_update(m["date"] for m in meals if not nutrition_totals.complete(m, "kcal"))
    kcal=fsum(nutrition_totals.meal_values(m)["kcal"] for m in meals if m["date"] in complete)
    actual=[w for w in workouts if performed(w)]
    return dict(start=first,end=last,foodDays=len(all_days),validDays=len(complete),averageKcal=round(kcal/len(complete)) if complete else None,
                planned=len(workouts),done=sum(w["done"] for w in workouts), **load_totals(workouts),
                plannedSets=sum(w["sets"] for w in workouts if not w.get("failed")),
                completedSets=sum(performed(w) for w in actual),
                formalSets=sum(performed(w) for w in actual if w.get("phase","work")=="work"),
                trainingDays=len({w["date"] for w in actual}),
                metricDays=len(metrics),message="只统计已记完且能量完整的日期。")
