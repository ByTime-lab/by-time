"""Read-only diary annotations. Neither snapshots nor local film markers are ledger rows."""
import json
import re

from . import bench_feedback, diary_guard, video_evidence, workout_sets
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
CREATE TABLE IF NOT EXISTS diary_review_revisions(
 user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL, revision TEXT NOT NULL,
 PRIMARY KEY(user_id,day)
);
-- A manual receipt applies only to that reviewed snapshot. No account,
-- device, text or duplicate analysis payload is needed to mark provenance.
CREATE TABLE IF NOT EXISTS diary_manual_reviews(
 user_id INTEGER NOT NULL REFERENCES diary_consent(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, source TEXT NOT NULL CHECK(source='diary'), review_id TEXT NOT NULL,
 PRIMARY KEY(user_id,day,source,review_id),
 FOREIGN KEY(user_id,day,source,review_id) REFERENCES diary_reviews ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS diary_video_tombstones(
 user_id INTEGER NOT NULL REFERENCES users(id), day TEXT NOT NULL, review_id TEXT NOT NULL,
 PRIMARY KEY(user_id,day,review_id)
);
CREATE TRIGGER IF NOT EXISTS removed_local_markers AFTER DELETE ON diary_reviews WHEN OLD.source='local'
BEGIN
 INSERT OR IGNORE INTO diary_video_tombstones VALUES(OLD.user_id, OLD.day, OLD.review_id);
END;
CREATE TRIGGER IF NOT EXISTS diary_clear_reviews AFTER DELETE ON diary_consent
BEGIN
 DELETE FROM diary_reviews WHERE user_id=OLD.user_id AND source='diary';
END;
""" + video_evidence.SCHEMA
for _table in ("diary_reviews", "diary_review_links", "diary_manual_reviews"):
    for _op in ("INSERT", "DELETE", "UPDATE"):
        _ref = "OLD" if _op == "DELETE" else "NEW"
        _when = " WHEN OLD.data IS NOT NEW.data" if _table == "diary_reviews" and _op == "UPDATE" else ""
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS bump_{_table}_{_op} AFTER {_op} ON {_table}{_when}
BEGIN
 INSERT INTO diary_review_revisions VALUES({_ref}.user_id,{_ref}.day,lower(hex(randomblob(16))))
 ON CONFLICT(user_id,day) DO UPDATE SET revision=excluded.revision;
END;
"""
# A previously linked record that was moved, replaced or removed must not be
# silently redirected to a different same-name record. Also upgrade old triggers.
for _kind, _table in (("meal", "meals"), ("work", "workouts")):
    for _op in ("DELETE", "UPDATE"):
        _condition = "OLD.user_id<>NEW.user_id OR OLD.date<>NEW.date"
        if _kind == "work":
            _condition += " OR json_extract(OLD.data,'$.exerciseId') IS NOT json_extract(NEW.data,'$.exerciseId')"
        else:
            _condition += " OR OLD.name IS NOT NEW.name"
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS hold_link_{_kind}_{_op} BEFORE {_op} ON {_table}
{"WHEN " + _condition if _op == "UPDATE" else ""}
BEGIN
 UPDATE diary_review_links SET row_id=0 WHERE user_id=OLD.user_id AND kind='{_kind}' AND row_id=OLD.id;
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


def _access(db, uid, day):
    """None means the whole day is authorized. Otherwise only explicit receipts."""
    grant = db.execute("""SELECT a.first,a.scopes,p.first,p.scopes FROM diary_consent c
                          LEFT JOIN diary_auto a USING(user_id) LEFT JOIN diary_policy p USING(user_id)
                          WHERE c.user_id=?""", (uid,)).fetchone()
    if not grant:
        return set()

    def covers(first, raw):
        try:
            scopes = json.loads(raw) if raw else None
        except (TypeError, ValueError):
            return False
        return bool(first and day >= first and isinstance(scopes, list) and "reviews" in scopes)

    # Never widen access before the replacement policy has an acknowledgement.
    if covers(grant[0], grant[1]) and (grant[2] is None or covers(grant[2], grant[3])):
        return None
    return {r[0] for r in db.execute("SELECT review_id FROM diary_manual_reviews WHERE user_id=? AND day=?",
                                     (uid, day))}


def visible(db, uid, day):
    """Hidden copies need a full, confirmed re-import. Empty days stay incremental."""
    allowed = _access(db, uid, day)
    return allowed is None or all(r[0] in allowed for r in db.execute(
        "SELECT review_id FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'", (uid, day)))


def incoming(db, uid, day, rows):
    """None means unchanged. An explicit empty list may be a deletion."""
    current = {k: json.loads(v) for k, v in db.execute(
        "SELECT review_id,data FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'", (uid, day))}
    updated = {v["id"]: v for v in validate(rows)}
    return None if current == updated and visible(db, uid, day) else rows


def pending_counts(db, uid, day):
    """Send counts with the dashboard state, never the analysis text or media."""
    counts = {"meal": 0, "work": 0}
    allowed = _access(db, uid, day)
    for rid, raw in db.execute("SELECT review_id,data FROM diary_reviews WHERE user_id=? AND day=? AND source='diary'",
                               (uid, day)):
        if allowed is not None and rid not in allowed:
            continue
        row = json.loads(raw)
        if row["state"] == "待确认":
            counts["meal" if row["kind"] == "餐食照片" else "work"] += 1
    return counts


def _link_kind(data):
    return "meal" if data["kind"] == "餐食照片" else "work"


def _link_identity(data):
    """A revised explanation is still the same subject. A reused key need not be."""
    if data["kind"] == "餐食照片":
        subject = data["slot"]
    elif data["kind"] == "动作视频":
        # Two clips of the same movement may even have the same duration.
        # A changed timeline requires the user to select the matching set again.
        subject = (exercise_key(data["name"]), data["duration"], data["view"], data["reps"],
                   [mark["at"] for mark in data["marks"]])
    else:
        subject = frozenset(exercise_key(m["name"]) for m in data["moves"])
    return data["kind"], subject, data.get("status") == "计划", frozenset(data["recordIds"])


def save(db, uid, day, rows, *, automatic=False):
    # Keep a user's selection across wording changes, never across subjects.
    require(uid == 2 and type(automatic) is bool
            and db.execute("SELECT 1 FROM diary_consent WHERE user_id=?", (uid,)).fetchone(),
            "请先连接并确认私有日记。")
    if automatic:
        require(not diary_guard.changing(db, uid) and _access(db, uid, day) is None,
                "分析授权或同步范围已变化，请重新同步。")
    incoming_by_id = {r["id"]: r for r in validate(rows)}
    # A timed-out confirmation may have completed remotely. Obsolete edits
    # must not block other actions or persist once the refreshed review is final.
    stale = db.execute("SELECT review_id FROM diary_decision "
                       "WHERE user_id=? AND day=? AND state='stale'", (uid, day)).fetchone()
    if stale and not any(r["id"] == stale[0] and r["state"] == "待确认" for r in rows):
        db.execute("DELETE FROM diary_decision WHERE user_id=? AND day=? AND state='stale'", (uid, day))
    old = db.execute("""SELECT r.review_id,r.data,l.kind FROM diary_reviews r
                         LEFT JOIN diary_review_links l USING(user_id,day,source,review_id)
                         WHERE r.user_id=? AND r.day=? AND r.source='diary'""", (uid, day)).fetchall()
    for rid, raw, kind in old:
        updated = incoming_by_id.get(rid)
        if updated is None:
            db.execute("DELETE FROM diary_reviews WHERE user_id=? AND day=? AND source='diary' AND review_id=?",
                       (uid, day, rid))
            continue
        previous = json.loads(raw)
        if automatic and previous != updated:
            db.execute("DELETE FROM diary_manual_reviews WHERE user_id=? AND day=? AND review_id=?",
                       (uid, day, rid))
        if kind is not None and (kind != _link_kind(updated) or _link_identity(previous) != _link_identity(updated)):
            # An explicit hold also prevents the single-candidate fallback
            # from immediately reassigning a different record after a change.
            db.execute("""UPDATE diary_review_links SET kind=?,row_id=0
                          WHERE user_id=? AND day=? AND source='diary' AND review_id=?""",
                       (_link_kind(updated), uid, day, rid))
        elif previous["kind"]=="动作视频" and any(
                previous.get(k)!=updated.get(k) for k in ("marks","limits","sampleSeconds")):
            # Wording can change the observation without moving its timeline.
            # Preserve the user's chosen row, but re-confirm any dependent cue.
            db.execute("DELETE FROM bench_video_sources WHERE user_id=? AND day=? AND source='diary' AND review_id=?",
                       (uid,day,rid))
    db.executemany("""INSERT INTO diary_reviews VALUES(?,?,'diary',?,?)
        ON CONFLICT(user_id,day,source,review_id) DO UPDATE SET data=excluded.data""",
                   ((uid, day, r["id"], json.dumps(r, ensure_ascii=False)) for r in rows))
    if not automatic:
        db.executemany("INSERT OR IGNORE INTO diary_manual_reviews VALUES(?,?,'diary',?)",
                       ((uid, day, rid) for rid in incoming_by_id))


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
        if w.get("weightUnknown"):
            label += " · 负重未填"
        elif w.get("weight") is not None and (w["weight"] or w.get("measure", "reps") == "reps"):
            label += f" · {w['weight']:g} 公斤"
        if w.get("measure") == "seconds" and w.get("durationSeconds") is not None:
            label += f" × {w['durationSeconds']:g} 秒"
        elif w.get("measure", "reps") == "reps" and w.get("reps"):
            label += " × " + str(w["reps"]) + " 次"
        if w.get("effort") is not None:
            intensity = f"{w['effort']:g}"
            if w.get("effortMax") is not None and w["effortMax"] != w["effort"]:
                intensity += f" 至 {w['effortMax']:g}"
            label += f" · 主观强度 {intensity} 级"
        if w.get("phase") == "warmup":
            label += " · 热身"
        if w.get("side"):
            label += " · 左侧" if w["side"] == "left" else " · 右侧"
        if w.get("failedReps"):
            label += f" · 未完成 {w['failedReps']} 次"
        elif w.get("failed"):
            label += " · 未完成"
        detail = {}
        if bench_feedback.eligible(w) and w.get("completedSets"):
            detail = dict(workingSets=w["completedSets"], volume=w["volume"] if not w.get("weightUnknown") else None)
        targets["work"].append(dict(id=w["id"], name=w["name"], label=label, group=w.get("setGroup"), **detail))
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


def _compatible(data, candidate):
    if data["kind"] == "餐食照片":
        return data["slot"] == candidate["name"]
    return any(exercise_key(m["name"]) == exercise_key(candidate["name"]) for m in data.get("moves", [data]))


def _revision(db, uid, day, targets):
    revision = db.execute("SELECT revision FROM diary_review_revisions WHERE user_id=? AND day=?",
                          (uid, day)).fetchone()
    meals = [tuple(r) for r in db.execute("""SELECT m.id,r.revision FROM meals m JOIN meal_revisions r ON m.id=r.meal_id
                                          WHERE m.user_id=? AND m.date=? ORDER BY m.id""", (uid, day))]
    work = workout_sets._versions(db, uid, [v["id"] for v in targets["work"]])
    return workout_sets._digest([uid, day, revision and revision[0], diary_guard.stamp(db, uid), meals, work])


def _links(db, uid, day, targets):
    allowed = _access(db, uid, day)
    by_id = {(kind, rid): int(lid) for kind, rid, lid in db.execute("""
        SELECT b.kind,b.remote_id,i.local_id FROM diary_base b JOIN diary_identity i
        ON b.user_id=i.user_id AND b.kind=i.kind AND b.local_id=i.stable_id
        WHERE b.user_id=? AND b.day=? AND b.kind IN ('meal','work')""", (uid, day))}
    result = []
    for source, rid, raw, linked_kind, manual in db.execute("""SELECT r.source,r.review_id,r.data,l.kind,l.row_id FROM diary_reviews r
        LEFT JOIN diary_review_links l USING(user_id,day,source,review_id)
        WHERE r.user_id=? AND r.day=? ORDER BY r.rowid DESC""", (uid, day)):
        if source != "local" and (source != "diary" or allowed is not None and rid not in allowed):
            continue
        data = json.loads(raw)
        if data.get("id") != rid:
            continue
        kind = _link_kind(data)
        candidates = targets[kind]
        # Older snapshots may already have an incompatible link. Stay
        # detached on read without writing to a migrated personal diary.
        if manual is not None and (linked_kind != kind or data.get("status") == "计划"):
            manual = 0
        exact = {by_id.get((kind, rid)) for rid in data["recordIds"]}
        ids = [v["id"] for v in candidates if v["id"] in exact and _compatible(data, v)]
        via = "编号" if ids else None
        if not ids and manual and not data["recordIds"]:
            if any(v["id"] == manual and _compatible(data, v) for v in candidates):
                via, ids = "手动", [manual]
            else:
                manual = 0
        if not ids and manual is None and not data["recordIds"] and data.get("status") != "计划":
            ids = _match_day(data, candidates)
            if ids:
                via = "同日匹配"
        extra = {}
        detached = manual == 0 and not ids
        if data["kind"] == "动作视频":
            extra["unlinked"] = detached
            if data["name"] == "平板卧推":
                visible = data["reps"] or data["marks"]
                extra["suggestedSeconds"] = bench_feedback.suggested_seconds(data) if visible and not detached else None
        result.append({**data, "source": source, "linked": ids, "via": via, "detached": detached, **extra})
    return result


def verify_source(store, db, uid, source, day, name, *, feedback=False):
    """A shown count and a user's chosen exercise are distinct from a diary fact."""
    allowed = ("source", "date", "id", "revision", "confirm")
    fields(source, allowed, allowed)
    require(uid == 2 and source["source"] in ("local", "diary") and source["date"] == day
            and source["confirm"] is True and not diary_guard.changing(db, uid))
    targets = _targets(store, db, uid, day)
    require(_revision(db, uid, day, targets) == source["revision"], "分析或记录已变化，请重新打开。")
    entry = next((r for r in _links(db, uid, day, targets) if r["source"] == source["source"]
                  and r["id"] == source["id"]), None)
    require(entry and entry["kind"] == "动作视频" and exercise_key(entry["name"]) == exercise_key(name)
            and not entry["detached"] and ((entry["reps"] or entry["marks"]) if feedback else
                                            entry["reps"] and not entry["linked"]),
            "请选择对应的动作分析，已关联的记录无需再添加。")
    return entry


def _save_video(db, uid, day, targets, payload):
    """Store the markers and optional user-selected row together, never a workout."""
    from datetime import date
    fields(payload, ("date", "clip", "id", "evidence", "rowId", "revision"), ("clip", "id"))
    require(day <= date.today().isoformat(), "不能将视频记在未来。")
    clip = payload["clip"]
    validate_video(clip)
    require(clip["reps"] and clip["name"] == "平板卧推", "请至少确认一次完整卧推。")
    rid = _key(payload["id"])
    identity = (uid, day, rid)
    require(not db.execute("SELECT 1 FROM diary_video_tombstones WHERE user_id=? AND day=? AND review_id=?",
                           identity).fetchone(), "这份分析已删除，请重新选择视频。")
    row = dict(id=rid, kind="动作视频", state="仅分析", recordIds=[], summary="卧推逐次复盘",
               limits="依据画面时间点，不能判断触胸、负重或动作是否合格。", **clip)
    proof = video_evidence.annotate(row, payload["evidence"]) if "evidence" in payload else None
    if proof:
        require(not db.execute("""SELECT 1 FROM diary_local_video_refs WHERE user_id=? AND day<>? AND review_id=?
                                   UNION ALL SELECT 1 FROM diary_video_tombstones WHERE user_id=? AND day<>? AND review_id=?""",
                               identity + identity).fetchone(), "本次分析已用于其他日期，请先核对原记录。")
    target = payload.get("rowId")
    require(("rowId" in payload) == ("revision" in payload))
    if "rowId" in payload:
        require(type(target) is int and isinstance(payload["revision"], str)
                and any(v["id"] == target and _compatible(row, v) for v in targets["work"]),
                "请选择当天已记录的对应卧推组。")
    # A lost response may be retried with the pre-save revision. Never replay a
    # previous assignment onto a clip that was subsequently detached or relinked.
    previous = db.execute("""SELECT r.data, l.row_id FROM diary_reviews r
        LEFT JOIN diary_review_links l USING(user_id,day,source,review_id)
        WHERE r.user_id=? AND r.day=? AND r.source='local' AND r.review_id=?""", identity).fetchone()
    if previous:
        require(json.loads(previous[0]) == row and proof == video_evidence.existing(db, *identity)
                and (target is None or previous[1] == target), "已保存的分析或对应组有变化，请重新打开。")
        return
    if target is not None:
        require(payload["revision"] == _revision(db, uid, day, targets), "记录已变化，请重新选择对应组。")
    db.execute("INSERT INTO diary_reviews VALUES(?,?,'local',?,?)",
               (*identity, json.dumps(row, ensure_ascii=False)))
    if proof:
        db.execute("INSERT INTO diary_local_video_refs VALUES(?,?,'local',?,?)", (*identity, proof))
    if target is not None:
        db.execute("INSERT INTO diary_review_links VALUES(?,?,'local',?,'work',?)", (*identity, target))


def dispatch(store, db, uid, action, payload):
    from .store import day as valid_day
    require(uid == 2 and isinstance(payload, dict) and "date" in payload)
    day = valid_day(payload.get("date"))
    targets = _targets(store, db, uid, day)
    if action == "reviews":
        fields(payload, ("date", "checkVideo"))
        if "checkVideo" in payload:
            query = payload["checkVideo"]
            require(isinstance(query, dict))
            review = next((v for v in _links(db, uid, day, targets)
                           if v["id"] == query.get("id") and v["source"] == query.get("source")), None)
            return video_evidence.check(db, uid, day, query, review, _revision(db, uid, day, targets))
    elif action == "review-video":
        _save_video(db, uid, day, targets, payload)
    else:
        keys = ("date", "source", "id", "revision")
        fields(payload, (*keys, "rowId") if action == "review-link" else keys, keys)
        require(payload["revision"] == _revision(db, uid, day, targets),
                "训练、饮食或分析已更新，请重新读取当天数据。")
        where = (uid, day, payload["source"], _key(payload["id"]))
        require(payload["source"] in ("diary", "local"))
        if payload["source"] == "diary":
            allowed = _access(db, uid, day)
            require(not diary_guard.changing(db, uid) and (allowed is None or payload["id"] in allowed),
                    "请先确认同步范围，再关联日记分析。")
        clause = " WHERE user_id=? AND day=? AND source=? AND review_id=?"
        current = db.execute("SELECT data FROM diary_reviews" + clause, where).fetchone()
        require(current, "分析已更新，请重新打开当日记录。")
        if action == "review-delete":
            require(payload["source"] == "local", "请在私有日记中管理已同步的分析。")
            db.execute("DELETE FROM diary_reviews" + clause, where)
        else:
            require(action == "review-link" and "rowId" in payload)
            analysis = json.loads(current[0])
            require(not analysis["recordIds"] and analysis.get("status") != "计划",
                    "已关联日记编号或训练计划，请从原始日记核对。")
            kind = _link_kind(analysis)
            row = payload["rowId"]
            if row is not None:
                require(type(row) is int and any(v["id"] == row and _compatible(analysis, v) for v in targets[kind]),
                        "请选择同一档案当天对应的动作或餐次。")
                db.execute("INSERT OR REPLACE INTO diary_review_links VALUES(?,?,?,?,?,?)", (*where, kind, row))
            else:
                db.execute("INSERT OR REPLACE INTO diary_review_links VALUES(?,?,?,?,?,?)", (*where, kind, 0))
    from . import diary_assistant
    items = _links(db, uid, day, targets)
    refs = {r[0] for r in db.execute("SELECT review_id FROM diary_local_video_refs WHERE user_id=? AND day=?",
                                     (uid, day))}
    for item in items:
        if item["source"] == "local" and item["kind"] == "动作视频":
            item["localMatch"] = item["id"] in refs
        choices = targets[_link_kind(item)]
        item["candidates"] = [v["id"] for v in choices if _compatible(item, v)]
    return {"date": day, "targets": targets, "items": items,
            "revision": _revision(db, uid, day, targets),
            **diary_assistant.status(db, day)}
