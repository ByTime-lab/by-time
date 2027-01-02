"""A read-through projection of workout rows. No independent saved copy of a plan."""
from itertools import groupby
import re

from .formulas import number

SCHEMA = """
CREATE TABLE IF NOT EXISTS training_sheet_titles (
    workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    title TEXT NOT NULL, session TEXT NOT NULL
);
"""

VARIANTS = {
    (4, "pause"): "停顿卧推", (1, "pause"): "停顿深蹲", (44, "hammer"): "悍马机大剪刀下拉",
}
VARIANT_NAMES = {v: k for k, v in VARIANTS.items()}
VARIANT_NAMES.update({"暂停卧推": (4, "pause"), "暂停深蹲": (1, "pause"), "大剪刀下拉": (44, "hammer")})
BRACE = "每次落地后重新建立腹压"
PHASES = {"top": "顶单", "backoff": "回退", "warmup": "热身", "work": "正式", "mobility": "活动度"}
FIELDS = ("exerciseId", "phase", "setRole", "measure", "weight", "weightUnknown", "reps",
          "durationSeconds", "distanceMeters", "rest", "targets", "perSide", "side", "technique")


def validate_technique(value, exercise):
    if not isinstance(value, dict) or value.keys() - {"variant", "pause", "brace", "ceiling"}:
        raise ValueError("请核对动作变式和执行要求。")
    detail = {}
    if "variant" in value:
        variant = value["variant"]
        if not isinstance(variant, str) or (exercise, variant) not in VARIANTS:
            raise ValueError("动作与变式不匹配。")
        detail["variant"] = variant
    if "pause" in value:
        span = value["pause"]
        if (detail.get("variant") != "pause" or not isinstance(span, list) or len(span) not in (1, 2)
                or any(type(s) not in (int, float) for s in span) or span[-1] < span[0]):
            raise ValueError("请核对停顿时间。")
        detail["pause"] = [number(s, "停顿秒数", .1, 60) for s in span]
    for flag in ("brace", "ceiling"):
        if flag in value:
            if type(value[flag]) is not bool or flag == "brace" and exercise not in (2, 5, 35, 55):
                raise ValueError("请核对动作要求。")
            if value[flag]:
                detail[flag] = True
    return detail


def title_for(db, records):
    if not records:
        return ""
    titles = dict(db.execute("""SELECT t.workout_id,t.title FROM training_sheet_titles t
                              JOIN workouts w ON w.id=t.workout_id WHERE w.date=?""", (records[0]["date"],)))
    return next((titles[w["id"]] for w in records if w["id"] in titles), "")


def label(db, ids, title, session="day"):
    if not title:
        return
    if not isinstance(title, str) or len(title) > 80 or re.search(r"[\x00-\x1f<>]", title):
        raise ValueError("训练主题请填写八十字以内的单行文字。")
    db.executemany("INSERT OR REPLACE INTO training_sheet_titles VALUES(?,?,?)",
                   [(i, title.strip(), session) for i in ids])


def inherit(db, old, new):
    """Keep the same local session when native execution expands a row."""
    db.execute("""INSERT OR IGNORE INTO training_sheet_titles
                  SELECT ?,title,session FROM training_sheet_titles WHERE workout_id=?""", (new,old))


def fields(row):
    out = {k: row[k] for k in FIELDS if row.get(k) is not None and row[k] is not False}
    out.setdefault("phase", "work")
    out.setdefault("measure", "reps")
    out.setdefault("weight", 0)
    out.setdefault("reps", 1)
    if not row.get("completedSets") and row.get("effort") is not None:
        effort = [row["effort"]] + ([row["effortMax"]] if row.get("effortMax") is not None else [])
        out["targets"] = {"effort": effort, **out.get("targets", {})}
    return out


def order(workouts):
    anchors = {}
    for w in workouts:
        if w.get("setGroup"):
            anchors.setdefault(w["setGroup"], w["id"])
    return sorted(workouts, key=lambda w: (
        w.get("flowAnchor", w.get("flowStart", anchors.get(w.get("setGroup"), w["id"]))),
        w.get("flowMove", 0), w.get("flowPosition", w.get("setIndex", 0)), w["id"]))


