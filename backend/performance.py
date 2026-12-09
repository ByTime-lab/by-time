"""Local fitness benchmarks and comparable measurements from completed training."""

from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta

from .formulas import number, training_stats
from .performance_rankings import public_boards


SCHEMA = """
CREATE TABLE IF NOT EXISTS performance_benchmarks (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL CHECK(value >= 0),
    load_kg REAL,
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_benchmarks_day ON performance_benchmarks(user_id, date);
"""

HYROX_RULES = "https://maintain.hyrox.com/rulebooks/HYROX_RulebookSingles_EN.pdf"
COMBINE_RULES = "https://combine.underarmour.co.jp/"


def metric(key, title, dimension, unit, bounds, *, exercise=None, distance=None, reps=None,
           load=None, load_options=None, guide="", smaller=False, integer=False):
    return {"key": key, "title": title, "dimension": dimension, "unit": unit, "min": bounds[0], "max": bounds[1],
            "exercise": exercise, "distance": distance, "reps": reps, "loadLabel": load,
            "loadOptions": load_options, "guide": guide, "smaller": smaller, "integer": integer}


STRENGTH = (
    metric("squat-max", "杠铃深蹲", "下肢蹲举", "公斤", (1, 600), exercise=1),
    metric("bench-max", "平板卧推", "水平推力", "公斤", (1, 600), exercise=4),
    metric("deadlift-max", "传统硬拉", "髋部拉力", "公斤", (1, 600), exercise=5),
    metric("press-max", "杠铃推举", "垂直推力", "公斤", (1, 600), exercise=7),
    metric("row-max", "俯身杠铃划船", "水平拉力", "公斤", (1, 600), exercise=6),
)

HYROX = (
    metric("hyrox-1k-run", "一千米跑", "跑步耐力", "秒", (60, 3600), exercise=10, distance=1000, smaller=True,
           guide="记录一次完整一千米的实际用时。"),
    metric("hyrox-ski", "一千米滑雪机", "器械耐力", "秒", (60, 3600), exercise=75, distance=1000, smaller=True),
    metric("hyrox-push", "五十米雪橇推", "负重力量", "秒", (1, 3600), exercise=76, distance=50, smaller=True,
           load="雪橇与配重总重（公斤）"),
    metric("hyrox-pull", "五十米雪橇拉", "负重力量", "秒", (1, 3600), exercise=77, distance=50, smaller=True,
           load="雪橇与配重总重（公斤）"),
    metric("hyrox-burpees", "八十米波比跳远", "连续爆发", "秒", (1, 3600), exercise=78, distance=80, smaller=True),
    metric("hyrox-row", "一千米划船机", "器械耐力", "秒", (60, 3600), exercise=54, distance=1000, smaller=True),
    metric("hyrox-carry", "两百米农夫行走", "负重耐力", "秒", (1, 3600), exercise=79, distance=200, smaller=True,
           load="两侧持重合计（公斤）"),
    metric("hyrox-lunges", "一百米沙袋弓步", "负重耐力", "秒", (1, 3600), exercise=80, distance=100, smaller=True,
           load="沙袋重量（公斤）"),
    metric("hyrox-wallballs", "一百次实心球投墙", "力量耐力", "秒", (1, 3600), exercise=81, reps=100, smaller=True,
           load="球重量（公斤）"),
)

COMBINE = (
    metric("combine-sprint", "二十米短跑", "速度", "秒", (1, 300), exercise=82, distance=20, smaller=True),
    metric("combine-jump", "反向跳高度", "爆发力", "厘米", (1, 180), guide="双手叉腰完成反向纵跳，填写垂直跳跃高度。"),
    metric("combine-agility", "五－十－五折返", "敏捷", "秒", (1, 300), smaller=True, guide="按五米、十米、五米的路线记录用时。"),
    metric("combine-reaction", "六十秒触灯", "反应", "次", (0, 500), integer=True, guide="填写六十秒内有效触灯次数。"),
    metric("combine-nordic", "北欧腿弯举离心力", "力量", "牛顿", (0, 3000), guide="填写测力设备记录的双腿平均值。"),
    metric("combine-grip", "双手平均握力", "力量", "牛顿", (0, 3000), guide="填写左右手同条件测量后的平均值。"),
    metric("combine-sled", "二十米雪橇推", "力量", "秒", (1, 300), exercise=76, distance=20, smaller=True,
           load="雪橇与配重总重（公斤）", load_options=(40, 60), guide="东京版按四十或六十公斤总重记录。"),
    metric("combine-beep", "提示音折返", "持久力", "轮", (0, 30), integer=True, guide="填写东京版协议中完成的轮数。"),
)

METRICS = {item["key"]: item for item in (*STRENGTH, *HYROX, *COMBINE)}
LIFTS = {item["exercise"]: item["key"] for item in STRENGTH}
PROGRAMS = {item["key"]: name for name, specs in (("strength", STRENGTH), ("hyrox", HYROX), ("combine", COMBINE))
            for item in specs}

