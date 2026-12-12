"""Local-only client for the separately installed training recommendation service."""

from datetime import date, timedelta
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from statistics import mean, median

from . import journal


PORT_ENV = "BYTIME_TRAINING_ENGINE_PORT"
_LIMIT = 64 * 1024
_SIGNAL_LABELS = {
    "avgEffort": "近期平均主观用力程度（级）",
    "avgSleepHours": "近期平均睡眠时长（小时）",
    "avgSleepQuality": "近期平均睡眠质量（级）",
    "energyAdequacy": "已记完日期的平均能量摄入（占对应目标）",
    "restingHeartRate": "最近静息心率（次／分钟）",
    "restingHeartRateBaseline": "近期静息心率基线（次／分钟）",
    "respiratoryRate": "最近呼吸频率（次／分钟）",
    "respiratoryRateBaseline": "近期呼吸频率基线（次／分钟）",
}


def port():
    value = os.environ.get(PORT_ENV, "")
    if value.isascii() and value.isdecimal() and len(value) <= 5 and 1 <= int(value) <= 65535:
        return int(value)
    return None


def _within(value, lower, upper):
    return value if type(value) in (int, float) and math.isfinite(value) and lower <= value <= upper else None


def _vital(metrics, field, cutoff, lower, upper):
    history = sorted(
        ((row["date"], value) for row in metrics if row["date"] <= cutoff
         and (value := _within(row.get(field), lower, upper)) is not None),
        reverse=True,
    )
    if not history:
        return None, None
    end = date.fromisoformat(cutoff)
    latest_day, latest = history[0]
    if (end - date.fromisoformat(latest_day)).days > 3:
        return None, None
    baseline = [value for day, value in history[1:]
                if day < latest_day and (end - date.fromisoformat(day)).days <= 28]
    return latest, round(median(baseline), 1) if len(baseline) >= 3 else None


def _recent_sets(sessions, dates):
    """Only comparable completed, weighted work. No timestamps or free text."""
    counts = []
    for day in dates[:4]:
        rows = sessions[day]
        if any(row.get("failed") or not (row.get("weight") or 0) > 0
               or not 1 <= (row.get("reps") or 0) <= 30 for row in rows):
            break
        complete = sum(row["completedSets"] for row in rows)
        if not 1 <= complete <= 6:
            break
        counts.append(complete)
    return list(reversed(counts)) if len(counts) >= 2 else []


def _exercise_history(workouts, candidate_ids, cutoff, *, diary=False):
    first = (date.fromisoformat(cutoff) - timedelta(days=42)).isoformat()
    history = {exercise: {} for exercise in candidate_ids}
    for row in workouts:
        exercise = row["exerciseId"]
        if (exercise not in history or not first <= row["date"] <= cutoff
                or row.get("phase", "work") != "work" or row.get("measure", "reps") != "reps"
                or not (row["completedSets"] or row.get("failed"))):
            continue
        history[exercise].setdefault(row["date"], []).append(row)

    result = []
    for exercise, sessions in sorted(history.items()):
        if not sessions:
            continue
        dates = sorted(sessions, reverse=True)
        last = sessions[dates[0]]
        estimates = [max(values) for day in dates if (values := [
            row["e1rm"] for row in sessions[day] if row.get("e1rm") and not row.get("failed")
        ])]
        change = round((estimates[0] / estimates[1] - 1) * 100, 1) if len(estimates) >= 2 else None
        result.append({
            "exerciseId": exercise,
            **({"recentSets": _recent_sets(sessions, dates)} if diary else {}),
            "plannedSets": _within(sum(row["sets"] for row in last), 0, 100),
            "completedSets": _within(sum(row["completedSets"] for row in last if not row.get("failed")), 0, 100),
            "topWeight": _within(max((row["weight"] for row in last
                                      if row["completedSets"] and not row.get("failed")), default=None), 0, 1000),
            "strengthChangePct": _within(change, -100, 500),
        })
    return result


