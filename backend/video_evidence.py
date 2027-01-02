"""Local-only evidence for a replay. Raw video, file names and paths never enter this module."""
from hmac import compare_digest
import re

from .diary_records import fields, require


# Keep the per-review fingerprint outside diary snapshots, assistant prompts and activity summaries.
SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_local_video_refs(
 user_id INTEGER NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL CHECK(source='local'),
 review_id TEXT NOT NULL, proof TEXT NOT NULL CHECK(length(proof)=64),
 PRIMARY KEY(user_id,day,source,review_id),
 FOREIGN KEY(user_id,day,source,review_id) REFERENCES diary_reviews ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS bench_video_sources(
 workout_id INTEGER PRIMARY KEY REFERENCES bench_feedback(workout_id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, review_id TEXT NOT NULL,
 FOREIGN KEY(user_id,day,source,review_id) REFERENCES diary_reviews ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_bench_video_ref ON bench_video_sources(user_id,day,source,review_id);
-- Reusing a plan row after undo creates a new attempt. Keep the original
-- timestamps, but never silently transfer the video to that new attempt.
CREATE TRIGGER IF NOT EXISTS hold_replaced_video_attempt BEFORE UPDATE OF data ON workouts
WHEN (COALESCE(json_extract(NEW.data,'$.completedSets'),json_extract(NEW.data,'$.done'),0)=0
     AND COALESCE(json_extract(OLD.data,'$.completedSets'),json_extract(OLD.data,'$.done'),0)>0)
 OR COALESCE(json_extract(NEW.data,'$.failed'),0)<>COALESCE(json_extract(OLD.data,'$.failed'),0)
 OR json_extract(NEW.data,'$.side') IS NOT json_extract(OLD.data,'$.side')
 OR COALESCE(json_extract(NEW.data,'$.perSide'),0)<>COALESCE(json_extract(OLD.data,'$.perSide'),0)
 OR COALESCE(json_extract(NEW.data,'$.phase'),'work')<>COALESCE(json_extract(OLD.data,'$.phase'),'work')
 OR COALESCE(json_extract(NEW.data,'$.measure'),'reps')<>COALESCE(json_extract(OLD.data,'$.measure'),'reps')
BEGIN
 UPDATE diary_review_links SET row_id=0 WHERE user_id=OLD.user_id AND kind='work' AND row_id=OLD.id
   AND EXISTS (SELECT 1 FROM diary_reviews r WHERE (r.user_id,r.day,r.source,r.review_id)=
     (diary_review_links.user_id,diary_review_links.day,diary_review_links.source,diary_review_links.review_id)
     AND json_extract(r.data,'$.kind')='动作视频');
END;
-- A user-entered observation survives a removed source, but its next-session
-- cue requires explicit reconfirmation. Never revive it when a row id is reused.
CREATE TRIGGER IF NOT EXISTS hold_removed_bench_source AFTER DELETE ON bench_video_sources
BEGIN
 UPDATE bench_feedback SET source_stamp='',remind=0,version=lower(hex(randomblob(16)))
 WHERE user_id=OLD.user_id AND workout_id=OLD.workout_id AND source_day=OLD.day;
END;
CREATE TRIGGER IF NOT EXISTS hold_changed_bench_tip AFTER UPDATE OF data ON diary_reviews
WHEN json_extract(OLD.data,'$.tip') IS NOT json_extract(NEW.data,'$.tip')
BEGIN
 DELETE FROM bench_video_sources WHERE user_id=OLD.user_id AND day=OLD.day
   AND source=OLD.source AND review_id=OLD.review_id;
END;
"""
for _event in ("INSERT", "UPDATE"):
    SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS hold_changed_bench_link_{_event} AFTER {_event} ON diary_review_links
BEGIN
 DELETE FROM bench_video_sources WHERE user_id=NEW.user_id AND day=NEW.day
   AND source=NEW.source AND review_id=NEW.review_id AND workout_id<>NEW.row_id;
END;
"""

ANGLES = {"side": "侧面", "diagonal": "斜侧面", "limited": "机位受限"}
METHODS = {"auto": "本机手腕轨迹估算", "manual": "手动标点", "adjusted": "手腕轨迹估算后手动调整"}


def _proof(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "无法核对原片，请重新选择。")
    return value


def annotate(row, evidence):
    """Explain one observable transition. No dosage, diagnosis, inferred zero or automatic reminder."""
    keys = ("angle", "method", "rep", "partial", "proof")
    fields(evidence, keys, keys)
    angle, method, index = (evidence[k] for k in ("angle", "method", "rep"))
    require(row["view"] == "本机视频" and not row["marks"])
    require(isinstance(angle, str) and angle in ANGLES and isinstance(method, str) and method in METHODS)
    require(type(evidence["partial"]) is bool and type(index) is int and 1 <= index <= len(row["reps"]))
    proof = _proof(evidence["proof"])
    rep = row["reps"][index - 1]
    limited = angle == "limited" or evidence["partial"]
    limits = "看不清完整轨迹，只保留核对过的片段。" if limited else ""
    if angle == "diagonal":
        limits += "斜侧面有透视偏差。"
    if evidence["partial"]:
        limits += "部分画面未计入。"
    if limited:
        cue = "下次从侧面拍全肩、肘和手腕，核对最低点前后的轨迹。"
    elif "rise" not in rep:
        cue = "下次慢放最低点前后，分开标出最低点和开始推起的时刻。"
    elif len(row["reps"]) > 1:
        cue = "下次用同一机位，比较首次和末次的下放用时。"
    else:
        cue = "下次用同一机位，核对最低点到推起的时间。"
    down = rep["bottom"] - rep["start"]
    note = f"{METHODS[method]}，下放约 {down:.2f} 秒。"
    if "rise" not in rep:
        note += "推起起点未标，无法单独计算停顿。"
    else:
        note += f"最低点至推起约 {rep['rise'] - rep['bottom']:.2f} 秒。"
    row["view"] = ANGLES[angle]
    row["summary"] = f"卧推逐次复盘 · {METHODS[method]}"
    row["marks"] = [dict(at=rep["bottom"], label=f"第 {index} 次最低点", observation=note, cue=cue)]
    row["limits"] = limits + "时间点不能确定是否触胸、负重或主观强度。"
    return proof


def existing(db, uid, day, rid):
    result = db.execute("SELECT proof FROM diary_local_video_refs WHERE user_id=? AND day=? AND review_id=?",
                        (uid, day, rid)).fetchone()
    return result and result[0]


def check(db, uid, day, data, review, revision):
    keys = ("id", "source", "revision")
    fields(data, (*keys, "proof"), keys)
    require(review and review["kind"] == "动作视频" and data["revision"] == revision,
            "分析或记录已变化，请重新打开当天复盘。")
    stored = existing(db, uid, day, review["id"]) if review["source"] == "local" else None
    if stored is None:
        require("proof" not in data, "这份分析没有原片核对信息，请重新打开。")
        return {"matched": False}
    require(compare_digest(stored, _proof(data.get("proof"))), "不是保存分析时的原片，请重新选择。")
    return {"matched": True}
