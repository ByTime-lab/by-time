"""Local bench cues, independent of the workout ledger and diary exports."""
import re
from datetime import date
from math import isfinite
from uuid import uuid4

from . import diary_guard, workout_sets

SCHEMA = """
CREATE TABLE IF NOT EXISTS bench_feedback(
    user_id INTEGER NOT NULL REFERENCES users(id), workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    source_day TEXT NOT NULL, source_stamp TEXT NOT NULL, goal REAL,
    outcome TEXT NOT NULL CHECK(outcome IN ('met','missed','unclear')),
    remind INTEGER NOT NULL CHECK(remind IN (0,1)), version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bench_feedback_day ON bench_feedback(user_id, source_day);
CREATE TRIGGER IF NOT EXISTS drop_displaced_bench_feedback AFTER UPDATE ON workouts
WHEN OLD.user_id IS NOT NEW.user_id OR OLD.date IS NOT NEW.date
 OR json_extract(NEW.data,'$.exerciseId') IS NOT json_extract(OLD.data,'$.exerciseId')
 OR coalesce(json_extract(NEW.data,'$.completedSets'),0) <= 0
 OR coalesce(json_extract(NEW.data,'$.phase'),'work') != 'work'
 OR coalesce(json_extract(NEW.data,'$.failed'),0) != 0
 OR coalesce(json_extract(NEW.data,'$.perSide'),0) != 0
 OR coalesce(json_extract(NEW.data,'$.measure'),'reps') != 'reps'
BEGIN
    DELETE FROM bench_feedback WHERE user_id=OLD.user_id AND workout_id=OLD.id;
END;
"""

# Only this controlled phrasing is eligible for prefill. No free text or
# assistant output can activate, change or complete a reminder on its own.
TIP = re.compile(r"下次平板卧推前提醒我，最低点停顿([0-9]{1,2}(?:\.[0-9]{1,2})?)秒。")


def suggested_seconds(review):
    if review.get("kind") != "动作视频" or review.get("name") != "平板卧推":
        return None
    match = TIP.fullmatch(review.get("tip", ""))
    return float(match[1]) if match and .1 <= float(match[1]) <= 30 else None


def attempt(row):
    return (row.get("exerciseId") == 4 and row.get("phase", "work") == "work"
            and not row.get("perSide") and row.get("measure", "reps") == "reps")


def eligible(row):
    return attempt(row) and not row.get("failed")


def _feedback(row, grant):
    stamp = workout_sets._digest([row["stamp"], grant]) if row["remote"] else row["stamp"]
    stale = row["source_stamp"] != stamp
    return {"id": row["workout_id"], "date": row["source_day"], "goal": row["goal"],
            "outcome": row["outcome"], "remind": bool(row["remind"]) and not stale, "stale": stale}


def state(db, uid, workouts, today):
    """Present feedback only for a live matching source. Never infer the set shown on a clip."""
    rows = [w for w in workouts if attempt(w)]
    done = {w["id"]: w for w in rows if not w.get("failed") and w.get("completedSets", 0) and w["date"] <= today}
    notes = db.execute("""SELECT b.*, s.version AS stamp, ref.source='diary' AS remote FROM bench_feedback b
                           JOIN workouts w ON w.id=b.workout_id AND w.user_id=b.user_id AND w.date=b.source_day
                           JOIN workout_stamps s ON s.workout_id=w.id
                           LEFT JOIN bench_video_sources ref ON ref.workout_id=b.workout_id AND ref.user_id=b.user_id
                           WHERE b.user_id=? AND b.source_day<=?
                           ORDER BY b.source_day DESC, b.workout_id DESC""", (uid, today)).fetchall()
    grant = diary_guard.stamp(db, uid)
    saved = [_feedback(r, grant) for r in notes if r["workout_id"] in done]
    history = [(r["workout_id"], r["version"]) for r in notes]
    stamps = workout_sets._versions(db, uid, [w["id"] for w in rows])
    revision = workout_sets._digest([uid, today, grant, stamps, history])
    # A cue is for the next session on a later day, only. Stop once a subsequent
    # session has already happened. A changed source needs explicit reconfirmation.
    cue = None
    visible = [r for r in saved if r["remind"]]
    if visible:
        source = visible[0]
        later = [w for w in rows if w["date"] > source["date"] and (w["date"] >= today or w.get("completedSets") or w.get("failed"))]
        later_day = min((w["date"] for w in later), default=None)
        if not source["stale"] and not any(w.get("completedSets") or w.get("failed") for w in later) and (later_day is None or later_day >= today):
            cue = {"id": source["id"], "date": source["date"], "goal": source["goal"], "target": later_day}
    return {"items": saved, "cue": cue, "revision": revision}


