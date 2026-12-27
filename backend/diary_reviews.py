"""Read-only diary annotations. Neither snapshots nor local film markers are ledger rows."""
import json
import re
from uuid import uuid4

from .diary_records import KEY_RE, MEALS, fields, numeric, require, title
from .workout_import import ALIAS_KEYS, key

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_reviews(
 user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL, source TEXT NOT NULL,
 review_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(user_id,day,source,review_id)
);
CREATE TABLE IF NOT EXISTS diary_review_links(
 user_id INTEGER NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, review_id TEXT NOT NULL,
 kind TEXT NOT NULL, row_id INTEGER NOT NULL,
 PRIMARY KEY(user_id,day,source,review_id),
 FOREIGN KEY(user_id,day,source,review_id) REFERENCES diary_reviews ON DELETE CASCADE
);
CREATE TRIGGER IF NOT EXISTS diary_clear_reviews AFTER DELETE ON diary_consent
BEGIN
 DELETE FROM diary_reviews WHERE user_id=OLD.user_id AND source='diary';
END;
"""
for _kind, _table in (("meal", "meals"), ("work", "workouts")):
    for _op, _when in (("DELETE", ""), ("UPDATE OF date, user_id", "WHEN OLD.date<>NEW.date OR OLD.user_id<>NEW.user_id")):
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS diary_unlink_{_kind}_{_op.split()[0]} AFTER {_op} ON {_table} {_when}
BEGIN
 DELETE FROM diary_review_links WHERE user_id=OLD.user_id AND kind='{_kind}' AND row_id=OLD.id;
END;
"""

BASE = ("id", "kind", "state", "recordIds", "summary", "limits")
VIDEO = ("name", "view", "duration", "sampleSeconds", "reps", "marks")
PHOTO = ("slot", "basis", "items", "description", "cookedGrams", "portionGrams", "totals")
TRAINING = ("status", "moves")
EXTRA = {"动作视频": VIDEO, "餐食照片": PHOTO, "训练内容": TRAINING}


def _text(value, limit=240):
    title(value, limit)
    require(not re.search(r"[\w+/=]{60,}", value, re.ASCII), "分析含有不能保存的附件或长编码。")


def _key(value):
    require(isinstance(value, str) and KEY_RE.fullmatch(value))
    return value


def _array(data, lo, hi):
    require(isinstance(data, list) and lo <= len(data) <= hi)
    return data


def validate_video(data):
    fields(data, VIDEO, VIDEO)
    _text(data["name"], 80)
    _text(data["view"], 80)
    duration = numeric(data["duration"], .01, 7200)
    numeric(data["sampleSeconds"], .000001, 10)
    last = 0
    for rep in _array(data["reps"], 0, 40):
        fields(rep, ("start", "bottom", "rise", "end"), ("start", "bottom", "end"))
        for value in rep.values():
            numeric(value, 0, duration)
        require(last <= rep["start"] < rep["bottom"] <= rep.get("rise", rep["bottom"]) < rep["end"],
                "请核对每次的下放、最低点、推起和结束时间。")
        last = rep["end"]
    last = 0
    for mark in _array(data["marks"], 0, 16):
        fields(mark, ("at", "label", "observation", "cue"), ("at", "label", "observation"))
        last = numeric(mark["at"], last, duration)
        _text(mark["label"], 80)
        _text(mark["observation"])
        if "cue" in mark:
            _text(mark["cue"])


def _photo(data):
    fields(data, PHOTO, ("slot", "basis", "items"))
    require(data["slot"] in MEALS)
    for basis in _array(data["basis"], 1, 12):
        _text(basis)
    for item in _array(data["items"], 0, 35):
        fields(item, ("name", "foodId", "grams"), ("name", "foodId", "grams"))
        _text(item["name"], 80)
        numeric(item["foodId"], 1, 2147483647, True)
        numeric(item["grams"], .01, 10000)
    if "description" in data:
        _text(data["description"], 300)
    require(data["items"] or "description" in data)
    if "cookedGrams" in data or "portionGrams" in data:
        require(data["items"] and "cookedGrams" in data and "portionGrams" in data)
        numeric(data["portionGrams"], .000001, numeric(data["cookedGrams"], .000001, 50000))
    if "totals" in data:
        limits = {"kcal": 30000, "protein": 2000, "fat": 2000, "carbs": 5000, "fiber": 1000}
        for name, value in fields(data["totals"], limits, ("kcal",)).items():
            numeric(value, 0, limits[name])