ATHLETIC_DIMENSIONS = (
    ("strength", "最大力量", "用负重、测力与相对体重表现评估发力能力。",
     ("squat-max", "bench-max", "deadlift-max", "press-max", "row-max", "combine-nordic", "combine-grip")),
    ("power", "爆发力", "关注短时间内发力，以及快速连续发力时的表现。",
     ("combine-jump", "combine-sled", "hyrox-burpees")),
    ("speed-agility", "速度与敏捷", "观察直线加速、减速与换向。",
     ("combine-sprint", "combine-agility")),
    ("aerobic", "有氧耐力", "观察跑步、器械与往返跑中的持续运动能力。",
     ("hyrox-1k-run", "hyrox-ski", "hyrox-row", "combine-beep")),
    ("loaded-endurance", "负重耐力", "关注持续推拉、持重移动和重复负重动作。",
     ("hyrox-push", "hyrox-pull", "hyrox-carry", "hyrox-lunges", "hyrox-wallballs")),
    ("reaction-coordination", "反应与协调", "用重复触灯观察对变化信号的反应和手眼配合。",
     ("combine-reaction",)),
)
DIMENSION_IDS = {key: identifier for identifier, _, _, keys in ATHLETIC_DIMENSIONS for key in keys}


def dimension_summary(metrics):
    result = []
    for identifier, title, description, keys in ATHLETIC_DIMENSIONS:
        items = [metrics[key] for key in keys]
        dates = [item["latest"]["date"] for item in items if item["latest"] is not None]
        counts = {state: sum(item["trendState"] == state for item in items)
                  for state in ("improved", "stable", "declined")}
        comparable = sum(counts.values())
        if not dates:
            status = "empty"
        elif not comparable:
            status = "baseline"
        elif counts["improved"] and counts["declined"]:
            status = "mixed"
        elif counts["improved"]:
            status = "improving"
        elif counts["declined"]:
            status = "declining"
        else:
            status = "stable"
        result.append({"id": identifier, "title": title, "description": description,
                       "measured": len(dates), "total": len(items), "comparable": comparable,
                       **counts, "status": status, "lastMeasuredDate": max(dates, default=None),
                       "metrics": items})
    return result


def records(db, uid, selected=None):
    rows = db.execute("""SELECT id,date,metric,value,load_kg AS loadKg,note FROM performance_benchmarks
                         WHERE user_id=? AND date<=? ORDER BY date,id""", (uid, selected or "9999-12-31"))
    return [dict(row) for row in rows]


def write(db, uid, method, identifier, data):
    from .store import Missing, day, label

    if identifier is not None and not db.execute(
        "SELECT 1 FROM performance_benchmarks WHERE id=? AND user_id=?", (identifier, uid)
    ).fetchone():
        raise Missing("未找到这条体能记录。")
    if method == "DELETE":
        db.execute("DELETE FROM performance_benchmarks WHERE id=? AND user_id=?", (identifier, uid))
        return {"id": identifier}

    key = data.get("metric")
    if not isinstance(key, str) or key not in METRICS:
        raise ValueError("请选择要记录的指标。")
    spec = METRICS[key]
    selected = day(data.get("date"))
    if selected > date.today().isoformat():
        raise ValueError("测量日期不能晚于今天。")
    value = number(data.get("value"), spec["title"], spec["min"], spec["max"], spec["integer"])
    load = data.get("loadKg")
    if spec["loadOptions"]:
        load = number(load, "负重", 0.1, 1200)
        if load not in spec["loadOptions"]:
            raise ValueError("请选择该项测试规定的总重量。")
    elif spec["loadLabel"] and load not in (None, ""):
        load = number(load, "负重", 0.1, 1200)
    else:
        load = None
    note = label(data.get("note", ""), 240)
    values = (selected, key, value, load, note)
    if method == "POST":
        identifier = db.execute("""INSERT INTO performance_benchmarks(user_id,date,metric,value,load_kg,note)
                                   VALUES(?,?,?,?,?,?)""", (uid, *values)).lastrowid
    else:
        db.execute("""UPDATE performance_benchmarks SET date=?,metric=?,value=?,load_kg=?,note=?
                      WHERE id=? AND user_id=?""", (*values, identifier, uid))
    return {"id": identifier}


def workout_points(workouts):
    grouped = defaultdict(list)
    for workout in workouts:
        completed = workout.get("completedSets", 0)
        if completed < 1 or workout.get("failed") or workout.get("phase", "work") != "work":
            continue
        eid = workout["exerciseId"]
        if eid in LIFTS and workout.get("measure", "reps") == "reps":
            weight, reps = workout["weight"], workout["reps"]
            _, value = training_stats(weight, completed, reps, True)
            if value is not None:
                grouped[LIFTS[eid]].append({"date": workout["date"], "value": value, "source": "training-estimate",
                                            "loadKg": None, "weight": weight, "reps": reps})

        if completed != 1 or workout["sets"] != 1 or not workout.get("durationSeconds"):
            continue
        for spec in (*HYROX, *COMBINE):
            if eid != spec["exercise"]:
                continue
            if spec["distance"] and workout.get("distanceMeters") != spec["distance"]:
                continue
            if spec["reps"] and (workout.get("measure", "reps") != "reps" or workout["reps"] != spec["reps"]):
                continue
            load = (workout["weight"] or None) if spec["loadLabel"] else None
            if spec["loadOptions"] and load not in spec["loadOptions"]:
                continue
            value = workout["durationSeconds"]
            if spec["min"] <= value <= spec["max"]:
                grouped[spec["key"]].append({"date": workout["date"], "value": value, "source": "training-time", "loadKg": load})
    return grouped