def change(store, db, uid, data):
    """One per-workout feedback. Updates require a fresh revision. No sensor or timing inference."""
    if (not isinstance(data, dict) or data.get("confirm") is not True
            or type(data.get("id")) is not int or not 0 < data["id"] < 2**63
            or not isinstance(data.get("date"), str) or not isinstance(data.get("revision"), str)):
        raise ValueError("请先选择完成过的卧推记录。")
    fields = {"id", "date", "revision", "confirm", "action"}
    today = date.today().isoformat()
    rows = store.records(db, uid, "workouts")
    target = next((w for w in rows if w["id"] == data["id"] and w["date"] == data["date"] and w["date"] <= today
                   and eligible(w) and w.get("completedSets", 0) > 0), None)
    if not target:
        raise workout_sets.StaleWorkout("对应的正式组已变化，请重新选择记录。")
    current = state(db, uid, rows, today)
    if data["revision"] != current["revision"] or diary_guard.changing(db, uid):
        raise workout_sets.StaleWorkout("卧推记录、提示或同步授权有更新，请重新打开。")
    ident = target["id"]
    clip = None
    if "videoSource" in data:
        from . import diary_reviews
        fields.add("videoSource")
        clip = diary_reviews.verify_source(store, db, uid, data["videoSource"], data["date"], target["name"], feedback=True)
        if clip["via"] in ("手动", "编号") and target["id"] not in clip["linked"]:
            raise ValueError("本段视频已关联其他组，请先核对来源。")
    if data.get("action") == "remove" and set(data) == fields:
        db.execute("DELETE FROM bench_feedback WHERE user_id=? AND workout_id=?", (uid, ident))
    elif data.get("action") == "save" and set(data) == fields | {"outcome", "goal", "remind"}:
        outcome, goal, remind = data["outcome"], data["goal"], data["remind"]
        if outcome not in ("met", "missed", "unclear") or type(remind) is not bool:
            raise ValueError("请选择实际执行情况。")
        if goal is not None and (type(goal) not in (int, float) or not .1 <= goal <= 30
                                 or not isfinite(goal) or round(goal, 2) != goal):
            raise ValueError("停顿时长请填 0.1 至 30 秒，可留空。")
        stamp = workout_sets._versions(db, uid, [ident])[0][1]
        if clip and clip["source"] == "diary":
            stamp = workout_sets._digest([stamp, diary_guard.stamp(db, uid)])
        if remind:
            # A newly selected source replaces, never stacks with, prior cues.
            later = [w for w in rows if attempt(w) and w["date"] > target["date"]
                     and (w.get("completedSets") or w.get("failed"))]
            if later:
                raise ValueError("此后已有卧推尝试，请在最近一次完成的正式组上设置提示。")
            db.execute("UPDATE bench_feedback SET remind=0,version=lower(hex(randomblob(16))) "
                       "WHERE user_id=? AND remind=1 AND workout_id<>?", (uid, ident))
        # A direct edit becomes independent feedback. Remove old provenance before
        # confirming the new observation to prevent an obsolete clip from muting it.
        db.execute("DELETE FROM bench_video_sources WHERE workout_id=? AND user_id=?", (ident, uid))
        db.execute("""INSERT INTO bench_feedback VALUES(?,?,?,?,?,?,?,?)
                       ON CONFLICT(workout_id) DO UPDATE SET source_stamp=excluded.source_stamp, goal=excluded.goal,
                       outcome=excluded.outcome, remind=excluded.remind, version=excluded.version
                       WHERE bench_feedback.user_id=excluded.user_id AND bench_feedback.source_day=excluded.source_day""",
                   (uid, ident, target["date"], stamp, goal, outcome, int(remind), uuid4().hex))
        if clip:
            # Picking a row in feedback also pins the clip to that row. Looking
            # at a same-day suggestion alone cannot select a set or turn on a cue.
            record = (uid, target["date"], clip["source"], clip["id"])
            if clip["via"] != "手动":
                db.execute("INSERT OR REPLACE INTO diary_review_links VALUES(?,?,?,?,'work',?)", (*record, ident))
            db.execute("INSERT INTO bench_video_sources VALUES(?,?,?,?,?)", (ident, *record))
    else:
        raise ValueError("请重新核对卧推反馈。")
    return {"ok": True, "benchFeedback": state(db, uid, rows, today)}
