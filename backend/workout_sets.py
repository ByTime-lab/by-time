"""Save manual exercise sessions as individual, report-compatible workout rows."""

from collections import Counter
from datetime import date
from hashlib import sha256
import json
import re

from . import diary_guard

SCHEMA = """
CREATE TABLE IF NOT EXISTS workout_set_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS workout_set_members (
    workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    session_id INTEGER NOT NULL REFERENCES workout_set_sessions(id),
    position INTEGER NOT NULL,
    phase_override TEXT
);
CREATE INDEX IF NOT EXISTS ix_workout_set_members_session ON workout_set_members(session_id,position);
CREATE TABLE IF NOT EXISTS workout_set_writes (
    user_id INTEGER NOT NULL REFERENCES users(id),
    request_key TEXT NOT NULL,
    signature TEXT NOT NULL,
    record_ids TEXT NOT NULL,
    PRIMARY KEY (user_id,request_key)
);
CREATE TABLE IF NOT EXISTS workout_stamps(
    workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workout_proofs(
    user_id INTEGER NOT NULL REFERENCES users(id), event TEXT NOT NULL, version TEXT NOT NULL,
    PRIMARY KEY(user_id,event)
);
CREATE TABLE IF NOT EXISTS workout_step_restore(
    workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id), stamp TEXT NOT NULL, prescription TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workout_step_voided(
    user_id INTEGER NOT NULL REFERENCES users(id), request_key TEXT NOT NULL,
    workout_id INTEGER NOT NULL, revision TEXT NOT NULL, PRIMARY KEY (user_id,request_key)
);
INSERT INTO workout_stamps SELECT id,lower(hex(randomblob(16))) FROM workouts
    WHERE NOT EXISTS(SELECT 1 FROM workout_stamps WHERE workout_id=workouts.id);
-- A deleted integer id can be reused, even for a different exercise or user.
CREATE TRIGGER IF NOT EXISTS workout_created_stamp AFTER INSERT ON workouts BEGIN
    INSERT INTO workout_stamps VALUES(NEW.id,lower(hex(randomblob(16))))
        ON CONFLICT(workout_id) DO UPDATE SET version=excluded.version;
END;
CREATE TRIGGER IF NOT EXISTS workout_modified_stamp AFTER UPDATE ON workouts
WHEN OLD.date IS NOT NEW.date OR OLD.data IS NOT NEW.data OR OLD.user_id IS NOT NEW.user_id BEGIN
    UPDATE workout_stamps SET version=lower(hex(randomblob(16))) WHERE workout_id=NEW.id;
END;
"""
for _action in ("INSERT", "UPDATE", "DELETE"):
    _source = "OLD" if _action == "DELETE" else "NEW"
    _different = ("WHEN OLD.session_id IS NOT NEW.session_id OR OLD.position IS NOT NEW.position "
                  "OR OLD.phase_override IS NOT NEW.phase_override") if _action == "UPDATE" else ""
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS workout_group_stamp_{_action} AFTER {_action} ON workout_set_members
    {_different} BEGIN
        UPDATE workout_stamps SET version=lower(hex(randomblob(16))) WHERE workout_id={_source}.workout_id;
    END;
    """
_LIMIT = 100
_PHASES = ("warmup", "work", "mobility")
_MEASURES = ("reps", "seconds", "activity")
_DETAILS = ("rest", "minutes", "effort", "effortMax", "reserve", "fatigue", "durationSeconds",
            "distanceMeters", "perSide", "side", "failedReps", "pain", "notes", "setRole", "targets", "weightUnknown",
            "technique")
_FEEDBACK = ("effort", "effortMax", "reserve", "fatigue", "pain")
_ROWS = {*_DETAILS, "id", "phase", "phaseOverride", "measure", "weight", "reps", "done", "failed"}


class StaleWorkout(ValueError):
    """The submitted editor is out of date."""


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _versions(db, uid, ids):
    if not ids:
        return []
    unique = sorted(set(ids))
    rows = []
    for start in range(0, len(unique), 400):
        block = unique[start:start+400]
        marks = ",".join("?" for _ in block)
        rows.extend(tuple(r) for r in db.execute(f"""SELECT id,version FROM workouts
               JOIN workout_stamps ON workout_id=id WHERE user_id=? AND id IN ({marks}) ORDER BY id""",
                                                  (uid, *block)))
    if len(rows) != len(unique):
        raise StaleWorkout("原训练记录已变化，请重新核对。")
    return rows


def proof(db, uid, kind, key, ids, *, save=False):
    """An idempotency key alone cannot prove returned rows are still current."""
    if not ids:
        raise StaleWorkout("找不到原训练记录，请核对训练日历。")
    event = _digest([kind, key])
    version = _digest([diary_guard.stamp(db, uid), _versions(db, uid, ids)])
    if save:
        db.execute("INSERT INTO workout_proofs VALUES(?,?,?)", (uid, event, version))
    elif not db.execute("SELECT 1 FROM workout_proofs WHERE user_id=? AND event=? AND version=?",
                        (uid, event, version)).fetchone():
        raise StaleWorkout("这次操作已处理，但原记录可能已修改或删除，请核对训练日历。")
    return ids


def _phase_input(row):
    from .store import number

    if not isinstance(row, dict):
        raise ValueError("请核对每组训练数据。")
    override = row.get("phaseOverride")
    measure = row.get("measure", "reps")
    failed = row.get("failed", False)
    if (override is not None and override not in _PHASES) or measure not in _MEASURES or type(failed) is not bool:
        raise ValueError("请选择有效的训练阶段、计量方式和完成状态。")
    weight = number(row.get("weight", 0), "训练重量", 0, 1200)
    unknown = row.get("weightUnknown", False)
    if type(unknown) is not bool or unknown and (weight != 0 or measure != "reps"):
        raise ValueError("请区分未记录的负重和明确填写的零公斤。")
    return override, measure, failed, weight


def _needs_weight(exercise, measure):
    return measure == "reps" and exercise["kind"] == "力量" and exercise["equipment"] != "徒手"


def classify(rows):
    """Mark a lower ascending lead-in only when a working load is established."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= _LIMIT:
        raise ValueError("请记录一至一百组训练。")
    values = [_phase_input(row) for row in rows]
    repetitions = Counter(weight for override, measure, failed, weight in values
                          if measure == "reps" and override not in ("warmup", "mobility") and not failed and weight > 0)
    confirmed = [weight for override, measure, failed, weight in values
                 if override == "work" and measure == "reps" and not failed and weight > 0]
    anchor = next(iter(confirmed), None)
    if anchor is None:
        anchor = max((weight for weight, count in repetitions.items() if count >= 2), default=None)

    boundary = 0
    if anchor is not None:
        leading = []
        for index, (override, measure, failed, weight) in enumerate(values):
            if (measure != "reps" or failed or rows[index].get("weightUnknown")
                    or weight >= anchor or override in ("work", "mobility")):
                break
            leading.append(weight)
        else:
            index = len(values)
        if index < len(values):
            override, measure, failed, weight = values[index]
            if (weight == anchor and measure == "reps" and not failed and override not in ("warmup", "mobility")
                    and all(left <= right for left, right in zip(leading, leading[1:]))):
                boundary = index
    return [override or ("warmup" if index < boundary else "work")
            for index, (override, measure, failed, weight) in enumerate(values)]