POWERLIFTING_KEYS = ("squat-max", "bench-max", "deadlift-max")


def powerlifting_comparison(sex, body, manual, leaderboards):
    division = {"男": "men", "女": "women"}.get(sex)
    weight_date, weight = body[-1] if body else (None, None)
    recent = {point["metric"]: point for point in manual if point["metric"] in POWERLIFTING_KEYS}
    automatic = None
    lifts = {}
    for key in POWERLIFTING_KEYS:
        classes = [board for board in leaderboards.get(key, ())
                   if division and board.get("division") == division and board.get("weightClassKg") is not None]
        eligible = [board for board in classes if weight is not None and
                    (weight > board["weightClassKg"] if board["weightClassOpen"] else weight <= board["weightClassKg"])]
        board = min(eligible, key=lambda item: (item["weightClassKg"], item["weightClassOpen"]), default=None)
        if automatic is None and board:
            automatic = {field: board[field] for field in ("division", "weightClassKg", "weightClassOpen")}
        point = recent.get(key)
        if point:
            lifts[key] = {"date": point["date"], "value": point["value"], "boardId": board["id"] if board else None,
                          "gapKg": round(board["topValue"] - point["value"], 2) if board else None}
    return {"division": division, "bodyWeight": weight, "bodyWeightDate": weight_date,
            "automatic": automatic, "measured": lifts}


def report(db, uid, selected, workouts, body_metrics):
    from .store import Store

    selected = min(selected, date.today().isoformat())
    body = sorted((row["date"], row["weight"]) for row in body_metrics if row.get("weight") and row["date"] <= selected)
    body_dates = [row[0] for row in body]
    grouped = workout_points(workout for workout in workouts if workout["date"] <= selected)
    manual = records(db, uid, selected)
    for row in manual:
        grouped[row["metric"]].append({**row, "source": "manual"})

    def strength_point(point):
        body_index = bisect_right(body_dates, point["date"]) - 1
        recent = body_index >= 0 and body[body_index][0] >= (date.fromisoformat(point["date"]) - timedelta(days=30)).isoformat()
        body_weight = body[body_index][1] if recent else None
        return {**point, "bodyWeight": body_weight, "ratio": round(point["value"] / body_weight, 2) if recent else None}

    def summarize(spec, strength=False):
        points = grouped[spec["key"]]

        # A manual measurement is preferred on the same date. Calculated
        # values and measurements have separate personal comparison series.
        def order(point):
            return (point["date"], point["source"] == "manual", point.get("id", 0),
                    -point["value"] if spec["smaller"] else point["value"])

        ordered = sorted(points, key=order)
        if strength:
            ordered = [strength_point(point) for point in ordered]
        latest = ordered[-1] if ordered else None
        history, trend_history = [], []
        if latest is not None and (not spec["loadLabel"] or latest["loadKg"] is not None):
            same_load = [point for point in ordered if point["loadKg"] == latest["loadKg"]]
            history = list({point["date"]: point for point in same_load}.values())
            trend_history = list({point["date"]: point for point in same_load
                                  if point["source"] == latest["source"]}.values())
        selector = min if spec["smaller"] else max
        best = selector(history, key=lambda p: p["value"], default=None)
        trend_best = selector(trend_history, key=lambda p: p["value"], default=None)
        delta = round(latest["value"] - history[-2]["value"], 2) if len(history) > 1 else None
        previous = trend_history[-2] if len(trend_history) > 1 else None
        trend_delta = round(latest["value"] - previous["value"], 2) if previous else None
        if latest is None:
            trend = "empty"
        elif trend_delta is None:
            trend = "baseline"
        elif trend_delta == 0:
            trend = "stable"
        else:
            trend = "improved" if (trend_delta < 0) == spec["smaller"] else "declined"
        key = spec["key"]
        return {**spec, "latest": latest, "best": best, "delta": delta, "trendDelta": trend_delta,
                "trendBest": trend_best, "trendHistory": (trend_history or [latest])[-24:] if latest else [],
                "trendState": trend, "comparisonDate": previous["date"] if previous else None,
                "dimensionId": DIMENSION_IDS[key], "benchmarkProgram": PROGRAMS[key],
                "history": (history or [latest])[-24:] if latest else []}

    metrics = {key: summarize(item, PROGRAMS[key] == "strength") for key, item in METRICS.items()}
    leaderboards = public_boards(METRICS)
    return {**{program: [item for key, item in metrics.items() if PROGRAMS[key] == program]
               for program in ("strength", "hyrox", "combine")},
            "dimensions": dimension_summary(metrics), "leaderboards": leaderboards,
            "powerlifting": powerlifting_comparison(Store.read_profile(db, uid)["sex"], body, manual, leaderboards),
            "manual": manual[::-1]}
