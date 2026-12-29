"""Day-plan admission and undo. The diary remains the sole source of truth.

Callers use a read transaction for previews and BEGIN IMMEDIATE for writes.
A receipt binds the mutable subset to this profile, diary grant and local day.
"""
from datetime import datetime
import json
import re
from time import time

from . import (daily_tasks, day_choices, day_context, diary_guard, diary_records, metric_changes,
               next_training, reminders, schedule, week_agent, workout_sets)
from .diary_sync import digest, encode

SCHEMA="""
CREATE TABLE IF NOT EXISTS day_adjustments(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
    handle TEXT NOT NULL, signature TEXT NOT NULL, expires INTEGER NOT NULL,
    scope TEXT NOT NULL, snapshot TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(user_id,handle)
);
CREATE INDEX IF NOT EXISTS day_adjustments_expiry ON day_adjustments(expires);
DELETE FROM day_adjustments WHERE expires<CAST(strftime('%s','now') AS INTEGER);
"""
_LIFETIME=15*60
_STALE="日程、执行进度或授权已变，请重新试排。"
_UNDO="后续记录或同步状态已变，本次没有覆盖新数据。"


def _preview(store,db,uid,now,limits):
    ctx=day_context.snapshot(store,db,uid,now,limits.get("keep"),equipment=limits.get("equipment"))
    return day_choices.preview(ctx,limits,now)


def _receipt(db,uid,day,handle):
    return db.execute("SELECT * FROM day_adjustments WHERE user_id=? AND day=? AND handle=?",
                      (uid,day,handle)).fetchone()


def _scope(db,uid,day,snap):
    # Only guard affected objects. A new lunch must not prevent reverting training.
    watch=[uid,day,diary_guard.journal_version(db,uid)]
    if "window" in snap:
        watch.append(week_agent._scope(db,uid,[day]))
        watch.append(schedule.settings(db,uid)["training"])
        watch.append(schedule.settings(db,uid)["duration"])
    if "dinner" in snap:
        marker=db.execute("SELECT revision FROM daily_task_revisions WHERE user_id=? AND date=? AND task='dinner'",
                          (uid,day)).fetchone()
        watch.append([marker[0] if marker else None,schedule.settings(db,uid)["dinner"]])
    if "metric" in snap:
        live=db.execute("""SELECT version FROM metric_revisions JOIN body_metrics ON metric_id=id
                          WHERE user_id=? AND date=? ORDER BY seq DESC LIMIT 1""",(uid,day)).fetchone()
        watch.append(live[0] if live else None)
    # A round trip to another endpoint may own a previous slot or sleep
    # even though all visible values remain equal.
    watch.append([tuple(r) for r in db.execute("""SELECT kind,local_id,remote_id,fingerprint,server_hash
        FROM diary_base WHERE user_id=? AND day=? AND (kind='slot' OR (kind='metric' AND local_id='sleepHours'))
        ORDER BY kind,local_id""",(uid,day)) if (
            r[0]=="metric" and "metric" in snap or r[1]=="training" and "window" in snap or
            r[1]=="dinner" and "dinner" in snap)])
    return digest(watch)


def _check(db,uid,day,entry):
    if not entry or entry["expires"]<time():
        raise workout_sets.StaleWorkout("本次撤销已过期，请打开日记核对。")
    result=json.loads(entry["result"])
    snap=json.loads(entry["snapshot"])
    if entry["scope"]!=_scope(db,uid,day,snap):
        raise workout_sets.StaleWorkout(_UNDO)
    return result,snap


def _set_window(db,uid,day,minutes):
    week_agent._window(db,uid,day,minutes)


def _clock(db,uid,day,key):
    row=db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task=?",
                   (uid,day,key)).fetchone()
    return list(row) if row else None


def _restore_clock(db,uid,day,key,old):
    if old is None:
        db.execute("DELETE FROM daily_tasks WHERE user_id=? AND date=? AND task=?",(uid,day,key))
    else:
        daily_tasks.update(db,uid,day,dict(task=key,clock=old[0],status=old[1]))


def _sleep(store,db,uid,day,limits,record,snap):
    if not record:
        return "unchanged"
    if "sleep" not in limits:
        raise ValueError("请先提供实际睡眠时长。")
    rows=store.records(db,uid,"metrics",day,day)
    row=rows[0] if rows else {}
    if row.get("sleep")==limits["sleep"]:
        return "existing"
    if any(row.get(k) is not None for k in metric_changes.SLEEP):
        return "conflict"
    result=metric_changes.change(store,db,uid,"POST",None,dict(date=day,changes={"sleep":limits["sleep"]},
                                 journalVersion=diary_guard.journal_version(db,uid)))
    snap["metric"]=dict(id=result["id"],created=not rows)
    return "saved"