def _expanded(records, *, source, kind):
    rows = []
    order = {}
    for workout in records:
        key = workout.get("setGroup")
        if key is not None:
            order.setdefault(key, workout["id"])
    for workout in sorted(records, key=lambda w: (
        order.get(w.get("setGroup"), w["id"]), w.get("setIndex", 0)
    )):
        is_history = source == "history"
        count = workout["completedSets"] if is_history else workout["sets"]
        for index in range(count):
            if len(rows) == _LIMIT:
                return rows
            failed = not is_history and workout.get("failed", False)
            row = {
                "weight": workout["weight"], "reps": workout["reps"],
                "measure": workout.get("measure", "reps"),
                "phaseOverride": workout.get("phaseOverride", workout.get("phase")),
                "done": not failed and kind == "record" and (source != "record" or index < workout["completedSets"]),
                "failed": failed,
            }
            if workout.get("weightUnknown"):
                row["weightUnknown"]=True
            if is_history:
                row["previousPhase"] = workout.get("phase", "work")
            if not is_history and index == 0:
                row["id"] = workout["id"]
            if "videoTiming" in workout and not is_history and index == 0:
                row["hasVideoTiming"] = True
            detail_fields = ("rest", "durationSeconds", "distanceMeters", "perSide", "side") if is_history else _DETAILS
            row.update((key, workout[key]) for key in detail_fields if key in workout)
            if index:
                # Legacy minutes describe the whole workout, not each set.
                row.pop("minutes", None)
                if index >= workout["completedSets"]:
                    # Ratings belong to the completed prefix. Keep explicitly
                    # prescribed effort on unstarted plans. Symptoms are never
                    # an instruction for subsequent sets.
                    for field in (_FEEDBACK if workout["completedSets"] else ("fatigue", "pain")):
                        row.pop(field, None)
            rows.append(row)
    return rows


def _pending(records, kind):
    waiting = [w for w in records if w["completedSets"] < w["sets"] and not w.get("failed")]
    if kind == "plan":
        started = {w["setGroup"] for w in records if w.get("setGroup") is not None
                   and (w["completedSets"] or w.get("failed"))}
        return [w for w in waiting if not w["completedSets"] and w.get("setGroup") not in started]
    groups = {w["setGroup"] for w in waiting if w.get("setGroup") is not None}
    pending_ids = {w["id"] for w in waiting}
    return [w for w in records if w["id"] in pending_ids or w.get("setGroup") in groups]


def _history(records, exercise_id, selected):
    today = date.today().isoformat()
    earlier = [w for w in records if w["exerciseId"] == exercise_id and w["date"] < selected
               and w["date"] <= today and w["completedSets"] > 0 and not w.get("failed")]
    if not earlier:
        return []
    latest = [w for w in earlier if w["date"] == earlier[-1]["date"]]
    session_starts = {}
    for w in latest:
        group = w.get("setGroup")
        if group is None:
            session_starts[None] = w["id"]
        else:
            session_starts.setdefault(group, w["id"])
    last_session = max(session_starts, key=session_starts.__getitem__)
    return [w for w in latest if w.get("setGroup") == last_session]


def _warmup_templates(history, planned):
    plan_work = [w for w in planned if w.get("phaseOverride") not in ("warmup", "mobility")]
    if (not plan_work or any(w.get("weightUnknown") for w in plan_work)
            or any(w.get("phaseOverride") == "warmup" for w in planned)):
        return []
    compatible = {(w["measure"], bool(w.get("perSide"))) for w in plan_work}
    if compatible != {("reps", bool(plan_work[0].get("perSide")))}:
        return []
    limit = min(w["weight"] for w in plan_work)
    return [dict(w, phaseOverride="warmup") for w in history
            if w["previousPhase"] == "warmup" and not w.get("weightUnknown")
            and w["weight"] < limit and (w["measure"], bool(w.get("perSide"))) in compatible]