def _training(data):
    fields(data, TRAINING, TRAINING)
    require(data["status"] in ("已训练", "计划", "待核实"))
    limits = {"kg": (0, 1200), "sets": (1, 100, True), "completedSets": (0, 100, True),
              "reps": (1, 500, True), "seconds": (.000001, 86400), "distanceM": (.000001, 200000),
              "rpe": (1, 10), "rpeMax": (1, 10), "rir": (0, 10, True), "restSeconds": (0, 3600, True)}
    for move in _array(data["moves"], 1, 30):
        fields(move, (*limits, "name", "phase", "failed", "perSide", "description"), ("name", "sets"))
        _text(move["name"], 80)
        if "description" in move:
            _text(move["description"])
        for k in limits.keys() & move.keys():
            numeric(move[k], *limits[k])
        require(move.get("phase", "正式") in ("热身", "活动度", "正式"))
        require(all(type(move.get(k, False)) is bool for k in ("failed", "perSide")))


def validate(rows):
    seen = set()
    for row in _array(rows, 0, 1000):
        require(isinstance(row, dict) and isinstance(row.get("kind"), str) and row["kind"] in EXTRA)
        kind = row["kind"]
        fields(row, (*BASE, "tip", *EXTRA[kind]), BASE)
        require(_key(row["id"]) not in seen, "分析编号重复。")
        seen.add(row["id"])
        for name in ("summary", "limits", "tip"):
            if name in row:
                _text(row[name])
        ids = _array(row["recordIds"], 0, 30)
        require(len({_key(x) for x in ids}) == len(ids))
        require(row["state"] in ("仅分析", "待确认", "已记入") and (row["state"] == "已记入") == bool(ids))
        if kind == "动作视频" or kind == "训练内容" and row.get("status") != "已训练":
            require(row["state"] == "仅分析")
        details = {k: row[k] for k in EXTRA[kind] if k in row}
        {"动作视频": validate_video, "餐食照片": _photo, "训练内容": _training}[kind](details)
    return rows


def incoming(db, uid, day, rows):
    """None means unchanged. An explicit empty list may be a deletion."""
    current = {k: json.loads(v) for k, v in db.execute(
        "SELECT review_id,data FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'", (uid, day))}
    updated = {v["id"]: v for v in validate(rows)}
    return None if current == updated else rows


def pending_counts(db, uid, day):
    """Send counts with the dashboard state, never the analysis text or media."""
    counts = {"meal": 0, "work": 0}
    for raw, in db.execute("SELECT data FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'", (uid, day)):
        row = json.loads(raw)
        if row["state"] == "待确认":
            counts["meal" if row["kind"] == "餐食照片" else "work"] += 1
    return counts


def save(db, uid, day, rows):
    # Keep manual links across edits. Delete only confirmed, missing snapshots.
    ids = {r["id"] for r in rows}
    # A timed-out confirmation may have completed remotely. Obsolete edits
    # must not block other actions or persist once the refreshed review is final.
    stale = db.execute("SELECT review_id FROM diary_decision "
                       "WHERE user_id=? AND day=? AND state='stale'", (uid, day)).fetchone()
    if stale and not any(r["id"] == stale[0] and r["state"] == "待确认" for r in rows):
        db.execute("DELETE FROM diary_decision WHERE user_id=? AND day=? AND state='stale'", (uid, day))
    for rid, in db.execute("SELECT review_id FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'",
                           (uid, day)).fetchall():
        if rid not in ids:
            db.execute("DELETE FROM diary_reviews WHERE user_id=? AND day=? AND source='diary' AND review_id=?",
                       (uid, day, rid))
    db.executemany("""INSERT INTO diary_reviews VALUES(?,?,'diary',?,?)
        ON CONFLICT(user_id,day,source,review_id) DO UPDATE SET data=excluded.data""",
                   ((uid, day, r["id"], json.dumps(r, ensure_ascii=False)) for r in rows))


def exercise_key(name):
    value = key(name)
    return ALIAS_KEYS.get(value, value)


def _targets(store, db, uid, day):
    # Only return labels. Photos, free notes and original record objects are never copied.
    targets = {"meal": [], "work": []}
    for m in store.records(db, uid, "meals", day, day):
        names = "、".join(x["name"] for x in (m.get("dishes") or m.get("items") or []))
        targets["meal"].append(dict(id=m["id"], name=m["name"], label=(m["name"]+" "+names)[:100]))
    for w in store.records(db, uid, "workouts", day, day):
        if not w.get("completedSets") and not w.get("failed"):
            continue
        label = w["name"] + (" · 第 " + str(w["setIndex"]) + " 组" if w.get("setGroup") is not None
                             else " · " + str(w["completedSets"]) + " 组")
        if w.get("weight"):
            label += " · " + str(w["weight"]) + " 公斤"
        if w.get("reps"):
            label += " × " + str(w["reps"]) + " 次"
        if w.get("phase") == "warmup":
            label += " · 热身"
        if w.get("failed"):
            label += " · 未完成"
        targets["work"].append(dict(id=w["id"], name=w["name"], label=label, group=w.get("setGroup")))
    return targets