def _can_reduce(db,uid,row):
    key=row["id"]
    if row.get("failed") or row.get("videoTiming") or workout_sets.pending_step(db,uid,key):
        return False
    # Linked results have additional undo/sync invariants. Never cascade through them.
    return not db.execute("""SELECT 1 FROM diary_review_links WHERE user_id=? AND kind='work' AND row_id=?
            UNION ALL SELECT 1 FROM bench_feedback WHERE user_id=? AND workout_id=?""",
            (uid,key,uid,key)).fetchone()


def _change_plan(store,db,uid,day,option,snap,now):
    before,after=option["before"],option["after"]
    moved=before["clock"]!=after["clock"]
    marks=snap["alerts"]={"training":reminders.day_undo_markers(db,uid,day,"training",moved=moved)}
    snap["window"]=week_agent._raw_slot(db,uid,day)
    snap["removed"]=[]
    snap["reduced"]=[]
    current={w["id"]:w for w in store.records(db,uid,"workouts",day,day)}
    for cut in option["removed"]:
        entry=current[cut["id"]]
        ident=entry["id"]
        n=entry["sets"]-cut["sets"]
        if n<entry["completedSets"]+entry.get("minimumOpenSets",0) or not _can_reduce(db,uid,entry):
            raise workout_sets.StaleWorkout("这组已有分析、实绩或待同步的余组，请先在训练中核对。")
        if n:
            snap["reduced"].append([ident,entry["sets"]])
            store.write(db,uid,"workouts","PUT",ident,{"sets":n})
        else:
            # The native plan moves to short-lived local undo storage. Its ID and
            # sync key may only be restored if both are still free. No media.
            raw=db.execute("SELECT data FROM workouts WHERE user_id=? AND id=?",(uid,ident)).fetchone()[0]
            snap["removed"].append(dict(id=ident,data=raw,stable=diary_records._linked_key(db,uid,"work",ident),
                **{k:entry[k] for k in ("setGroup","setIndex","phaseOverride") if k in entry}))
            store.write(db,uid,"workouts","DELETE",ident,{})
    if moved:
        daily_tasks.update(db,uid,day,dict(task="training",clock=after["clock"]))
    if before["minutes"]!=after["minutes"]:
        _set_window(db,uid,day,after["minutes"])
    if not moved:
        reminders.restore_day_markers(db,uid,day,"training",marks["training"],now)
    if before["dinner"]!=after["dinner"]:
        marks["dinner"]=reminders.day_undo_markers(db,uid,day,"dinner",moved=True)
        snap["dinner"]=_clock(db,uid,day,"dinner")
        daily_tasks.update(db,uid,day,dict(task="dinner",clock=after["dinner"]))


def _revert_plan(store,db,uid,day,snap,now):
    marks=snap.get("alerts",{})
    if "training" in marks and not marks["training"]["moved"]:
        # Keep a deliberate snooze or silence made since a duration-only change.
        marks["training"]=reminders.day_undo_markers(db,uid,day,"training",moved=False)
    for row in snap["removed"]:
        target=row["id"]
        stable=row["stable"]
        if db.execute("SELECT 1 FROM workouts WHERE id=?",(target,)).fetchone() or (
                stable and diary_records.local_id(db,uid,"work",stable) is not None):
            raise workout_sets.StaleWorkout(_UNDO)
        original=json.loads(row["data"])
        if (original["date"]!=day or original.get("completedSets") or original.get("done") or
                original.get("failed") or original["exerciseId"] not in store.exercise_map(db,uid)):
            raise workout_sets.StaleWorkout(_UNDO)
        db.execute("INSERT INTO workouts VALUES(?,?,?,?)",(target,uid,day,row["data"]))
        db.execute("""INSERT INTO edits(user_id,kind,object_id,action,recorded_at,fields)
                      VALUES(?,'workouts',?,'create',?,?)""",
                   (uid,target,datetime.now().astimezone().isoformat(),encode(sorted(original))))
        week_agent._restore_group(db,row)
        if stable:
            db.execute("INSERT INTO diary_identity VALUES(?,'work',?,?)",(uid,str(target),stable))
    for ident,count in snap["reduced"]:
        store.write(db,uid,"workouts","PUT",ident,{"sets":count})
    slot=snap["window"]
    _restore_clock(db,uid,day,"training",slot["task"])
    _set_window(db,uid,day,slot["minutes"])
    if "dinner" in snap:
        _restore_clock(db,uid,day,"dinner",snap["dinner"])
        reminders.restore_day_markers(db,uid,day,"dinner",marks.get("dinner"),now)
    reminders.restore_day_markers(db,uid,day,"training",marks.get("training"),now)