def _snapshot(store, db, uid, selected, exercise_id, kind, edit_id):
    from .store import Missing, day

    selected = day(selected)
    catalog = store.exercise_map(db, uid)
    if type(exercise_id) is not int or exercise_id not in catalog:
        raise ValueError("请从动作库选择训练动作。")
    if kind not in ("record", "plan"):
        raise ValueError("请选择记录训练或制定计划。")
    records = store.records(db, uid, "workouts")
    same_day = [w for w in records if w["date"] == selected and w["exerciseId"] == exercise_id]
    earlier = _history(records, exercise_id, selected)
    source_date = earlier[-1]["date"] if earlier else None
    if edit_id is not None:
        if type(edit_id) is not int or edit_id < 1:
            raise ValueError("要修改的训练记录编号无效。")
        direct = next((w for w in records if w["id"] == edit_id), None)
        if direct is None:
            raise Missing("未找到这组训练。")
        group = direct.get("setGroup")
        editable = ([w for w in records if w.get("setGroup") == group] if group is not None else [direct])
        if kind == "plan" and any(w["completedSets"] or w.get("failed") for w in editable):
            raise ValueError("训练已经开始。请在下一练调整剩余组，或在实际训练中修改已做的组。")
        source = "record"
        rows = _expanded(editable, source=source, kind=kind)
    elif editable := _pending(same_day, kind):
        source = "plan"
        rows = _expanded(editable, source=source, kind=kind)
        if not any(w["completedSets"] or w.get("failed") for w in editable):
            warmups = _warmup_templates(_expanded(earlier, source="history", kind=kind), rows)
            rows = warmups[:_LIMIT - len(rows)] + rows
    elif earlier:
        source = "history"
        rows = _expanded(earlier, source=source, kind=kind)
    else:
        source = "default"
        mobility = catalog[exercise_id]["kind"] == "活动度"
        rows = [dict(weight=0, reps=1 if mobility else 8, measure="activity" if mobility else "reps",
                     phaseOverride="mobility" if mobility else None, done=kind == "record", failed=False)
                for _ in range(1 if mobility else 3)]
        if _needs_weight(catalog[exercise_id], rows[0]["measure"]):
            for row in rows:
                row["weightUnknown"] = True
    # Avoid silently replacing very large legacy plans with a shortened editor.
    if sum(w["sets"] for w in editable) > _LIMIT:
        raise ValueError("既有训练超过一百组，请在训练日历先缩小要记录的范围。")
    for row, phase in zip(rows, classify(rows)):
        row.pop("previousPhase", None)
        row["phase"] = phase
    tokens = _versions(db, uid, [row["id"] for row in same_day + editable + earlier])
    grant = diary_guard.stamp(db, uid)
    origin = _digest([uid, grant, edit_id, _versions(db, uid, [row["id"] for row in editable])])
    revision = _digest([uid, grant, selected, exercise_id, kind, edit_id, same_day, editable, rows, tokens])
    return dict(source=source, sourceDate=source_date, editVersion=origin, hasSameDay=bool(same_day), date=selected, exerciseId=exercise_id,
                rows=rows, revision=revision), editable


def preview(store, db, uid, selected, exercise_id, kind="record", edit_id=None):
    return _snapshot(store, db, uid, selected, exercise_id, kind, edit_id)[0]


def _resolve_weight(row, original, exercise):
    # In old clients the field may be omitted on edits. Only a supplied
    # numeric weight (including zero) can turn an unknown load into a known one.
    if "weight" in row:
        return row
    measure = row.get("measure", "reps")
    same = original.get("exerciseId") == exercise["id"] and original.get("measure", "reps") == measure
    unknown = original.get("weightUnknown", False) if same else _needs_weight(exercise, measure)
    if unknown and row.get("weightUnknown") is False:
        raise ValueError("请填写实际负重，或将负重留空。")
    weight = original["weight"] if same and not row.get("weightUnknown") else 0
    return {"weight": weight, "weightUnknown": unknown, **row}