def _match_day(data, candidates):
    if data["kind"] == "餐食照片":
        matching = [v["id"] for v in candidates if v["name"] == data["slot"]]
        return matching if len(matching) == 1 else []
    # Repetitions from one exercise in a set editor session are one target.
    # Never infer which of two separate sessions a video belongs to.
    names = {exercise_key(m["name"]) for m in data.get("moves", [data])}
    by_name = {}
    for v in candidates:
        name = exercise_key(v["name"])
        if name in names:
            group = ("session", v["group"]) if v["group"] is not None else ("row", v["id"])
            by_name.setdefault(name, {}).setdefault(group, []).append(v["id"])
    return [i for groups in by_name.values() if len(groups) == 1 for i in next(iter(groups.values()))]


def _links(db, uid, day, targets):
    by_id = {(kind, rid): int(lid) for kind, rid, lid in db.execute("""
        SELECT b.kind,b.remote_id,i.local_id FROM diary_base b JOIN diary_identity i
        ON b.user_id=i.user_id AND b.kind=i.kind AND b.local_id=i.stable_id
        WHERE b.user_id=? AND b.day=? AND b.kind IN ('meal','work')""", (uid, day))}
    result = []
    for source, raw, manual in db.execute("""SELECT r.source,r.data,l.row_id FROM diary_reviews r
        LEFT JOIN diary_review_links l USING(user_id,day,source,review_id)
        WHERE r.user_id=? AND r.day=? ORDER BY r.rowid DESC""", (uid, day)):
        data = json.loads(raw)
        kind = "meal" if data["kind"] == "餐食照片" else "work"
        candidates = targets[kind]
        exact = {by_id.get((kind, rid)) for rid in data["recordIds"]}
        ids = [v["id"] for v in candidates if v["id"] in exact]
        via = "编号" if ids else None
        if not ids and manual is not None and any(v["id"] == manual for v in candidates):
            via, ids = "手动", [manual]
        if not ids and not data["recordIds"] and data.get("status") != "计划":
            ids = _match_day(data, candidates)
            if ids:
                via = "同日匹配"
        result.append({**data, "source": source, "linked": ids, "via": via})
    return result


def dispatch(store, db, uid, action, payload):
    from .store import day as valid_day
    day = valid_day(payload.get("date"))
    targets = _targets(store, db, uid, day)
    if action == "reviews":
        fields(payload, ("date",))
    elif action == "review-video":
        fields(payload, ("date", "clip", "id"), ("clip", "id"))
        clip = payload["clip"]
        validate_video(clip)
        require(clip["reps"] and clip["name"] == "平板卧推", "请至少确认一次完整卧推。")
        # A retry with the same client id never duplicates a clip.
        rid = _key(payload["id"])
        row = dict(id=rid, kind="动作视频", state="仅分析", recordIds=[], summary="卧推逐次复盘",
                   limits="依据画面时间点，不能判断触胸、负重或动作是否合格。", **clip)
        db.execute("INSERT OR IGNORE INTO diary_reviews VALUES(?,?,'local',?,?)",
                   (uid, day, rid, json.dumps(row, ensure_ascii=False)))
        previous = db.execute("SELECT data FROM diary_reviews WHERE user_id=? AND day=? AND source='local' AND review_id=?",
                              (uid, day, rid)).fetchone()
        require(json.loads(previous[0]) == row, "已保存的时间点与本次不同，请另存。")
    else:
        fields(payload, ("date", "source", "id", "rowId"), ("source", "id"))
        where = (uid, day, payload["source"], _key(payload["id"]))
        require(payload["source"] in ("diary", "local"))
        clause = " WHERE user_id=? AND day=? AND source=? AND review_id=?"
        current = db.execute("SELECT data FROM diary_reviews" + clause, where).fetchone()
        require(current, "分析已更新，请重新打开当日记录。")
        if action == "review-delete":
            require(payload["source"] == "local", "请在私有日记中管理已同步的分析。")
            db.execute("DELETE FROM diary_reviews" + clause, where)
        else:
            require(action == "review-link" and "rowId" in payload)
            kind = "meal" if json.loads(current[0])["kind"] == "餐食照片" else "work"
            row = payload["rowId"]
            if row is not None:
                require(type(row) is int and any(v["id"] == row for v in targets[kind]),
                        "请选择同一天、同一档案下的记录。")
                db.execute("INSERT OR REPLACE INTO diary_review_links VALUES(?,?,?,?,?,?)", (*where, kind, row))
            else:
                db.execute("DELETE FROM diary_review_links" + clause, where)
    from . import diary_assistant
    return {"date": day, "targets": targets, "items": _links(db, uid, day, targets),
            **diary_assistant.status(db, day)}