def payload(db, uid, state, cutoff, draft, candidates, *, diary=False):
    cutoff = min(cutoff, state["today"])
    scope = {row["exerciseId"] for row in candidates}
    recent_energy = journal.energy_days(db, uid, state["meals"], cutoff, 7)
    ratios = [day["kcal"] / day["target"] for day in recent_energy
              if day["completed"] and day["nutritionComplete"] and day["target"] and day["kcal"] is not None]
    heart, heart_baseline = _vital(state["metrics"], "pulse", cutoff, 25, 220)
    respiration, respiration_baseline = _vital(state["metrics"], "respiratoryRate", cutoff, 4, 80)
    recovery = draft["readiness"]
    goals = [draft["goal"]["id"]] if draft.get("goal") else []
    return {
        "schemaVersion": 2 if diary else 1, "goals": goals,
        "candidates": [{"candidate": i, "exerciseId": row["exerciseId"], "sets": row["sets"],
                        "reps": row.get("reps") or 0, "weight": row.get("weight") or 0,
                        "minutes": row.get("minutes")} for i, row in enumerate(candidates, 1)],
        "signals": {
            "avgEffort": _within(recovery.get("avgEffort"), 0, 10),
            "avgSleepHours": _within(recovery.get("avgSleepHours"), 0, 24),
            "avgSleepQuality": _within(recovery.get("avgSleepQuality"), 0, 10),
            "energyAdequacy": _within(round(mean(ratios), 3), 0, 3) if ratios else None,
            "restingHeartRate": heart, "restingHeartRateBaseline": heart_baseline,
            "respiratoryRate": respiration, "respiratoryRateBaseline": respiration_baseline,
            "exerciseHistory": _exercise_history(state["workouts"], scope, cutoff, diary=diary),
        },
    }


def describe(body, goals):
    goal_label = "、".join(goals.get(identifier, "已选专项") for identifier in body["goals"]) or "未指定"
    lines = [f"接口版本 {body['schemaVersion']}。训练目标 {goal_label}。", "近期训练和恢复数据"]
    signals = body["signals"]
    for key, label in _SIGNAL_LABELS.items():
        value = signals[key]
        shown = "暂无" if value is None else f"{value:.1%}" if key == "energyAdequacy" else f"{value:g}"
        lines.append(f"{label} {shown}。")
    history_labels = {"plannedSets": "计划组数", "completedSets": "完成组数",
                      "topWeight": "最高负重（公斤）", "strengthChangePct": "估计力量变化（百分比）"}
    lines.append("同动作记录（按动作编号）")
    for row in signals["exerciseHistory"]:
        values = "，".join(f"{label} {row[key]:g}" if row[key] is not None else f"{label} 暂无"
                         for key, label in history_labels.items())
        lines.append(f"动作 {row['exerciseId']}，{values}。")
        if "recentSets" in row:
            shown = "、".join(str(n) for n in row["recentSets"]) or "暂无可比记录"
            lines.append(f"近期实际正式组数（由早至晚） {shown}。")
    if not signals["exerciseHistory"]:
        lines.append("暂无可比记录。")
    lines.append("候选训练")
    for row in body["candidates"]:
        duration = "，时长暂未设定" if row["minutes"] is None else f"，时长 {row['minutes']:g} 分钟"
        lines.append(f"候选 {row['candidate']}，动作 {row['exerciseId']}，{row['sets']} 组，"
                     f"每组 {row['reps']:g} 次，负重 {row['weight']:g} 公斤{duration}。")
    if not body["candidates"]:
        lines.append("暂无候选动作。")
    return "\n".join(lines)


def recommendation(port_number, body):
    # A numeric port is the only configurable destination component. This path
    # cannot use a proxy, DNS, a remote hostname or a followed redirect.
    connection = HTTPConnection("127.0.0.1", port_number, timeout=4)
    failure = "本机训练推荐服务暂不可用，可继续使用本地训练草案。"
    try:
        path = "/v2/recommend" if body["schemaVersion"] == 2 else "/v1/recommend"
        connection.request("POST", path, json.dumps(body, allow_nan=False).encode("utf-8"),
                           {"Content-Type": "application/json", "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError(failure)
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError(failure)
        return raw.decode("utf-8")
    except (OSError, HTTPException, UnicodeError):
        raise ValueError(failure) from None
    finally:
        connection.close()