def save(store, db, uid, data):
    """Caller owns an immediate transaction and commits all changes at once."""
    from .store import can_move_workout, day, prepare_workout

    keys = {"date", "exerciseId", "editId", "kind", "revision", "rows", "requestId", "videoSource"}
    if not isinstance(data, dict) or set(data) - keys:
        raise ValueError("训练记录格式无效。")
    revision = data.get("revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise ValueError("请先读取训练组再保存。")
    request_id = data.get("requestId")
    signature = _digest({k: v for k, v in data.items() if k != "requestId"})
    if request_id is None:
        request_id = signature
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request_id):
        raise ValueError("保存请求编号无效，请重新打开训练记录。")
    prior = db.execute("SELECT signature,record_ids FROM workout_set_writes WHERE user_id=? AND request_key=?",
                       (uid, request_id)).fetchone()
    if prior:
        if prior["signature"] != signature:
            raise StaleWorkout("本次保存内容已变化，请重新打开训练记录。")
        return {"ok": True, "ids": proof(db, uid, "sets", request_id, json.loads(prior["record_ids"])), "alreadySaved": True}

    selected, exercise_id = day(data.get("date")), data.get("exerciseId")
    kind, edit_id = data.get("kind", "record"), data.get("editId")
    seen, prepared = set(), []
    snapshot, editable = _snapshot(store, db, uid, selected, exercise_id, kind, edit_id)
    if revision != snapshot["revision"]:
        raise StaleWorkout("训练记录已经更新，请重新打开后再保存。")
    if any(pending_step(db, uid, w["id"]) for w in editable):
        raise StaleWorkout("有关联余组尚未同步，请先完成同步或逐组撤销。")
    if any(w.get("minimumOpenSets") for w in editable):
        raise StaleWorkout("中间有缺组，请在专注训练中逐组核对，保留后面已练的组号。")
    for item in editable:
        if item["sets"] > 1:
            _guard_legacy_split(db, uid, item)
    # Removing the original sets and adding new ones is also a move. It
    # produces no UPDATE on the old rows, so check the whole source group.
    if any(not can_move_workout(db, uid, w["date"], selected, w["id"]) for w in editable):
        raise StaleWorkout("训练已关联日记或正在同步，暂不能跨日移动。")
    rows = data.get("rows")
    catalog = store.exercise_map(db, uid)
    old_by_id = {w["id"]: w for w in editable}
    if not isinstance(rows, list) or not 1 <= len(rows) <= _LIMIT or not all(isinstance(row, dict) for row in rows):
        raise ValueError("请记录一至一百组训练。")
    rows = [_resolve_weight(row, old_by_id.get(row.get("id"), {}) if type(row.get("id")) is int else {},
                            catalog[exercise_id]) for row in rows]
    phases = classify(rows)
    for row, phase in zip(rows, phases):
        if set(row) - _ROWS:
            raise ValueError("训练组含无效字段。")
        ident = row.get("id")
        if ident is not None:
            if type(ident) is not int or ident not in old_by_id or ident in seen:
                raise ValueError("请重新选择当前档案中的训练组。")
            seen.add(ident)
        done = row.get("done", False)
        failed = row.get("failed", False)
        if type(done) is not bool or (done and failed) or (kind == "plan" and (done or failed)):
            raise ValueError("请选择有效的完成状态。")
        if (done or failed) and selected > date.today().isoformat():
            raise ValueError("实际训练不能记在未来日期。")
        measure = row.get("measure", "reps")
        entry = dict(exerciseId=exercise_id, date=selected, sets=1, phase=phase, measure=measure,
                     reps=row.get("reps", 1) if measure == "reps" else 1, weight=row["weight"],
                     done=done, completedSets=int(done), failed=failed)
        entry.update((key, row[key]) for key in _DETAILS if key in row)
        if not done and not failed and "failedReps" not in row:
            entry["failedReps"] = None
        prepare_workout(entry, old_by_id.get(ident), catalog=catalog)
        prepared.append((ident, entry, row.get("phaseOverride")))

    if "videoSource" in data:
        from . import diary_reviews
        if (kind != "record" or len(prepared) != 1 or edit_id is not None or snapshot["hasSameDay"]
                or not prepared[0][1]["done"] or prepared[0][1]["measure"] != "reps"):
            raise StaleWorkout("请只核对视频对应的一组，同日已有该动作时请关联原记录。")
        diary_reviews.verify_source(store, db, uid, data["videoSource"], selected, catalog[exercise_id]["name"])

    membership = next((w["setGroup"] for w in editable if w.get("setGroup") is not None), None)
    if membership is None:
        membership = db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (?)", (uid,)).lastrowid
    ids = []
    for position, (ident, entry, override) in enumerate(prepared, 1):
        written = store.write(db, uid, "workouts", "PUT" if ident else "POST", ident, entry)["id"]
        db.execute("INSERT INTO workout_set_members VALUES (?,?,?,?) ON CONFLICT(workout_id) DO UPDATE SET "
                   "session_id=excluded.session_id, position=excluded.position, phase_override=excluded.phase_override",
                   (written, membership, position, override))
        ids.append(written)
    for ident in old_by_id.keys() - seen:
        store.write(db, uid, "workouts", "DELETE", ident, {})
    if "videoSource" in data:
        source = data["videoSource"]
        db.execute("INSERT INTO diary_review_links VALUES(?,?,?,?,?,?)",
                   (uid, selected, source["source"], source["id"], "work", ids[0]))
    proof(db, uid, "sets", request_id, ids, save=True)
    db.execute("INSERT INTO workout_set_writes VALUES (?,?,?,?)", (uid, request_id, signature, json.dumps(ids)))
    return {"ok": True, "ids": ids, "alreadySaved": False}


def revision(db, uid, workouts):
    # Include the edit sequence to reject an old tab even after complete + undo.
    sequence = db.execute("SELECT max(id) FROM edits WHERE user_id=? AND kind='workouts'", (uid,)).fetchone()[0]
    tasks = [tuple(row) for row in db.execute(
        "SELECT date,revision FROM daily_task_revisions WHERE user_id=? AND task='training' ORDER BY date", (uid,))]
    # A same-id delete/reinsert can leave the row contents and edit cursor
    # unchanged. Include the per-row stamp as proof of record identity.
    stamps = _versions(db, uid, [w["id"] for w in workouts])
    return _digest([uid, sequence, diary_guard.stamp(db, uid), workouts, tasks, stamps])


