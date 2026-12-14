"""Summarize completed working sets by region and by catalog muscle assignment."""

from datetime import date, timedelta
from math import ceil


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
    ((31, 47, 83, 85), ("shoulders",)),
    ((34, 42, 84), ("shoulders", "back")),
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


MUSCLES = (
    ("pectoralis-major", "胸大肌", "胸部"),
    ("anterior-deltoid", "三角肌前束", "肩部"),
    ("lateral-deltoid", "三角肌中束", "肩部"),
    ("posterior-deltoid", "三角肌后束", "肩部"),
    ("biceps-brachii", "肱二头肌", "手臂"),
    ("triceps-brachii", "肱三头肌", "手臂"),
    ("brachioradialis", "肱桡肌", "前臂"),
    ("forearm-flexors", "前臂屈肌群", "前臂"),
    ("serratus-anterior", "前锯肌", "躯干"),
    ("rectus-abdominis", "腹直肌", "核心"),
    ("obliques", "腹斜肌群", "核心"),
    ("latissimus-dorsi", "背阔肌", "背部"),
    ("trapezius", "斜方肌", "背部"),
    ("rhomboids", "菱形肌群", "背部"),
    ("erector-spinae", "竖脊肌群", "背部"),
    ("infraspinatus", "冈下肌", "肩部"),
    ("gluteus-maximus", "臀大肌", "髋部"),
    ("gluteus-medius", "臀中肌", "髋部"),
    ("quadriceps", "股四头肌", "大腿"),
    ("hamstrings", "腘绳肌群", "大腿"),
    ("gastrocnemius", "腓肠肌", "小腿"),
    ("soleus", "比目鱼肌", "小腿"),
    ("tibialis-anterior", "胫骨前肌", "小腿"),
    ("hip-flexors", "髋屈肌群", "髋部"),
    ("adductors", "内收肌群", "大腿"),
)

# Independent catalog assignments by typical movement, with primary and secondary roles.
# For example, see the AHA resistance training statement (doi:10.1161/CIR.0000000000001189).
# Unassigned aerobic, recovery and mobility exercises remain part of overall training totals.
_MUSCLE_PATTERNS = (
    ((4, 15, 16, 28, 57), ("pectoralis-major",), ("anterior-deltoid", "triceps-brachii")),
    ((40,), ("triceps-brachii",), ("pectoralis-major", "anterior-deltoid")),
    ((43,), ("triceps-brachii",), ()),
    ((60,), ("serratus-anterior",), ()),
    ((6, 9, 29, 45), ("rhomboids", "latissimus-dorsi"), ("trapezius", "posterior-deltoid", "biceps-brachii")),
    ((8, 44), ("latissimus-dorsi",), ("biceps-brachii", "brachioradialis")),
    ((41,), ("latissimus-dorsi",), ()),
    ((7, 30), ("anterior-deltoid",), ("lateral-deltoid", "triceps-brachii", "serratus-anterior")),
    ((31, 85), ("lateral-deltoid",), ()),
    ((34, 42, 84), ("posterior-deltoid",), ("rhomboids", "trapezius", "infraspinatus")),
    ((47, 83), ("infraspinatus",), ()),
    ((32, 39, 48), ("biceps-brachii",), ("brachioradialis",)),
    ((33,), ("brachioradialis",), ("biceps-brachii",)),
    ((11,), ("rectus-abdominis",), ()),
    ((18, 20), ("rectus-abdominis",), ("obliques",)),
    ((19,), ("erector-spinae",), ("gluteus-maximus", "obliques")),
    ((21,), ("obliques",), ("gluteus-medius",)),
    ((59,), ("hip-flexors",), ("rectus-abdominis",)),
    ((1, 13, 27, 37, 49), ("quadriceps",), ("gluteus-maximus", "adductors")),
    ((3, 17, 80), ("quadriceps", "gluteus-maximus"), ("gluteus-medius", "adductors")),
    ((14, 38), ("gluteus-maximus",), ("hamstrings",)),
    ((46,), ("gluteus-medius",), ()),
    ((2, 35, 56), ("hamstrings", "gluteus-maximus"), ("erector-spinae",)),
    ((5, 55), ("gluteus-maximus",), ("hamstrings", "erector-spinae", "quadriceps")),
    ((50,), ("quadriceps",), ()),
    ((51, 65), ("hamstrings",), ()),
    ((22, 24, 63), ("gastrocnemius",), ("soleus",)),
    ((64,), ("gastrocnemius", "gluteus-medius"), ("soleus", "quadriceps")),
    ((66,), ("soleus",), ("gastrocnemius",)),
    ((67,), ("tibialis-anterior",), ()),
    ((23,), ("quadriceps", "gluteus-maximus"), ("gastrocnemius", "soleus")),
    ((82,), ("gluteus-maximus", "hamstrings"), ("quadriceps", "gastrocnemius", "hip-flexors")),
    ((36, 79), ("forearm-flexors",), ("trapezius", "obliques")),
    ((76,), ("quadriceps", "gluteus-maximus"), ("gastrocnemius", "soleus")),
    ((77,), ("latissimus-dorsi", "forearm-flexors"), ("biceps-brachii", "rhomboids")),
    ((78,), ("quadriceps", "pectoralis-major"), ("gluteus-maximus", "triceps-brachii", "gastrocnemius")),
    ((81,), ("quadriceps",), ("gluteus-maximus", "anterior-deltoid")),
)

