"""Explicit consent for one failed set. No raw workout payload is stored here."""
import json
from collections import Counter

from .diary_records import KEY_RE, require, fields, work_wire
from .diary_sync import digest
from . import diary_positions

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_retry_link(
    user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
    day TEXT NOT NULL, version INTEGER NOT NULL,
    remote_id TEXT NOT NULL, failed_id TEXT NOT NULL,
    movement INTEGER NOT NULL, position INTEGER NOT NULL, allowed INTEGER NOT NULL,
    approved TEXT, PRIMARY KEY(user_id,day,remote_id,failed_id)
);
CREATE TABLE IF NOT EXISTS diary_retry_review(
    user_id INTEGER NOT NULL, day TEXT NOT NULL, remote_id TEXT NOT NULL, failed_id TEXT NOT NULL,
    training_hash TEXT NOT NULL, PRIMARY KEY(user_id,day,remote_id,failed_id),
    FOREIGN KEY(user_id,day,remote_id,failed_id)
        REFERENCES diary_retry_link(user_id,day,remote_id,failed_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS diary_training_positions(
    user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
    day TEXT NOT NULL, version INTEGER NOT NULL, remote_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL, session INTEGER, movement INTEGER, position INTEGER,
    no_reps INTEGER NOT NULL, no_weight INTEGER NOT NULL, stamp TEXT NOT NULL,
    PRIMARY KEY(user_id,day,remote_id)
);
CREATE TABLE IF NOT EXISTS diary_planned_rest(
    user_id INTEGER NOT NULL, day TEXT NOT NULL, remote_id TEXT NOT NULL,
    seconds INTEGER NOT NULL CHECK(seconds BETWEEN 0 AND 3600),
    PRIMARY KEY(user_id,day,remote_id),
    FOREIGN KEY(user_id,day,remote_id) REFERENCES diary_training_positions(user_id,day,remote_id) ON DELETE CASCADE
);
""" + diary_positions.SCHEMA


def _key(value):
    return isinstance(value, str) and KEY_RE.fullmatch(value)


def _positions(values, records, planning=False):
    """Validate a complete actual-only sequence. Ordinals have meaning within this snapshot only."""
    require(isinstance(values,list) and len(values) <= len(records))
    visible = {k for k,w in records.items() if isinstance(w,dict) and (w.get("completedSets") or w.get("failed"))}
    seen, filled = set(), set()
    records_by_number = list(records)
    entries = []
    for value in values:
        fields(value,("recordNumber","session","movementNumber","setNumber","failedWithoutReps","weightUnknown","planRestSeconds"),
               ("recordNumber",))
        if "planRestSeconds" in value:
            seconds=value["planRestSeconds"]
            require(planning and "session" in value and type(seconds) is int and 0 <= seconds <= 3600)
        number = value["recordNumber"]
        require(type(number) is int and 1 <= number <= len(records_by_number))
        key = records_by_number[number-1]
        require(_key(key) and key in visible and key not in seen)
        seen.add(key)
        entries.append({"id":key,**{k:v for k,v in value.items() if k!="recordNumber"}})
        w = records[key]
        if "failedWithoutReps" in value:
            require(value["failedWithoutReps"] is True and w.get("failed") is True and
                    w["measure"] == "activity" and not w.get("reps") and not w.get("distanceM") and not w.get("seconds"))
        if "weightUnknown" in value:
            require(value["weightUnknown"] is True and value.get("failedWithoutReps") and not w.get("kg"))
        pos = tuple(value.get(k) for k in ("session","movementNumber","setNumber"))
        if value.keys() & {"session","movementNumber","setNumber"}:
            require(w.get("sets") == 1 and all(type(n) is int and 1<=n<=limit
                                              for n,limit in zip(pos,(len(values),40,100))))
            # A failed attempt can precede another attempt in the same slot.
            # Two successful occupants would inflate evidence, so reject both.
            require(pos not in filled)
            if not w.get("failed"):
                filled.add(pos)
    require(seen == visible)
    return entries


def extract(data, day, enabled, *, window=False, sessions=False, planning=False):
    """Consume only the negotiated, owner-scoped automatic download extension."""
    if not enabled:
        return None
    require(isinstance(data, dict) and isinstance(data.get("days"), list) and len(data["days"]) == 1)
    row = data["days"][0]
    require(isinstance(row, dict) and row.get("date") == day and isinstance(row.get("records"),list) and
            len(row["records"]) <= 2000 and all(isinstance(r,dict) for r in row["records"]))
    links, locked = row.pop("retryLinks", None), row.pop("lockedAttempts", None)
    require(isinstance(links, list) and isinstance(locked, list) and len(locked) <= 2000 and
            len(links) <= len(locked) and all(_key(i) for i in locked) and len(set(locked)) == len(locked))
    records = {v["id"]: v["value"] for v in row["records"] if v["kind"] == "work"}
    for key in locked:
        w = records.get(key)
        require(isinstance(w,dict) and w.get("sets") == 1 and (w.get("failed") or w.get("completedSets") == 1))
    seen = set()
    for link in links:
        keys = ("id", "retryOf", "movementNumber", "setNumber", "canRetry")
        fields(link, keys, keys)
        source, failed = link["id"], link["retryOf"]
        require(_key(source) and _key(failed) and failed in locked and failed not in seen and source not in locked and
                type(link["movementNumber"]) is int and 1 <= link["movementNumber"] <= 40 and
                type(link["setNumber"]) is int and 1 <= link["setNumber"] <= 100 and type(link["canRetry"]) is bool)
        seen.add(failed)
        pending, attempt = records.get(source), records[failed]
        require(isinstance(pending,dict) and pending["completedSets"] == 0 and not pending.get("failed") and
                attempt.get("failed") is True and attempt["completedSets"] == 0)
        if link["canRetry"]:
            require(pending["sets"] == 1 and pending["measure"] == "reps" and
                    all(pending.get(k) == attempt.get(k) for k in ("name", "phase", "side", "setRole")) and
                    bool(pending.get("perSide")) == bool(attempt.get("perSide")))
    counts = Counter(v["id"] for v in links)
    require(all(not a["canRetry"] or counts[a["id"]] == 1 for a in links))
    meta = dict(locked=locked, links=links)
    if sessions:
        meta["positions"] = _positions(row.pop("positions",None),records,planning)
        if planning:
            meta["plannedPositions"] = diary_positions.extract(row,records,meta["positions"])
        proof = {x["id"]:x for x in meta["positions"]}
        for x in links:
            require(all(x[k] == proof[x["retryOf"]].get(k) for k in ("movementNumber","setNumber")))
    if links and window and not row.get("hidden"):
        # Wire values may differ from the local exercise projection. Compare
        # the two authorised, complete remote snapshots to each other.
        work = sorted((v["id"],digest(v["value"])) for v in row["records"] if v["kind"] == "work")
        slot = [v["value"] for v in row["records"] if v["kind"] == "slot" and v["id"] == "training"]
        scope = [day,work,slot,sorted(locked),sorted(digest(x) for x in links),meta.get("positions")]
        if planning:
            scope.append(meta["plannedPositions"])
        meta["projection"] = digest(scope)
    return meta


def seal_submitted(db, uid, day, state):
    """A confirmed write closes the local undo window even if read-back is interrupted."""
    for item in state.get("failedRetries", ()):
        key = item["id"]
        db.execute("DELETE FROM diary_retry_link WHERE user_id=? AND day=? AND remote_id=?", (uid,day,key))
        db.execute("INSERT INTO diary_retry_link VALUES(?,?,?,?,?,0,0,0,NULL)",
                   (uid,day,state["version"]+1,key,key))


def remember(db, uid, day, version, state):
    meta = state.get("retryMetadata")
    _remember_positions(db,uid,day,version,state,meta)
    diary_positions.remember(db,uid,day,version,state,meta)
    if meta is None or state.get("partial"):
        seal_submitted(db,uid,day,state)
        return
    db.execute("DELETE FROM diary_retry_link WHERE user_id=? AND day=?", (uid,day))
    done = {v["id"] for v in state.get("failedRetries", ())}
    # A lock has equal IDs and no group reference. It also covers the new
    # actual until the next authorised download supplies the updated links.
    entries = [(uid,day,version,i,i,0,0,0) for i in set(meta["locked"]) | done]
    entries.extend((uid,day,version,x["id"],x["retryOf"],x["movementNumber"],x["setNumber"],int(x["canRetry"]))
                   for x in meta["links"] if x["id"] not in done)
    db.executemany("INSERT INTO diary_retry_link VALUES(?,?,?,?,?,?,?,?,NULL)", entries)
    if meta.get("projection") and not any(
            x["kind"] == "work" or (x["kind"],x["id"]) == ("slot","training") for x in state["pushes"]):
        db.executemany("INSERT INTO diary_retry_review VALUES(?,?,?,?,?)",
                       [(uid,day,x["id"],x["retryOf"],meta["projection"]) for x in meta["links"] if x["canRetry"]])


def _remember_positions(db,uid,day,version,state,meta):
    if not meta or "positions" not in meta:
        return
    db.execute("DELETE FROM diary_training_positions WHERE user_id=? AND day=?",(uid,day))
    if not meta["positions"]:
        return
    # Only stamp the rows acknowledged in this very transaction. A newer
    # local edit, a deleted/reused SQLite row or a pending conflict is not proof.
    submitted={x["id"] for x in state["pushes"] if x["kind"]=="work"}
    checked={rid for kind,_,rid,_,_ in state["bases"] if kind=="work" and rid not in submitted}
    current=dict(db.execute("""
        SELECT b.remote_id,s.version FROM diary_base b
        JOIN diary_identity i ON i.user_id=b.user_id AND i.kind=b.kind AND i.stable_id=b.local_id
        JOIN workouts w ON w.id=CAST(i.local_id AS INTEGER) AND w.user_id=b.user_id AND w.date=b.day
        JOIN workout_stamps s ON s.workout_id=w.id
        WHERE b.user_id=? AND b.day=? AND b.kind='work' AND b.protected=0""",(uid,day)))
    entries,rests=[],[]
    for ordinal,x in enumerate(meta["positions"],1):
        rid=x["id"]
        if rid not in checked or rid not in current:
            continue
        entries.append((uid,day,version,rid,ordinal,x.get("session"),x.get("movementNumber"),x.get("setNumber"),
                        int(bool(x.get("failedWithoutReps"))),int(bool(x.get("weightUnknown"))),current[rid]))
        if "planRestSeconds" in x:
            rests.append((uid,day,rid,x["planRestSeconds"]))
    db.executemany("INSERT INTO diary_training_positions VALUES(?,?,?,?,?,?,?,?,?,?,?)",entries)
    db.executemany("INSERT INTO diary_planned_rest VALUES(?,?,?,?)",rests)
    # A successful retry changes the row's role from prescription to actual.
    # Bind it to its original failed slot while waiting for the next readback.
    for item in state.get("failedRetries",()):
        if item["id"] in current:
            _retry_position(db,uid,day,item["id"],item["retryOf"],current[item["id"]])


def _retry_position(db,uid,day,rid,prior,stamp):
    db.execute("""
        INSERT INTO diary_training_positions
        SELECT user_id,day,version,?,
          (SELECT COALESCE(MAX(ordinal),0)+1 FROM diary_training_positions WHERE user_id=? AND day=?),
          session,movement,position,0,0,?
        FROM diary_training_positions
        WHERE user_id=? AND day=? AND remote_id=? AND session IS NOT NULL""",
        (rid,uid,day,stamp,uid,day,prior))


def annotate_performances(db, uid, rows):
    """History evidence only. Never change editor membership, active set order or stored data."""
    if uid != 2 or not rows:
        return
    selected = {w["id"]:w for w in rows if not w.get("setGroup") and (w.get("completedSets") or w.get("failed"))}
    if not selected:
        return
    for proof in db.execute("""
        SELECT p.*,s.workout_id AS local,r.seconds AS planned_rest FROM diary_training_positions p
        JOIN diary_auto a ON a.user_id=p.user_id AND a.first<=p.day AND instr(a.scopes,'"training"')>0
        JOIN diary_features cap ON cap.user_id=p.user_id AND json_extract(cap.features,'$.trainingSessions')=1
        LEFT JOIN diary_planned_rest r ON r.user_id=p.user_id AND r.day=p.day AND r.remote_id=p.remote_id
          AND json_extract(cap.features,'$.trainingRest')=1
        JOIN diary_head h ON h.user_id=p.user_id AND h.day=p.day AND h.version=p.version
        JOIN diary_base b ON b.user_id=p.user_id AND b.day=p.day AND b.kind='work' AND b.remote_id=p.remote_id
        JOIN diary_identity i ON i.user_id=b.user_id AND i.kind=b.kind AND i.stable_id=b.local_id
        JOIN workout_stamps s ON s.workout_id=CAST(i.local_id AS INTEGER) AND s.version=p.stamp
        WHERE p.user_id=? AND p.day BETWEEN ? AND ? AND b.protected=0
          AND NOT EXISTS(SELECT 1 FROM diary_policy WHERE user_id=p.user_id)""",
          (uid,rows[0]["date"],rows[-1]["date"])):
        row = selected.get(proof["local"])
        if not row or row["date"] != proof["day"]:
            continue
        if proof["session"]:
            row.update(historySession=proof["session"],historyMovement=proof["movement"],
                       historySet=proof["position"],historyOrder=proof["ordinal"])
            if proof["planned_rest"] is not None:
                row["planRestSeconds"]=proof["planned_rest"]
        if proof["no_reps"] and row["failed"]:
            row.update(historyMissingReps=True,historyMissingWeight=bool(proof["no_weight"]))


def _rows(db, uid, day):
    # Never use a SQLite row number alone. A deleted workout's integer ID
    # can subsequently be allocated to a new workout.
    return db.execute("""
      SELECT r.*,w.id AS local,w.data AS data,s.version AS stamp,
             b.fingerprint AS reviewed,p.fingerprint AS reviewed_failure,review.training_hash AS projection,
             f.id AS failed,f.data AS failure,head.version AS current,
             json_extract(cap.features,'$.failedSetRetry') AS supported
        FROM diary_retry_link r
        JOIN diary_auto a ON a.user_id=r.user_id AND a.first<=r.day AND instr(a.scopes,'"training"')>0
        LEFT JOIN diary_retry_review review ON review.user_id=r.user_id AND review.day=r.day
            AND review.remote_id=r.remote_id AND review.failed_id=r.failed_id
        LEFT JOIN diary_features cap ON cap.user_id=r.user_id
        LEFT JOIN diary_head head ON head.user_id=r.user_id AND head.day=r.day
        LEFT JOIN diary_base b ON b.user_id=r.user_id AND b.day=r.day AND b.kind='work' AND b.remote_id=r.remote_id
        LEFT JOIN diary_identity i ON i.user_id=r.user_id AND i.kind='work' AND i.stable_id=b.local_id
        LEFT JOIN workouts w ON w.user_id=r.user_id AND w.date=r.day AND w.id=CAST(i.local_id AS INTEGER)
        LEFT JOIN workout_stamps s ON s.workout_id=w.id
        LEFT JOIN diary_base p ON p.user_id=r.user_id AND p.day=r.day AND p.kind='work' AND p.remote_id=r.failed_id
        LEFT JOIN diary_identity j ON j.user_id=r.user_id AND j.kind='work' AND j.stable_id=p.local_id
        LEFT JOIN workouts f ON f.user_id=r.user_id AND f.date=r.day AND f.id=CAST(j.local_id AS INTEGER)
       WHERE r.user_id=? AND r.day=? ORDER BY r.movement,r.position""", (uid,day)).fetchall()


def _busy(db, uid, day):
    return db.execute("""SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?
                         UNION SELECT 1 FROM diary_policy WHERE user_id=?""", (uid,day,uid)).fetchone()


def _fingerprint(data):
    if not data:
        return None
    row = json.loads(data)
    if row.get("videoTiming"):
        return None  # This grant does not include local analysis.
    row.setdefault("completedSets",row["sets"] if row["done"] else 0)
    return digest(work_wire(row,False))


def retry_choices(db, uid, day):
    if uid != 2:
        return []
    result = []
    for r in _rows(db, uid, day):
        if r["remote_id"] == r["failed_id"] or not r["local"] or r["approved"]:
            continue
        row, failed = json.loads(r["data"]), json.loads(r["failure"]) if r["failure"] else {}
        can = (r["supported"] and r["allowed"] and r["current"] == r["version"] and
               row["sets"] == 1 and not row.get("completedSets") and not row.get("failed") and
               failed.get("failed") and row["exerciseId"] == failed["exerciseId"] and
               _fingerprint(r["data"]) == r["reviewed"] and _fingerprint(r["failure"]) == r["reviewed_failure"] and
               row.get("side") == failed.get("side") and not _busy(db,uid,day))
        result.append(dict(id=r["local"], failedId=r["failed"], movementNumber=r["movement"],
                           setNumber=r["position"], canRetry=bool(can)))
    return result


def _can_undo(db, uid, day, r):
    return bool(r["approved"] and r["approved"] == r["stamp"] and not _busy(db,uid,day))


def retry_feedback(db, uid, day):
    """Focus controls mirror check_retry without exposing remote identifiers."""
    if uid != 2:
        return []
    result = []
    for r in _rows(db,uid,day):
        if r["local"] and (r["remote_id"] == r["failed_id"] or r["approved"]):
            result.append(dict(id=r["local"],canUndo=_can_undo(db,uid,day,r)))
    return result


def check_retry(db, uid, row, action, retry):
    day, ident = row["date"], row["id"]
    related = [r for r in _rows(db,uid,day) if r["local"] == ident] if uid == 2 else []
    if not related:
        require(retry is None, "本组没有已核对的失败记录。")
        return False
    source = related[0]
    if action == "undo" and _can_undo(db,uid,day,source):
        return True
    require(action == "complete" and type(retry) is int and len(related) == 1 and
            any(c["id"] == ident and c["failedId"] == retry and c["canRetry"] for c in retry_choices(db,uid,day)),
            "请从训练专注页确认重试，或在原日记中核对失败组。")
    return True


def mark_intent(db, uid, row, action):
    # Bind confirmation to the exact post-write revision, not a later edit.
    target, = [r for r in _rows(db,uid,row["date"]) if r["local"] == row["id"]]
    if action == "complete":
        _retry_position(db,uid,row["date"],target["remote_id"],target["failed_id"],target["stamp"])
    else:
        db.execute("DELETE FROM diary_training_positions WHERE user_id=? AND day=? AND remote_id=?",
                   (uid,row["date"],target["remote_id"]))
    db.execute("""UPDATE diary_retry_link SET approved=?
                  WHERE user_id=? AND day=? AND remote_id=? AND failed_id=?""",
               (target["stamp"] if action == "complete" else None, uid, row["date"],
                target["remote_id"], target["failed_id"]))


def _matches(r, version, meta):
    # An unrelated meal may advance the day. Only carry the intent forward if
    # both authorised projections cover the entire training and time window.
    unchanged = (r["version"] == version or
                 r["version"] < version and r["projection"] and r["projection"] == meta.get("projection"))
    return (r["allowed"] and r["approved"] and r["approved"] == r["stamp"] and
            r["failed"] and r["version"] == r["current"] and unchanged and r["supported"] and
            _fingerprint(r["failure"]) == r["reviewed_failure"])


def prepare(db, uid, plan, meta):
    """Fail closed only for the affected training day, leaving meals independent."""
    related = _rows(db, uid, plan["date"])
    if meta is None:
        return not related
    plan["retryMetadata"] = meta
    if not related and not meta["links"] and not meta["locked"]:
        return True
    incoming = {x["id"]: x for x in meta["links"] if x["canRetry"]}
    protected = set(meta["locked"]) | {x["id"] for x in meta["links"]}
    protected.update(r["remote_id"] for r in related)
    completed = []
    for pair in plan["pairs"]:
        key = pair["remoteId"]
        if pair["kind"] != "work" or key not in protected:
            continue
        action = pair["action"]
        if "group" in pair:
            return False
        if action in ("pull","same") or action == "delete" and pair["cloud"] is None:
            continue
        current = incoming.get(key)
        if not current or action != "push" or not pair["local"] or pair["local"]["completedSets"] != 1:
            return False
        candidates = [r for r in related if r["remote_id"] == key and r["failed_id"] == current["retryOf"]]
        if len(candidates) != 1 or not _matches(candidates[0],plan["version"],meta):
            return False
        completed.append(dict(id=key, retryOf=current["retryOf"]))
    if completed:
        if len(completed) > 40:
            return False
        plan["failedRetries"] = completed
    return True


def verify_intents(db, uid, day, state):
    """Check the live owner and exact local post-write stamp just before sending."""
    if "training" not in state["config"]["scopes"]:
        return False
    adjusted = {key for ids in state.get("stepCorrections",()) for key in ids}
    adjusted.update(key for link in state.get("workSplits",()) for key in (link["actual"],link["remainder"]))
    rows = _rows(db, uid, day)
    meta = state.get("retryMetadata",{})
    writable = {r["remote_id"]:(r["failed_id"],_fingerprint(r["data"])) for r in rows if _matches(r,state["version"],meta)}
    approved = {x["id"]:x["retryOf"] for x in meta.get("links",()) if x["canRetry"]}
    changes = {x["id"]:x["value"] for x in state["pushes"] if x["kind"] == "work"}
    seen = set()
    for entry in state["failedRetries"]:
        fields(entry, ("id","retryOf"), ("id","retryOf"))
        key, target = entry["id"], entry["retryOf"]
        if (not _key(key) or not _key(target) or key in seen or key in adjusted or target in adjusted or
                approved.get(key) != target or target in changes or not changes.get(key) or
                writable.get(key) != (target,digest(changes[key])) or
                changes[key]["completedSets"] != 1 or changes[key]["sets"] != 1):
            return False
        seen.add(key)
    return 0 < len(seen) <= 40