def annotate_steps(db, uid, rows):
    """Reconstruct a verified execution chain without exposing its remote keys.

    A new remainder gets a later local row number than other exercises.
    The transfer keys and the pending split, not matching names or weights,
    identify which original movement it belongs to. Keep editor membership
    separate: a pending remainder may represent several future sets.
    """
    from .diary_failed_set import annotate_performances
    annotate_performances(db,uid,rows)
    from .diary_positions import annotate
    annotate(db,uid,rows)
    if len(rows)<2:
        return
    from .diary_sync import digest
    selected={r["id"]:r for r in rows if not r.get("setGroup") and not r.get("failed")
              and "flowAnchor" not in r}
    if len(selected)<2:
        return
    by_key={}
    for ident,day,key in db.execute("""
        SELECT CAST(i.local_id AS INTEGER),COALESCE(b.day,s.day),COALESCE(b.remote_id,i.stable_id)
        FROM diary_identity i
        LEFT JOIN diary_base b ON b.user_id=i.user_id AND b.kind=i.kind AND b.local_id=i.stable_id
        LEFT JOIN diary_work_splits s ON s.user_id=i.user_id AND s.remainder=CAST(i.local_id AS INTEGER)
        WHERE i.user_id=? AND i.kind='work' AND (b.protected=0 OR s.day IS NOT NULL)
          AND COALESCE(b.day,s.day) BETWEEN ? AND ?""",
        (uid,rows[0]["date"],rows[-1]["date"])):
        row=selected.get(ident)
        if row and row["date"]==day:
            by_key[day,key]=ident
    next_id={}
    for (day,key),ident in by_key.items():
        current=selected[ident]
        if current["sets"]!=1 or current["completedSets"]!=1:
            continue
        child=by_key.get((day,digest(["remaining/1",day,key])[:32]))
        if child and current["exerciseId"]==selected[child]["exerciseId"]:
            next_id[ident]=child
    for start in set(next_id)-set(next_id.values()):
        chain=[start]
        while chain[-1] in next_id and len(chain)<=100:
            chain.append(next_id[chain[-1]])
        length=sum(selected[i]["sets"] for i in chain)
        if length>100:
            continue
        for pos,i in enumerate(chain,1):
            selected[i].update(flowStart=start,flowPosition=pos,flowSize=length)


def _split_linked_step(store, db, uid, workout):
    """Keep the stable key on the actual. Leave the original dose on the remainder."""
    linked=db.execute("""SELECT COALESCE(b.remote_id,i.stable_id) FROM diary_identity i LEFT JOIN diary_base b
                          ON b.user_id=i.user_id AND b.kind=i.kind AND b.local_id=i.stable_id
                          JOIN diary_auto a ON a.user_id=i.user_id
                          JOIN diary_features f ON f.user_id=i.user_id
                          LEFT JOIN diary_work_splits s ON s.user_id=i.user_id AND s.remainder=?
                          WHERE i.user_id=? AND i.kind='work' AND i.local_id=?
                          AND ((b.day=? AND b.day>=a.first AND b.protected=0) OR (s.day=? AND s.day>=a.first))
                          AND instr(a.scopes,'"training"')>0
                          AND json_extract(f.features,'$.trainingSteps')=1""",
                      (workout["id"],uid,str(workout["id"]),workout["date"],workout["date"])).fetchone()
    if not linked or workout["completedSets"] or workout.get("setGroup") or workout.get("videoTiming"):
        return False
    from . import diary_sync
    ident=workout["id"]
    # Both devices derive the same opaque remainder ID from the shared
    # transfer ID, never from the weight, notes or the SQLite row number.
    pending={k:v for k,v in workout.items() if k not in
             ("id","done","volume","e1rm","name","minutes","fatigue","pain","notes",
              "flowAnchor","flowMove","flowStart","flowPosition","flowSize")}
    pending.update(sets=workout["sets"]-1,completedSets=0)
    rid=store.write(db,uid,"workouts","POST",None,pending)["id"]
    from . import training_sheet
    training_sheet.inherit(db,ident,rid)
    stable=diary_sync.digest(["remaining/1",workout["date"],linked[0]])[:32]
    if db.execute("SELECT 1 FROM diary_identity WHERE user_id=? AND kind='work' AND stable_id=?",
                  (uid,stable)).fetchone():
        raise StaleWorkout("余组已变化，请先同步再继续。")
    db.execute("INSERT INTO diary_identity VALUES(?,'work',?,?)",(uid,str(rid),stable))
    store.write(db,uid,"workouts","PUT",ident,dict(sets=1,completedSets=0))
    db.execute("INSERT INTO diary_work_splits VALUES(?,?,?,?)",(uid,workout["date"],ident,rid))
    db.execute("INSERT INTO diary_remainder_version VALUES(?,?)",(ident,_digest(_versions(db,uid,[rid]))))
    return True


def pending_step(db, uid, ident):
    return db.execute("SELECT 1 FROM diary_work_splits WHERE user_id=? AND (actual=? OR remainder=?)",
                      (uid, ident, ident)).fetchone() is not None


def _original_remainder(db,uid,ident):
    """Remember whether this exact pre-step row was the parent's untouched remainder."""
    saved=db.execute("""SELECT v.version FROM diary_remainder_version v JOIN diary_work_splits s
                        ON s.actual=v.actual WHERE s.user_id=? AND s.remainder=?""",(uid,ident)).fetchone()
    if saved and saved[0]==_digest(_versions(db,uid,[ident])):
        return saved[0]


