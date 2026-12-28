"""Local optimistic edits for a single day's body and recovery readings."""
from datetime import date
import json
import re

from . import daily_tasks, diary_guard
from .diary_sync import digest
from .formulas import number


class StaleMetric(ValueError):
    def __init__(self, message="这条身体记录已变化，请刷新后核对。"):
        super().__init__(message)


# Bit assignments are persistent. Append fields rather than reordering them.
FIELDS = ("weight", "sleep", "fatigue", "bodyFat", "waist", "soreness", "motivation",
          "pulse", "sleepQuality", "respiratoryRate", "hrv", "steps", "activeEnergy",
          "activeMinutes", "completedWorkouts", "bedtime", "wakeTime")
BITS = {field: 1 << position for position, field in enumerate(FIELDS)}
SLEEP = {"sleep", "bedtime", "wakeTime"}
MAX_HISTORY = 32
TOKEN = re.compile("[0-9a-f]{32}")
REQUEST = re.compile("[a-zA-Z0-9_-]{8,80}")

# Keep only random handles and the names (bit mask) of fields changed, never a
# second copy of measurements. This also detects A -> B -> A across two forms.
_difference = " |\n".join(
    f"(CASE WHEN json_extract(OLD.data,'$.{field}') IS NOT json_extract(NEW.data,'$.{field}') "
    f"THEN {bit} ELSE 0 END)" for field, bit in BITS.items())
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS metric_revisions(
    seq INTEGER PRIMARY KEY, metric_id INTEGER NOT NULL REFERENCES body_metrics(id) ON DELETE CASCADE,
    identity TEXT NOT NULL, version TEXT NOT NULL UNIQUE, changed INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_metric_versions ON metric_revisions(metric_id,seq);
CREATE TABLE IF NOT EXISTS metric_requests(
    user_id INTEGER NOT NULL REFERENCES users(id), request_hash TEXT NOT NULL, signature TEXT NOT NULL,
    metric_id INTEGER NOT NULL, version TEXT, merged INTEGER NOT NULL, PRIMARY KEY(user_id,request_hash)
);
CREATE TABLE IF NOT EXISTS metric_guarded_ids(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, metric_id INTEGER NOT NULL,
    PRIMARY KEY(user_id,metric_id)
);
CREATE TRIGGER IF NOT EXISTS metric_guard_deleted AFTER DELETE ON body_metrics BEGIN
    INSERT OR IGNORE INTO metric_guarded_ids VALUES(OLD.user_id, OLD.id);
END;
INSERT INTO metric_revisions(metric_id,identity,version,changed)
    SELECT id,lower(hex(randomblob(16))),lower(hex(randomblob(16))),0 FROM body_metrics
    WHERE NOT EXISTS (SELECT 1 FROM metric_revisions WHERE metric_id=body_metrics.id);
CREATE TRIGGER IF NOT EXISTS metric_revisions_limit AFTER INSERT ON metric_revisions BEGIN
    DELETE FROM metric_revisions WHERE metric_id=NEW.metric_id AND seq<=(
        SELECT seq FROM metric_revisions WHERE metric_id=NEW.metric_id ORDER BY seq DESC LIMIT 1 OFFSET {MAX_HISTORY}
    );
END;
CREATE TRIGGER IF NOT EXISTS metric_insert AFTER INSERT ON body_metrics BEGIN
    INSERT INTO metric_revisions(metric_id,identity,version,changed)
    VALUES(NEW.id,lower(hex(randomblob(16))),lower(hex(randomblob(16))),0);
END;
CREATE TRIGGER IF NOT EXISTS metric_update AFTER UPDATE ON body_metrics BEGIN
    INSERT INTO metric_revisions(metric_id,identity,version,changed)
    VALUES(NEW.id,CASE WHEN NEW.date=OLD.date AND NEW.user_id=OLD.user_id
        THEN (SELECT identity FROM metric_revisions WHERE metric_id=OLD.id ORDER BY seq DESC LIMIT 1)
        ELSE lower(hex(randomblob(16))) END,lower(hex(randomblob(16))),{_difference});
END;
"""

# An updated source can represent a new measurement even if the value did
# not change. During a cascading delete the parent no longer exists.
for _action, _refs in (("INSERT", ("NEW",)), ("DELETE", ("OLD",)), ("UPDATE", ("OLD", "NEW"))):
    SCHEMA += f"CREATE TRIGGER IF NOT EXISTS metric_device_{_action} AFTER {_action} ON device_readings BEGIN\n"
    for _ref in _refs:
        _mask = " ".join(f"WHEN '{field}' THEN {bit}" for field, bit in BITS.items())
        SCHEMA += f"""
        INSERT INTO metric_revisions(metric_id,identity,version,changed)
        SELECT m.id,v.identity,lower(hex(randomblob(16))),CASE {_ref}.field {_mask} ELSE -1 END
        FROM body_metrics m JOIN metric_revisions v ON v.metric_id=m.id
        WHERE m.id={_ref}.metric_id AND m.user_id={_ref}.user_id ORDER BY v.seq DESC LIMIT 1;
        """
    SCHEMA += "END;\n"


_READ = """SELECT m.id,m.date,m.data,v.identity,v.version FROM body_metrics m
    JOIN metric_revisions v ON v.seq=(SELECT MAX(seq) FROM metric_revisions WHERE metric_id=m.id)
    WHERE m.user_id=?"""


def decorate(db, uid, rows):
    """Return independent browser rows. Call in the same read transaction as state."""
    if not rows:
        return []
    dates = [row["date"] for row in rows]
    current = {r["id"]: r for r in db.execute(_READ + " AND m.date BETWEEN ? AND ?",
                                             (uid, min(dates), max(dates)))}
    result = []
    for row in rows:
        live = current.get(row["id"])
        if not live or live["date"] != row["date"]:
            raise StaleMetric()
        values = json.loads(live["data"])
        if any(row.get(field) != values.get(field) for field in FIELDS):
            raise StaleMetric()
        result.append(dict(row, metricIdentity=live["identity"], metricVersion=live["version"]))
    return result


def _value(field, value, *, original=False):
    from .store import METRIC_NUMS, day
    if field == "date":
        return day(value)
    if value is None:
        return None
    if field in ("bedtime", "wakeTime"):
        daily_tasks.minutes(value)
        return value
    if type(value) not in (int, float):
        raise ValueError("身体指标需要填写数字。")
    checked = number(value, *METRIC_NUMS[field])
    return value if original else checked


def _parse(method, rec, data):
    from .store import day
    if method not in ("POST", "PUT", "DELETE") or not isinstance(data, dict):
        raise ValueError("请重新打开身体记录。")
    if (method == "POST" and rec is not None or
            method != "POST" and (type(rec) is not int or not 0 < rec < 2**63)):
        raise ValueError("身体记录编号无效。")
    selected = day(data.get("date"))
    allowed = {"date", "requestId", "journalVersion"}
    if method != "POST":
        allowed.update(("metricIdentity", "metricVersion"))
        for key in ("metricIdentity", "metricVersion"):
            if not isinstance(data.get(key), str) or not TOKEN.fullmatch(data[key]):
                raise StaleMetric()
    if method != "DELETE":
        allowed.update(("before", "changes"))
    if (set(data) - allowed or "requestId" in data and
            (not isinstance(data["requestId"], str) or not REQUEST.fullmatch(data["requestId"]))):
        raise ValueError("身体记录的请求无效，请重新打开。")
    if method == "DELETE":
        return selected, {}, {}
    changes, before = data.get("changes"), data.get("before", {})
    if (not isinstance(changes, dict) or not changes or not isinstance(before, dict)
            or set(changes) - BITS.keys() - ({"date"} if method == "PUT" else set())):
        raise ValueError("请只提交需要修改的身体指标。")
    if method == "POST":
        if before or None in changes.values():
            raise ValueError("新增时请只填写有数值的身体指标。")
    else:
        needed = set(changes)
        if needed & SLEEP:
            needed.update(SLEEP)
        if set(before) != needed:
            raise StaleMetric("缺少编辑前的记录，请刷新后重新填写。")
    changes = {k: _value(k, v, original=k in before and before[k] == v) for k, v in changes.items()}
    before = {k: _value(k, v, original=True) for k, v in before.items()}
    if changes.get("date", selected) > date.today().isoformat():
        raise ValueError("身体记录不能保存到未来。")
    return selected, changes, before


def _allow_move(db, uid, rec, old, new):
    if diary_guard.changing(db, uid):
        raise StaleMetric("同步范围正在调整，请稍后核对再修改日期。")
    if db.execute("""SELECT 1 FROM device_readings WHERE user_id=? AND metric_id=?
                     UNION ALL SELECT 1 FROM device_receipts WHERE user_id=? AND metric_id=?""",
                  (uid, rec, uid, rec)).fetchone():
        raise StaleMetric("这一天包含设备记录，请在原日期核对。")
    if db.execute("SELECT 1 FROM body_metrics WHERE user_id=? AND date=?", (uid, new)).fetchone():
        raise StaleMetric("目标日期已有身体记录，请分别核对两天的数据。")
    for table in ("diary_auto", "diary_policy"):
        if db.execute(f"""SELECT 1 FROM {table} WHERE user_id=? AND first<=?
                           AND instr(scopes,'"recovery"')>0""", (uid, max(old, new))).fetchone():
            raise StaleMetric("日期在日记同步范围内，请分别核对两天的数据。")
    for table, constraint in (("diary_base", " AND kind='metric'"), ("diary_outbox", ""), ("diary_decision", "")):
        if db.execute(f"SELECT 1 FROM {table} WHERE user_id=? AND day IN (?,?){constraint}",
                      (uid, old, new)).fetchone():
            raise StaleMetric("记录涉及日记同步，请在原日期核对。")


def _check_version(db, row, data, before, strict):
    if (not row or row["date"] != data["date"] or row["identity"] != data["metricIdentity"]):
        raise StaleMetric()
    if row["version"] == data["metricVersion"]:
        return False
    if strict:
        raise StaleMetric()
    base = db.execute("SELECT seq FROM metric_revisions WHERE metric_id=? AND identity=? AND version=?",
                      (row["id"], row["identity"], data["metricVersion"])).fetchone()
    if not base:
        raise StaleMetric()
    mask = sum(BITS[field] for field in before)
    if db.execute("SELECT 1 FROM metric_revisions WHERE metric_id=? AND seq>? AND (changed & ?)<>0",
                  (row["id"], base[0], mask)).fetchone():
        raise StaleMetric("同一项身体记录已有更改，请刷新后核对。")
    return True


def _apply(store, db, uid, method, rec, data, selected, changes, before):
    merged = False
    if method == "POST":
        row = db.execute(_READ + " AND m.date=?", (uid, selected)).fetchone()
        if not row:
            # A missing revision must never trigger the legacy upsert path.
            if db.execute("SELECT 1 FROM body_metrics WHERE user_id=? AND date=?", (uid, selected)).fetchone():
                raise StaleMetric()
            obj = store.write(db, uid, "metrics", "POST", None, dict(changes, date=selected))
            return obj["id"], False, False
        rec = row["id"]
        merged = True
    else:
        row = db.execute(_READ + " AND m.id=?", (uid, rec)).fetchone()
        merged = _check_version(db, row, data, before, method == "DELETE" or "date" in changes)
        if method == "DELETE":
            store.write(db, uid, "metrics", "DELETE", rec, {})
            return rec, False, False
    values = json.loads(row["data"])
    current = dict(values, date=row["date"])
    if any(current.get(k) != v for k, v in before.items()):
        raise StaleMetric()
    delta = {k: v for k, v in changes.items() if current.get(k) != v}
    if method == "POST" and any(current.get(k) is not None for k in delta):
        raise StaleMetric("这一天已有相同项目的记录，请打开原记录编辑。")
    if method == "POST" and SLEEP.intersection(delta) and any(current.get(k) is not None for k in SLEEP):
        raise StaleMetric("这一天已有睡眠记录，请打开原记录核对后补充。")
    if not delta:
        return rec, False, True
    if "date" in delta:
        _allow_move(db, uid, rec, selected, delta["date"])
    elif values.get("date") != selected:
        # Legacy clients did not always include date inside the JSON object.
        delta["date"] = selected
    store.write(db, uid, "metrics", "PUT", rec, delta)
    return rec, merged, False


def change(store, db, uid, method, rec, data):
    """Execute inside the caller's write transaction, including the retry receipt."""
    if type(uid) is not int or not 0 < uid < 2**63 or not db.execute(
            "SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
        raise ValueError("请重新选择档案。")
    selected, changes, before = _parse(method, rec, data)
    key = data.get("requestId")
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if not diary_guard.current(db, uid, data):
        raise StaleMetric("日记授权已变化，请刷新后核对。")
    if key:
        request_hash = digest([uid, key])
        parts = [uid, key, method, rec, selected, data.get("changes"), before,
                 data.get("metricVersion"), data.get("metricIdentity")]
        if stamp := diary_guard.stamp(db, uid):
            parts.append(stamp)
        signature = digest(parts)
        receipt = db.execute("SELECT * FROM metric_requests WHERE user_id=? AND request_hash=?",
                             (uid, request_hash)).fetchone()
        if receipt:
            live = db.execute(_READ + " AND m.id=?", (uid, receipt["metric_id"])).fetchone()
            if receipt["signature"] != signature or receipt["version"] != (live["version"] if live else None):
                raise StaleMetric()
            return dict(ok=True, id=receipt["metric_id"], merged=bool(receipt["merged"]), repeated=True)
    db.execute("SAVEPOINT metric_edit")
    try:
        rid, merged, repeated = _apply(store, db, uid, method, rec, data, selected, changes, before)
        db.execute("INSERT OR IGNORE INTO metric_guarded_ids VALUES(?,?)", (uid, rid))
        if key:
            live = db.execute(_READ + " AND m.id=?", (uid, rid)).fetchone()
            if (live is None) != (method == "DELETE"):
                raise StaleMetric()
            db.execute("INSERT INTO metric_requests VALUES(?,?,?,?,?,?)",
                       (uid, request_hash, signature, rid, live["version"] if live else None, merged))
        return dict(ok=True, id=rid, merged=merged, repeated=repeated)
    except Exception:
        db.execute("ROLLBACK TO metric_edit")
        raise
    finally:
        db.execute("RELEASE metric_edit")


def legacy(store, db, uid, method, rec, data):
    """Allow old local clients to fill gaps, never to bypass version checks."""
    from .store import Missing, day, prepare_metric
    if (type(uid) is not int or not 0 < uid < 2**63 or not isinstance(data, dict)
            or method not in ("POST", "PUT", "DELETE") or data.keys() - BITS.keys() - {"date"}
            or method == "POST" and rec is not None
            or method != "POST" and (type(rec) is not int or not 0 < rec < 2**63)
            or method == "DELETE" and data):
        raise ValueError("请重新打开身体记录。")
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if method == "POST":
        selected = day(data.get("date", date.today().isoformat()))
        if selected > date.today().isoformat():
            raise ValueError("身体记录不能保存到未来。")
        row = db.execute("SELECT * FROM body_metrics WHERE user_id=? AND date=?", (uid, selected)).fetchone()
    else:
        row = db.execute("SELECT * FROM body_metrics WHERE user_id=? AND id=?", (uid, rec)).fetchone()
        if not row:
            raise Missing("未找到这条记录。")
    if diary_guard.stamp(db, uid):
        raise StaleMetric("请刷新后在新版身体记录中核对。")
    if row:
        rid = row["id"]
        if db.execute("""SELECT 1 FROM metric_guarded_ids WHERE user_id=:uid AND metric_id=:rid
            UNION ALL SELECT 1 FROM metric_requests WHERE user_id=:uid AND metric_id=:rid
            UNION ALL SELECT 1 FROM edits WHERE user_id=:uid AND object_id=:rid AND kind='metrics' AND action='delete'
            UNION ALL SELECT 1 FROM device_readings WHERE user_id=:uid AND metric_id=:rid
            UNION ALL SELECT 1 FROM device_receipts WHERE user_id=:uid AND metric_id=:rid
            UNION ALL SELECT 1 FROM diary_base WHERE user_id=:uid AND day=:day AND kind='metric'
            UNION ALL SELECT 1 FROM diary_outbox WHERE user_id=:uid AND day=:day
            UNION ALL SELECT 1 FROM diary_decision WHERE user_id=:uid AND day=:day LIMIT 1""",
                      {"uid": uid, "rid": rid, "day": row["date"]}).fetchone():
            raise StaleMetric()
        if method == "POST":
            old = json.loads(row["data"])
            values = prepare_metric(data, old)
            delta = {k for k in data if k in BITS and old.get(k) != values.get(k)}
            if (any(old.get(k) is not None for k in delta)
                    or SLEEP & delta and any(old.get(k) is not None for k in SLEEP)):
                raise StaleMetric("这一天已有相同项目的记录，请打开原记录编辑。")
            if not delta:
                return dict(ok=True, id=rid)
        elif method == "PUT":
            target = day(data.get("date", row["date"]))
            if target != row["date"]:
                if target > date.today().isoformat():
                    raise ValueError("身体记录不能保存到未来。")
                _allow_move(db, uid, rec, row["date"], target)
            data = dict(data, date=target)
    return store.write(db, uid, "metrics", method, rec, data)