def _undo(store,db,uid,now,data):
    key=data.get("undoToken")
    day=data["date"]
    if not isinstance(key,str) or not re.fullmatch("[a-f0-9]{64}",key):
        raise ValueError("请核对本次撤销。")
    result,snap=_check(db,uid,day,_receipt(db,uid,day,key))
    if result.get("undone"):
        return dict(result,repeated=True)
    week_agent._safe(db,uid,[day])
    if "window" in snap:
        _revert_plan(store,db,uid,day,snap,now)
    if "metric" in snap:
        metric=snap["metric"]
        if metric["created"]:
            store.write(db,uid,"metrics","DELETE",metric["id"],{})
        else:
            store.write(db,uid,"metrics","PUT",metric["id"],{"sleep":None})
    ctx=day_context.snapshot(store,db,uid,now)
    result=dict(ok=True,undone=True,date=day,revision=ctx["training"]["revision"])
    db.execute("UPDATE day_adjustments SET snapshot='{}',result=?,scope=? WHERE user_id=? AND handle=?",
               (encode(result),_scope(db,uid,day,{}),uid,key))
    return dict(result,repeated=False)


def _locked(store,db,uid,now,result):
    if result.get("replan"):
        limits=result["replan"]
        return dict(result,preview=_preview(store,db,uid,now,limits))
    return result


def _apply(store,db,uid,now,data):
    day=data["date"]
    run=next_training._request_key("day",data)
    signature=digest([uid,data])
    key=digest([uid,run])
    saved=_receipt(db,uid,day,key)
    if saved:
        if signature!=saved["signature"]:
            raise workout_sets.StaleWorkout(_STALE)
        result,_=_check(db,uid,day,saved)
        if result.get("undone"):
            raise workout_sets.StaleWorkout("本次已撤销，请重新试排。")
        return _locked(store,db,uid,now,dict(result,repeated=True))
    limits=day_choices.constraints(data.get("constraints"))
    view=_preview(store,db,uid,now,limits)
    limits=view["constraints"]
    if not view.get("token") or view["token"]!=data.get("token"):
        raise workout_sets.StaleWorkout(_STALE)
    option=next((o for o in view["options"] if o["id"]==data.get("choice")),None)
    if not option:
        raise ValueError("请重新选择今天的方案。")
    week_agent._safe(db,uid,[day])
    snap={}
    sleep=_sleep(store,db,uid,day,limits,data.get("recordSleep"),snap)
    blocked=data.get("lockDinner") and "dinner" in option["changed"]
    if not blocked:
        _change_plan(store,db,uid,day,option,snap,now)
    ctx=day_context.snapshot(store,db,uid,now)
    task=ctx["training"]
    result=dict(ok=not blocked and sleep!="conflict",sleep=sleep,applied=not blocked,date=day,
                revision=task["revision"],next=task["next"],reminders=[] if blocked else option["reminders"])
    if blocked:
        # Do not treat a new constraint as consent to a smaller alternative.
        result["replan"]=dict({k:v for k,v in limits.items() if k!="sleep"},lockDinner=True)
    else:
        result.update(before=option["before"],after=option["after"],
                      removed=[dict(id=w["id"],sets=w["sets"]) for w in option["removed"]])
    if snap:
        result["undoToken"]=key
        db.execute("DELETE FROM day_adjustments WHERE expires<?",(int(time()),))
        db.execute("INSERT INTO day_adjustments VALUES(?,?,?,?,?,?,?,?)",
                   (uid,day,key,signature,int(time())+_LIFETIME,_scope(db,uid,day,snap),encode(snap),encode(result)))
    return _locked(store,db,uid,now,dict(result,repeated=False))


def dispatch(store,db,uid,action,data,*,now=None):
    now=now or datetime.now()
    if not isinstance(data,dict) or data.get("date")!=now.date().isoformat():
        raise ValueError("日期已变化，请重新载入今天的日程。")
    fields={"describe":{"text"},"preview":{"constraints"},"apply":{"confirm","constraints","choice","token","requestId",
             "recordSleep","lockDinner"},"undo":{"undoToken","confirm"}}
    if action not in fields or set(data)-{"date"}-fields[action]:
        raise ValueError("请核对日程选项。")
    if action=="describe":
        from .day_note import describe
        return describe(data.get("text"),store.records(db,uid,"workouts",data["date"],data["date"]))
    if action=="preview":
        return _preview(store,db,uid,now,day_choices.constraints(data.get("constraints",{})))
    if data.get("confirm") is not True or any(type(data.get(k,False)) is not bool for k in ("recordSleep","lockDinner")):
        raise ValueError("请先明确确认本次操作。")
    with next_training._atomic(db):
        if action=="undo":
            return _undo(store,db,uid,now,data)
        return _apply(store,db,uid,now,data)