def atoms(db, uid, records):
    """A stable address per set, including legacy records with a completed prefix."""
    from .workout_sets import _prescription
    rows = []
    occupied = {}
    for w in records:
        if w.get("flowStart") and w.get("flowPosition") and w["completedSets"] and not w.get("failed"):
            occupied.setdefault(w["flowStart"],set()).add(w["flowPosition"])
    for w in order(records):
        if w.get("failed"):
            continue
        saved = _prescription(db, uid, w) if w["completedSets"] and w["sets"] == 1 else None
        base = fields({**w, **saved, "completedSets": 0} if saved else w)
        position = w.get("flowPosition")
        for index in range(1, w["sets"] + 1):
            item = dict(base, key=f'w{w["id"]}.{index}', id=w["id"], slot=index,
                        done=index <= w["completedSets"])
            if item["done"]:
                item["actual"] = {k: w[k] for k in ("weight", "weightUnknown", "reps", "effort",
                                  "failedReps", "durationSeconds") if w.get(k) is not None}
            if w.get("setGroup"):
                item["block"] = f'g{w["setGroup"]}'
            elif w.get("flowStart"):
                item["block"] = f'f{w["flowStart"]}'
                if position:
                    used = occupied.setdefault(w["flowStart"],set())
                    if not item["done"]:
                        while position in used:
                            position += 1
                        used.add(position)
                    item["position"] = position
                    position += 1
            else:
                item["block"] = f'w{w["id"]}'
            rows.append(item)
    return [r for _, group in groupby(rows,key=lambda r:r["block"])
            for r in sorted(group,key=lambda r:r.get("position",0))]


def display(row, catalog):
    eid = row["exerciseId"]
    return VARIANTS.get((eid, row.get("technique", {}).get("variant")), catalog[eid]["name"])


def span(values):
    return "–".join(f"{v:g}" for v in values)


def cue(row):
    details = row.get("technique", {})
    if details.get("pause"):
        return ("胸口" if row["exerciseId"] == 4 else "底部") + "停" + span(details["pause"]) + "秒"
    return BRACE if details.get("brace") else ""


def describe(row):
    limits = row.get("targets", {})
    effort = limits.get("effort", [])
    rest = limits.get("rest", [row["rest"]] if row.get("rest") is not None else [])
    load = "负重待填" if row.get("weightUnknown") else span(limits.get("weight", [row["weight"]])) + "kg"
    if row["measure"] == "seconds":
        qty = span(limits.get("durationSeconds", [row["durationSeconds"]])) + "秒"
    elif row.get("distanceMeters"):
        qty = f'{row["distanceMeters"]:g}米'
    else:
        qty = span(limits.get("reps", [row["reps"]]))
    qty += "/侧" if row.get("perSide") else ""
    effort_text = ("RPE≤" if row.get("technique", {}).get("ceiling") else "RPE ") + span(effort) if effort else ""
    rest_text = "休息" + span(rest) + "秒" if rest else ""
    return dict(load=load, dose=f'{row["sets"]}×{qty}', intensity=effort_text, breakText=rest_text,
                cue=cue(row), stage=PHASES[row.get("setRole", row["phase"])])


def fold(items, catalog):
    rows = []
    def signature(r):
        return (fields(r), r.get("block"), r.get("done"), r.get("actual"), r.get("source"))
    for _, group in groupby(items, signature):
        members = list(group)
        item = members[0]
        row = dict(item, name=display(item, catalog), sets=len(members), keys=[w["key"] for w in members])
        row.update(describe(row))
        rows.append(row)
    return rows


def plain(title, rows, *, bt=False, day=None):
    if not rows:
        return ""
    lines = [f"{day} {title}", "训练计划"] if bt else [title + "（组×次）"]
    for row in rows:
        name = "Pallof Press" if row["exerciseId"] == 86 else row["name"]
        stage = row["stage"] if bt or row["stage"] != "正式" else ""
        side = {"left": "左侧", "right": "右侧"}.get(row.get("side"), "")
        parts = [name, stage, row["load"], row["dose"]]
        info = "，".join(x for x in (row["intensity"], row["breakText"], row["cue"], side) if x)
        lines.append(" ".join(x for x in parts if x) + (f"（{info}）" if info else ""))
    return "\n".join(lines)


def duplicate(db, uid, records, proposed):
    """Compare ordered prescribed sets, irrespective of native compact/per-set storage."""
    if not records:
        return []
    expected = [fields(w) for w in proposed for _ in range(w["sets"])]
    from .training_chat_store import sessions
    groups = sessions(db,uid,records[0]["date"],records)
    for rows in ([records, *groups.values()] if len(groups)>1 else [records]):
        current = atoms(db, uid, rows)
        for pool in (current, [w for w in current if not w["done"]]):
            if expected and [fields(w) for w in pool] == expected:
                return list(dict.fromkeys(w["id"] for w in pool))
    return []