def _undo_unpublished(store, db, uid, row, workouts):
    """Rejoin a still-local split only while its remaining prescription is intact."""
    if pending_step(db, uid, row["id"]) and db.execute(
            "SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?", (uid,row["date"])).fetchone():
        raise StaleWorkout("这组的同步回执尚未确认，请同步后再撤销。")
    match=db.execute("""SELECT s.remainder,v.version FROM diary_work_splits s
      JOIN diary_remainder_version v ON s.actual=v.actual
      WHERE s.user_id=? AND s.day=? AND s.actual=? AND
      NOT EXISTS(SELECT 1 FROM diary_outbox o WHERE o.day=s.day AND o.user_id=s.user_id)""",
      (uid,row["date"],row["id"])).fetchone()
    if not match:
        return False
    pending=next((w for w in workouts if w["id"]==match[0] and w["date"]==row["date"]),None)
    if (not pending or pending["completedSets"] or pending["exerciseId"]!=row["exerciseId"]
            or _digest(_versions(db,uid,[pending["id"]]))!=match[1]):
        raise StaleWorkout("余组也有修改，请先同步或从最后一组开始撤销。")
    fields={k:pending.get(k) for k in ("reps","weight","durationSeconds","reserve","effort","effortMax","rest")}
    fields["failedReps"]=None
    fields.update(sets=pending["sets"]+1,completedSets=0,weightUnknown=bool(pending.get("weightUnknown")))
    store.write(db,uid,"workouts","PUT",row["id"],fields)
    store.write(db,uid,"workouts","DELETE",pending["id"],{})
    return True


def _guard_legacy_split(db, uid, workout):
    """A shared aggregate cannot become unrelated rows if its owner changes it.

    Only the explicit step protocol can bind a fresh remainder to its parent.
    An unacknowledged upload can own the source even before there is a base.
    A local identity alone (e.g. after preview) does not establish ownership.
    """
    ident, day = workout["id"], workout["date"]
    if db.execute("""
      SELECT 1 FROM diary_identity i WHERE i.user_id=? AND i.kind='work' AND i.local_id=? AND (
        EXISTS(SELECT 1 FROM diary_base b WHERE b.user_id=i.user_id AND b.day=?
               AND b.kind=i.kind AND b.local_id=i.stable_id)
        OR EXISTS(SELECT 1 FROM diary_outbox o, json_each(o.state,'$.bases') b
                  WHERE o.user_id=i.user_id AND o.day=? AND json_extract(b.value,'$[0]')='work'
                  AND json_extract(b.value,'$[1]')=i.stable_id))""",
      (uid, str(ident), day, day)).fetchone() or pending_step(db,uid,ident):
        raise StaleWorkout("这条合并记录已关联日记，不能单独拆组。请在原日记核对已练和剩余组，再同步。")
    if db.execute("""SELECT 1 FROM diary_review_links WHERE user_id=? AND kind='work' AND row_id=?
                    UNION ALL SELECT 1 FROM bench_feedback WHERE user_id=? AND workout_id=?""",
                  (uid,ident,uid,ident)).fetchone():
        raise StaleWorkout("这条合并记录已有训练分析，请先核对关联的原组。")


def _split_legacy(store, db, uid, workout):
    """Preserve the original row id and group order when one set diverges."""
    _guard_legacy_split(db, uid, workout)
    group = db.execute('INSERT INTO workout_set_sessions(user_id) VALUES (?)', (uid,)).lastrowid
    for i, row in enumerate(_expanded([workout], source='record', kind='record'), 1):
        ident = row.pop('id', None)
        row.pop('hasVideoTiming', None)
        row.update(date=workout['date'], exerciseId=workout['exerciseId'], sets=1,
                   completedSets=int(row['done']), phase=workout.get('phase', 'work'))
        written = store.write(db, uid, 'workouts', 'PUT' if ident else 'POST', ident, row)['id']
        if not ident:
            from . import training_sheet
            training_sheet.inherit(db,workout['id'],written)
        db.execute('INSERT INTO workout_set_members VALUES(?,?,?,?)', (written, group, i, row['phase']))
    return group


def _prescription(db, uid, row):
    saved=db.execute("""SELECT prescription FROM workout_step_restore r JOIN workout_stamps s
                          ON r.workout_id=s.workout_id AND r.stamp=s.version
                       WHERE r.user_id=? AND r.workout_id=?""",(uid,row["id"])).fetchone()
    return json.loads(saved[0]) if saved else None


def _remember(db, uid, ident, fields):
    db.execute("""INSERT OR REPLACE INTO workout_step_restore
                  SELECT workout_id,?,version,? FROM workout_stamps WHERE workout_id=?""",
               (uid,json.dumps(fields),ident))


def _attempt_fields(row, action, changes):
    measure=row.get("measure","reps")
    if (("reps" in changes and measure!="reps") or
            ("durationSeconds" in changes and measure!="seconds") or
            any(type(v) not in (int,float) and not (
                action=='correct' and k in ('effort','reserve') and v is None
            ) for k,v in changes.items())):
        raise ValueError("请核对训练计量方式和数值。")
    if action=="fail" and (measure!="reps" or "reps" in changes or "durationSeconds" in changes):
        raise ValueError("仅按次训练可以记录未完成的尝试。")
    if "failedReps" in changes:
        misses=changes["failedReps"]
        if (type(misses) is not int or measure!="reps" or not 0<=misses<=500 or
                misses==0 and action!="correct" or action=="complete" and "reps" not in changes):
            raise ValueError("请分别核对成功次数和未完成次数。")
        if not misses:
            changes["failedReps"]=None
    if "effort" in changes:
        changes["effortMax"]=None
    if action=="correct" and (not changes or row.get("videoTiming")):
        raise ValueError("请在原动作记录中核对这组数据。")


