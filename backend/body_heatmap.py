"""Count completed working sets by the exercise library's assigned focus areas."""

from datetime import date, timedelta


# These are reporting regions, not an estimate of the tissues loaded in an individual set.
# Movement names and gym variations share the stable exercise identifiers in the local library.
REGIONS = (
    ("chest", "胸部", "推"),
    ("back", "背部", "拉"),
    ("shoulders", "肩部", "上肢"),
    ("biceps", "肱二头肌", "拉"),
    ("triceps", "肱三头肌", "推"),
    ("forearms", "前臂", "握持"),
    ("core", "核心", "躯干"),
    ("glutes", "臀部", "下肢"),
    ("quadriceps", "大腿前侧", "下肢"),
    ("hamstrings", "大腿后侧", "下肢"),
    ("calves", "小腿", "下肢"),
)

# Within each pattern the first region is the movement's library focus. Other regions
# are marked only for principal work, not every muscle involved in stabilization.
_PATTERNS = (
    ((4, 15, 16, 28), ("chest", "triceps", "shoulders")),
    ((40,), ("triceps", "chest", "shoulders")),
    ((57,), ("chest", "triceps")),
    ((60,), ("chest", "shoulders")),
    ((6, 8, 9, 29, 44, 45), ("back", "biceps")),
    ((41,), ("back",)),
    ((7, 30), ("shoulders", "triceps")),
    ((31, 47), ("shoulders",)),
    ((34, 42), ("shoulders", "back")),
    ((32, 39, 48), ("biceps",)),
    ((33,), ("biceps", "forearms")),
    ((43,), ("triceps",)),
    ((11, 18, 20, 21, 59), ("core",)),
    ((19,), ("core", "glutes")),
    ((1, 3, 13, 17, 27, 37, 49, 76, 80), ("quadriceps", "glutes")),
    ((14, 38, 46), ("glutes",)),
    ((2, 35, 56), ("hamstrings", "glutes")),
    ((5, 55), ("glutes", "hamstrings", "back")),
    ((50,), ("quadriceps",)),
    ((51, 65), ("hamstrings",)),
    ((22, 24, 63, 64, 66, 67), ("calves",)),
    ((23, 82), ("quadriceps", "glutes", "calves")),
    ((36, 79), ("forearms", "core")),
    ((77,), ("back", "biceps", "forearms")),
    ((78,), ("quadriceps", "glutes", "chest", "triceps", "calves")),
    ((81,), ("quadriceps", "glutes", "shoulders")),
)

_EXERCISE_REGIONS = {
    exercise_id: regions
    for exercise_ids, regions in _PATTERNS
    for exercise_id in exercise_ids
}


def exercise_regions(exercise_id):
    return _EXERCISE_REGIONS.get(exercise_id, ())


def period_start(end, days):
    if type(days) is not int or days not in (7, 28):
        raise ValueError("训练热图支持最近七天或最近二十八天。")
    return (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()


def report(workouts, end, days):
    start = period_start(end, days)
    areas = {key: {"id": key, "label": label, "group": group, "sets": 0, "dates": set(), "latest": None}
             for key, label, group in REGIONS}
    total_sets, mapped_sets, active_days = 0, 0, set()
    for row in workouts:
        if not start <= row["date"] <= end or row.get("failed") or row.get("phase", "work") != "work":
            continue
        sets = row.get("completedSets", row["sets"] if row.get("done") else 0)
        if sets <= 0:
            continue
        active_days.add(row["date"])
        total_sets += sets
        regions = exercise_regions(row["exerciseId"])
        if regions:
            mapped_sets += sets
        for key in regions:
            area = areas[key]
            area["sets"] += sets
            area["dates"].add(row["date"])
            area["latest"] = max(area["latest"] or "", row["date"])

    peak = max(area["sets"] for area in areas.values())
    for area in areas.values():
        area["days"] = len(area.pop("dates"))
        # Scale only within this period. The interface uses a separate visual level for zero.
        area["level"] = (area["sets"] * 4 + peak - 1) // peak if area["sets"] else 0
    return {"start": start, "end": end, "days": days, "trainingDays": len(active_days),
            "completedSets": total_sets, "mappedSets": mapped_sets, "regions": list(areas.values())}