_EXERCISE_MUSCLES = {
    exercise_id: (primary, secondary)
    for exercise_ids, primary, secondary in _MUSCLE_PATTERNS
    for exercise_id in exercise_ids
}
_RECENT_WEIGHTS = (1, 1, .5, .5, .25, .25, .25)


def period_start(end, days):
    if type(days) is not int or days not in (7, 28):
        raise ValueError("训练热图支持最近七天或最近二十八天。")
    return (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()


def _effort_adjustment(effort):
    if type(effort) not in (int, float) or not 1 <= effort <= 10:
        return None
    if effort <= 4:
        return .75
    return 1 if effort < 8 else 1.25


def _equivalent_sets(stats):
    return stats["primarySets"] + stats["secondarySets"] * .5


def _level(value, peak):
    return ceil(value * 4 / peak) if value else 0


def _add_muscle_sets(area, exercise_id, name, date_key, role, sets, recent_weight, effort):
    contributor = area["exercises"].setdefault(exercise_id, {
        "id": exercise_id, "name": name, "primarySets": 0, "secondarySets": 0,
    })
    area[role] += sets
    contributor[role] += sets
    area["dates"].add(date_key)
    area["latest"] = max(area["latest"] or "", date_key)
    if recent_weight:
        area["recentSets"] += sets
        if effort is not None:
            area["recentRatedSets"] += sets
        equivalent = sets if role == "primarySets" else sets * .5
        area["loadScore"] += equivalent * recent_weight * (effort if effort is not None else 1)


def _muscle_results(muscles, recent_mapped_sets):
    volume_peak = max(map(_equivalent_sets, muscles.values()))
    load_peak = max(area["loadScore"] for area in muscles.values())
    for area in muscles.values():
        area["days"] = len(area.pop("dates"))
        area["equivalentSets"] = _equivalent_sets(area)
        area["volumeLevel"] = _level(area["equivalentSets"], volume_peak)
        area["loadLevel"] = _level(area["loadScore"], load_peak) if recent_mapped_sets else None
        area["loadScore"] = round(area["loadScore"], 1) if recent_mapped_sets else None
        if not recent_mapped_sets:
            area["loadStatus"] = "unknown"
        elif not area["recentSets"]:
            area["loadStatus"] = "none"
        elif not area["recentRatedSets"]:
            area["loadStatus"] = "volume-only"
        elif area["recentRatedSets"] < area["recentSets"]:
            area["loadStatus"] = "partial"
        else:
            area["loadStatus"] = "estimated"
        contributions = area.pop("exercises").values()
        for contributor in contributions:
            contributor["equivalentSets"] = _equivalent_sets(contributor)
        area["exercises"] = sorted(contributions, key=lambda row: (-row["equivalentSets"], row["id"]))
    return list(muscles.values())


def report(workouts, end, days):
    start = period_start(end, days)
    areas = {key: {"id": key, "label": label, "group": group, "sets": 0, "dates": set(), "latest": None}
             for key, label, group in REGIONS}
    muscles = {key: {"id": key, "label": label, "group": group, "primarySets": 0, "secondarySets": 0,
                     "dates": set(), "latest": None, "recentSets": 0, "recentRatedSets": 0,
                     "loadScore": 0, "exercises": {}}
               for key, label, group in MUSCLES}
    end_day = date.fromisoformat(end)
    recent_weights = {(end_day - timedelta(days=age)).isoformat(): weight
                      for age, weight in enumerate(_RECENT_WEIGHTS)}
    recent = {"days": len(_RECENT_WEIGHTS), "start": min(recent_weights), "end": end,
              "completedSets": 0, "mappedSets": 0, "ratedSets": 0}
    total_sets, mapped_sets, active_days = 0, 0, set()
    muscle_mapped_sets = 0
    for row in workouts:
        date_key = row["date"]
        if not start <= date_key <= end or row.get("failed") or row.get("phase", "work") != "work":
            continue
        sets = row.get("completedSets", row["sets"] if row.get("done") else 0)
        if sets <= 0:
            continue
        active_days.add(date_key)
        total_sets += sets
        recent_weight = recent_weights.get(date_key, 0)
        if recent_weight:
            recent["completedSets"] += sets
        exercise_id = row["exerciseId"]
        regions = exercise_regions(exercise_id)
        if regions:
            mapped_sets += sets
        for key in regions:
            area = areas[key]
            area["sets"] += sets
            area["dates"].add(date_key)
            area["latest"] = max(area["latest"] or "", date_key)

        primary, secondary = _EXERCISE_MUSCLES.get(exercise_id, ((), ()))
        if primary:
            muscle_mapped_sets += sets
            effort = _effort_adjustment(row.get("effort"))
            if recent_weight:
                recent["mappedSets"] += sets
                if effort is not None:
                    recent["ratedSets"] += sets
            name = row.get("name") or f"动作 {exercise_id}"
            for role, keys in (("primarySets", primary), ("secondarySets", secondary)):
                for key in keys:
                    _add_muscle_sets(muscles[key], exercise_id, name, date_key, role, sets, recent_weight, effort)

    peak = max(area["sets"] for area in areas.values())
    for area in areas.values():
        area["days"] = len(area.pop("dates"))
        # Scale only within this period. The interface uses a separate visual level for zero.
        area["level"] = (area["sets"] * 4 + peak - 1) // peak if area["sets"] else 0
    return {"start": start, "end": end, "days": days, "trainingDays": len(active_days),
            "completedSets": total_sets, "mappedSets": mapped_sets, "regions": list(areas.values()),
            "muscleMappedSets": muscle_mapped_sets, "recent": recent,
            "muscles": _muscle_results(muscles, recent["mappedSets"])}