def _record_failure(store, db, uid, row, changes):
    # A zero-success attempt is additional evidence. The prescribed set
    # remains available for a retry and its transfer key never changes.
    data={k:row[k] for k in ("date","exerciseId","phase","measure","setRole","reps","side",
                                 "perSide","weight","weightUnknown","technique") if k in row}
    if "weight" in changes:
        data.pop("weightUnknown",None)
    data.update(changes,sets=1,completedSets=0,failed=True)
    attempt_id=store.write(db,uid,"workouts","POST",None,data)["id"]
    from . import training_sheet
    training_sheet.inherit(db,row["id"],attempt_id)
    _remember(db,uid,attempt_id,{"extraAttempt":True,"rest":row.get("rest")})
    return attempt_id


def _step_request(data):
    from .store import day
    if not isinstance(data,dict):
        raise ValueError('请重新读取本组训练。')
    action, ident, key = data.get('action'), data.get('id'), data.get('requestId')
    actual={'weight','reps','durationSeconds','effort','reserve','failedReps'}
    fields = {'complete':actual|{'retryOf'}, 'correct':actual|{'setNumber'}, 'fail':actual, 'undo': set(), 'replace': {'exerciseId'}}
    if (not isinstance(action, str) or action not in fields or type(ident) is not int or not 0<ident<2**63 or
            set(data) - {'action','id','requestId','date','revision','focusVersion'} - fields[action] or
            not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', key)):
        raise ValueError('请重新读取本组训练。')
    selected = day(data.get('date'))
    if selected > date.today().isoformat():
        raise ValueError('不能在未来日期记录实际训练。')
    return selected, action, ident, key, _digest(['step', data]), fields[action]


def _step_ack(data, ident, saved):
    return dict(ok=True,id=ident,sourceId=data['id'],alreadySaved=saved,requestId=data['requestId'],
                date=data['date'],action=data['action'])


def _prior_step(store, db, uid, data, key, signature):
    prior = db.execute('SELECT signature,record_ids FROM workout_set_writes WHERE user_id=? AND request_key=?',
                       (uid, key)).fetchone()
    if prior:
        if prior[0] != signature:
            raise StaleWorkout('操作编号已使用，请刷新训练。')
        if prior[1]=="[]":
            removed=db.execute("SELECT workout_id,revision FROM workout_step_voided WHERE user_id=? AND request_key=?",
                               (uid,key)).fetchone()
            if not removed or removed[1]!=revision(db,uid,store.records(db,uid,"workouts")):
                raise StaleWorkout("已撤销过这次尝试，请刷新训练。")
            return _step_ack(data, removed[0], True)
        return _step_ack(data, proof(db, uid, 'step', key, json.loads(prior[1]))[0], True)


def step_receipt(store, db, uid, data):
    """Read-only lookup. Never run a missing command while checking a lost reply."""
    _, _, _, key, signature, _ = _step_request(data)
    prior = _prior_step(store,db,uid,data,key,signature)
    return dict(prior,found=True) if prior else dict(found=False,requestId=key)


def step(store, db, uid, data):
    """An immediate transaction covers the receipt, revision check and actual set."""
    selected, action, ident, key, signature, allowed = _step_request(data)
    prior = _prior_step(store,db,uid,data,key,signature)
    if prior:
        return prior
    if "focusVersion" in data and selected != date.today().isoformat():
        raise StaleWorkout("已经跨日，请在训练日历核对原记录。")
    workouts = store.records(db, uid, 'workouts')
    if data.get('revision') != revision(db, uid, workouts):
        raise StaleWorkout('训练已变更，请重新读取后继续。')
    from . import focus_clock
    clock=focus_clock.read(db,uid,selected)
    if 'focusVersion' in data:
        if data['focusVersion']!=(clock or {}).get('version'):
            raise StaleWorkout('另一端调整了休息或组次，请先核对。')
        if action in ('complete','fail') and focus_clock.resting(clock):
            raise ValueError('休息还未结束，请先确认是否跳过休息。')
    row = next((w for w in workouts if w['id'] == ident and w['date'] == selected), None)
    if not row or (row.get('failed') and action!='undo') or (
            action in ('undo','correct') and not (row['completedSets'] or row.get('failed'))) or (
            action not in ('undo','correct') and row['completedSets'] >= row['sets']):
        raise ValueError('这组训练当前无法执行该操作。')
    changes = {k: data[k] for k in allowed if k in data}
    from . import diary_failed_set
    if "retryOf" in changes and type(changes["retryOf"]) is not int:
        raise ValueError("请核对原失败记录。")
    mark_retry=diary_failed_set.check_retry(db,uid,row,action,changes.pop("retryOf",None))
    number=changes.pop("setNumber",1 if row["sets"]==1 else None)
    if action=="correct" and (type(number) is not int or not 1<=number<=row["completedSets"]):
        raise ValueError("请选择已完成的具体组号。")
    if action == 'replace':
        replacement = data.get('exerciseId')
        if type(replacement) is not int or replacement not in store.exercise_map(db, uid) or replacement == row['exerciseId']:
            raise ValueError('请选择其他动作。')
    if action in ('complete','fail','correct'):
        _attempt_fields(row,action,changes)
    group = row.get('setGroup')
    explicit_weight = "weight" in changes and row.get("weightUnknown")
    affected = [ident]
    parent_version = _original_remainder(db,uid,ident) if action=="complete" else None
    if row['sets'] > 1 and action == 'complete' and _split_linked_step(store,db,uid,row):
        # Even at the prescribed weight, preserve individual IDs when a
        # subsequent set is edited before the next exchange.
        row = dict(row,sets=1)
    elif row['sets'] > 1 and (action=='correct' or (action == 'complete' and (explicit_weight or
            any(row.get(k) not in (None, "") for k in ("rest", *_FEEDBACK))
            or any(row.get(k) != v for k,v in changes.items())))
                              or (action == 'replace' and row['completedSets'])):
        group = _split_legacy(store, db, uid, row)
        workouts = store.records(db, uid, 'workouts', selected, selected)
        affected = [w['id'] for w in workouts if w.get('setGroup') == group]
        row = next(w for w in workouts if w.get('setGroup') == group and (
            w["setIndex"]==number if action=="correct" else not w['done']))
        ident = row['id']
    removed=False
    if action == 'replace':
        target = store.exercise_map(db, uid)[replacement]
        pending = [row] if group is None else sorted(
            [w for w in workouts if w.get('setGroup') == group and w['date'] == selected
             and not w['done'] and not w.get('failed')], key=lambda w:w['setIndex'])
        new_group = db.execute('INSERT INTO workout_set_sessions(user_id) VALUES (?)', (uid,)).lastrowid if group else None
        affected.extend(w['id'] for w in pending)
        for index, item in enumerate(pending, 1):
            # Never transfer load, subjective feedback or timing to a different exercise.
            store.write(db, uid, 'workouts', 'PUT', item['id'], dict(exerciseId=replacement, weight=0,
                        weightUnknown=_needs_weight(target, item.get('measure', 'reps')),
                        notes='', pain='', effort=None, effortMax=None, reserve=None, fatigue=None, perSide=False,
                        distanceMeters=None, minutes=None, videoTiming=None, side=None, failedReps=None))
            if new_group:
                db.execute('INSERT INTO workout_set_members VALUES(?,?,?,?)',
                           (item['id'], new_group, index, item.get('phaseOverride')))
    elif action=='fail':
        ident=_record_failure(store,db,uid,row,changes)
    elif action=='undo':
        saved=_prescription(db,uid,row)
        original=saved.pop("_parentVersion",None) if saved else None
        if row.get("failed"):
            if not saved or not saved.get("extraAttempt"):
                raise StaleWorkout("这次尝试已有更改，请在训练日历核对。")
            store.write(db,uid,"workouts","DELETE",ident,{})
            removed=True
        elif not _undo_unpublished(store,db,uid,row,workouts):
            fields=dict(saved or {},completedSets=row['completedSets']-1,failedReps=None)
            store.write(db,uid,"workouts","PUT",ident,fields)
        if original and not removed:
            # Applies equally to the last single set (no child split). Never
            # bless an edited child by overwriting its parent's older stamp.
            db.execute("""UPDATE diary_remainder_version SET version=? WHERE version=? AND actual=(
              SELECT actual FROM diary_work_splits WHERE user_id=? AND remainder=?)""",
              (_digest(_versions(db,uid,[ident])),original,uid,ident))
        db.execute("DELETE FROM workout_step_restore WHERE user_id=? AND workout_id=?",(uid,ident))
    else:
        saved=_prescription(db,uid,row) if action=="correct" else {
            k:row.get(k) for k in ("weight","reps","effort","effortMax","reserve","durationSeconds","rest")}
        if action=="complete":
            saved["weightUnknown"]=bool(row.get("weightUnknown"))
            if parent_version:
                saved["_parentVersion"]=parent_version
            if row["sets"]==1 and not row["completedSets"]:
                # Starting the rest timer is not evidence of how long the
                # user rested. Likewise a planned effort is not a rating.
                changes["rest"]=None
                for field in ("effort","effortMax","reserve"):
                    changes.setdefault(field,None)
            changes['completedSets']=row["completedSets"]+1
        store.write(db, uid, 'workouts', 'PUT', ident, changes)
        if saved and row["sets"]==1:
            _remember(db,uid,ident,saved)
    if action != 'replace':
        from . import daily_tasks
        if not daily_tasks.training_time_held(db,uid,selected):
            status="active" if clock and action=="undo" else None
            db.execute("UPDATE daily_tasks SET status=? WHERE user_id=? AND date=? AND task='training'", (status,uid,selected))
    if removed:
        affected=[]
        db.execute("INSERT INTO workout_step_voided VALUES(?,?,?,?)",
                   (uid,key,ident,revision(db,uid,store.records(db,uid,"workouts"))))
    else:
        affected = list(dict.fromkeys([ident, *affected]))
        proof(db, uid, 'step', key, affected, save=True)
    db.execute('INSERT INTO workout_set_writes VALUES(?,?,?,?)', (uid,key,signature,json.dumps(affected)))
    if not mark_retry and row.get("flowAnchor"):
        from . import diary_positions
        diary_positions.after_step(db,uid,workouts,row,action)
    focus_clock.after_step(db,uid,selected,clock,action,row,ident)
    if mark_retry:
        diary_failed_set.mark_intent(db,uid,row,action)
    return _step_ack(data, ident, False)
