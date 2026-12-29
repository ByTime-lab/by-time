"""Local wall-clock reminders. No network, OS jobs, or user data in notification text.

Call mutations from a transaction (BEGIN IMMEDIATE in both HTTP and tray owners).
The channel claims before presentation and reports its own result afterwards.
An absent receipt is deliberately not retried: the user may already have been alerted.
"""
from datetime import date, datetime, timedelta, timezone
import json
from uuid import uuid4
from threading import Lock
from time import monotonic

from . import daily_tasks, schedule, diary_guard
from .device_data import digest


TYPES = {
    'training': ('notifyTraining', 15, '训练准备'),
    'bed': ('notifyBed', 30, '睡前准备'),
    'recovery': ('notifyRecovery', 0, '晨间恢复还没记录'),
    **{k: ('notifyMeal', 0, daily_tasks.SLOTS[k][0] + '还没记录') for k in daily_tasks.MEALS},
}
GRACE = timedelta(minutes=10)
ACK_WINDOW = timedelta(seconds=90)
RETRY = (timedelta(seconds=30), timedelta(minutes=2))

# Keep the existing five-column state table upgrade-safe. Receipt metadata does
# not contain goals, readings, meals, exercise names or response/error bodies.
SCHEMA = """
CREATE TABLE IF NOT EXISTS reminder_state(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    fire_at TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY(user_id,date,task));
CREATE TABLE IF NOT EXISTS reminder_delivery(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    start_at TEXT NOT NULL, superseded INTEGER NOT NULL DEFAULT 0, version TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, channel TEXT, claim_id TEXT, claimed_at TEXT,
    retry_at TEXT, PRIMARY KEY(user_id,date,task));
CREATE TABLE IF NOT EXISTS reminder_attempt_guard(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    version TEXT NOT NULL, revision TEXT NOT NULL, PRIMARY KEY(user_id,date,task));
CREATE TABLE IF NOT EXISTS reminder_snooze_guard(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    version TEXT NOT NULL, task_revision TEXT NOT NULL, PRIMARY KEY(user_id,date,task));
CREATE TABLE IF NOT EXISTS reminder_last_receipt(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    start_at TEXT NOT NULL, fire_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
    channel TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('accepted','failed')),
    PRIMARY KEY(user_id,date,task));
CREATE TABLE IF NOT EXISTS reminder_quiet_days(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL,
    PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS reminder_controls(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL,
    setting TEXT NOT NULL, revision TEXT NOT NULL, PRIMARY KEY(user_id,date,setting));
CREATE TABLE IF NOT EXISTS busy_revisions(
    busy_id INTEGER PRIMARY KEY REFERENCES busy_spans(id) ON DELETE CASCADE, revision TEXT NOT NULL);
INSERT INTO busy_revisions
    SELECT id,lower(hex(randomblob(16))) FROM busy_spans b
    WHERE NOT EXISTS (SELECT 1 FROM busy_revisions WHERE busy_id=b.id);
CREATE TRIGGER IF NOT EXISTS busy_revision_add AFTER INSERT ON busy_spans BEGIN
    INSERT OR REPLACE INTO busy_revisions VALUES(NEW.id,lower(hex(randomblob(16))));
END;
CREATE TRIGGER IF NOT EXISTS busy_revision_edit AFTER UPDATE ON busy_spans
WHEN OLD.start!=NEW.start OR OLD.end!=NEW.end OR OLD.user_id!=NEW.user_id OR OLD.origin!=NEW.origin BEGIN
    UPDATE busy_revisions SET revision=lower(hex(randomblob(16))) WHERE busy_id=NEW.id;
END;
"""

# 'schedules' uses INSERT OR REPLACE, so compare to the old row *before*
# replacement. Reapplying identical preferences must not invalidate a claim.
for _op in ('INSERT', 'UPDATE'):
    SCHEMA += f'CREATE TRIGGER IF NOT EXISTS reminder_preference_{_op} BEFORE {_op} ON schedules BEGIN\n'
    for _setting, _value in schedule.DEFAULT.items():
        if _setting in ('duration','end'):
            continue
        _target = 'daily_task_revisions' if _setting in daily_tasks.SLOTS else 'reminder_controls'
        _fallback = f"'{_value}'" if isinstance(_value, str) else '0'
        SCHEMA += f"""
        INSERT INTO {_target}
        SELECT NEW.user_id,'','{_setting}',lower(hex(randomblob(16)))
        WHERE COALESCE(json_extract(NEW.settings,'$.{_setting}'),{_fallback}) IS NOT
            COALESCE((SELECT json_extract(settings,'$.{_setting}') FROM schedules
                      WHERE user_id=NEW.user_id),{_fallback})
        ON CONFLICT DO UPDATE SET revision=excluded.revision;
        """
    SCHEMA += 'END;\n'

for _op, _ref in [('INSERT','NEW'), ('DELETE','OLD')]:
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS reminder_mute_{_op} AFTER {_op} ON reminder_quiet_days BEGIN
        INSERT INTO reminder_controls VALUES({_ref}.user_id,{_ref}.date,'mute',lower(hex(randomblob(16))))
        ON CONFLICT DO UPDATE SET revision=excluded.revision;
    END;
    """

# A fresh course created after the *last* plan row was moved or deleted
# cannot inherit the old course's snooze or delivery. Edits to one exercise
# in a continuing course still do not resend the alert.
for _op, _when in [('DELETE',''), ('UPDATE','WHEN OLD.date!=NEW.date OR OLD.user_id!=NEW.user_id')]:
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS reminder_course_{_op} AFTER {_op} ON workouts {_when}
    BEGIN
        UPDATE reminder_delivery SET superseded=superseded+1
        WHERE user_id=OLD.user_id AND date=OLD.date AND task='training'
        AND NOT EXISTS (SELECT 1 FROM workouts w WHERE w.user_id=OLD.user_id AND w.date=OLD.date);
    END;
    """
_DEFAULT = "CASE task " + ' '.join(
    f"WHEN '{key}' THEN '{schedule.DEFAULT[key]}'" for key in TYPES) + ' END'
_BASE_CLOCK = f"COALESCE((SELECT json_extract(s.settings,'$.'||task) FROM schedules s " \
              f"WHERE s.user_id=reminder_delivery.user_id),{_DEFAULT})"
_CLOCK = f"""COALESCE((SELECT json_extract(p.data,'$.start') FROM planned_meals p
    WHERE p.user_id=reminder_delivery.user_id AND p.date=reminder_delivery.date
    AND p.slot=reminder_delivery.task),{_BASE_CLOCK})"""

# Slot changes include downloaded updates and remote deletes. Invalidate a
# snooze even if the clock is moved away and back before the next polling tick.
for _action, _row in [('INSERT', 'NEW'), ('UPDATE OF clock', 'NEW'), ('DELETE', 'OLD')]:
    _effective = _CLOCK if _action == 'DELETE' else f"COALESCE(NEW.clock,{_CLOCK})"
    _changed = 'WHEN OLD.clock IS NOT NEW.clock' if _action.startswith('UPDATE') else ''
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS reminder_slot_{_action.split()[0]}
    AFTER {_action} ON daily_tasks {_changed}
    BEGIN
        UPDATE reminder_delivery SET superseded=superseded+1
        WHERE user_id={_row}.user_id AND date={_row}.date AND task={_row}.task
        AND start_at != date||'T'||{_effective};
    END;
    """

for _action, _row in [('INSERT', 'NEW'), ('UPDATE OF data', 'NEW'), ('DELETE', 'OLD')]:
    _effective = _BASE_CLOCK if _action == 'DELETE' else f"COALESCE(json_extract(NEW.data,'$.start'),{_BASE_CLOCK})"
    _changed = "WHEN json_extract(OLD.data,'$.start') IS NOT json_extract(NEW.data,'$.start')" \
               if _action.startswith('UPDATE') else ''
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS reminder_meal_{_action.split()[0]}
    AFTER {_action} ON planned_meals {_changed}
    BEGIN
        UPDATE reminder_delivery SET superseded=superseded+1
        WHERE user_id={_row}.user_id AND date={_row}.date AND task={_row}.slot
        AND NOT EXISTS (SELECT 1 FROM daily_tasks d WHERE d.user_id={_row}.user_id
             AND d.date={_row}.date AND d.task={_row}.slot AND d.clock IS NOT NULL)
        AND start_at != date||'T'||{_effective};
    END;
    """

_LEAD = "CASE task " + " ".join(
    f"WHEN '{key}' THEN '-{lead} minutes'" for key, (_, lead, _) in TYPES.items()) + " END"
# Older versions did not save the original clock. Bind those rows once to
# the current effective clock. Never replay an old, possibly displayed alert.
SCHEMA += f"""
INSERT OR IGNORE INTO reminder_delivery(user_id,date,task,start_at,version)
    SELECT r.user_id,r.date,r.task,r.date||'T'||COALESCE(
        (SELECT clock FROM daily_tasks d WHERE (d.user_id,d.date,d.task)=(r.user_id,r.date,r.task)),
        (SELECT json_extract(data,'$.start') FROM planned_meals p WHERE
         (p.user_id,p.date,p.slot)=(r.user_id,r.date,r.task)),
        (SELECT json_extract(settings,'$.'||r.task) FROM schedules s WHERE s.user_id=r.user_id),
        {_DEFAULT}),'legacy'
    FROM reminder_state r
    WHERE NOT EXISTS (SELECT 1 FROM reminder_delivery m
        WHERE (m.user_id,m.date,m.task)=(r.user_id,r.date,r.task));

-- A restored alert follows the current start. A snooze earlier than the
-- earliest possible due time cannot belong to the current slot. Keep valid
-- later times, cancellation, and all potentially delivered receipts intact.
UPDATE reminder_delivery SET superseded=1 WHERE version='legacy' AND superseded=0
  AND EXISTS (SELECT 1 FROM reminder_state r
      WHERE (r.user_id,r.date,r.task)=(reminder_delivery.user_id,reminder_delivery.date,reminder_delivery.task)
        AND (r.status='scheduled' OR (r.status='later' AND
             datetime(r.fire_at)<datetime(reminder_delivery.start_at,{_LEAD}))));
"""


def _local(now):
    # Tasks use the device's wall clock. The slot identity is the local
    # service day, so DST folds and changing offsets do not repeat a claim.
    return (now or datetime.now()).replace(tzinfo=None)


def _clock(at):
    return at.isoformat(timespec='seconds' if at.second else 'minutes')


# Notifications are dispatched by the local app process. Its HTTP threads
# and tray share a short-lived lease, never an account or the raw claim id.
# A restart loses only unacknowledged leases: uncertain delivery is final.
_leases = {}
_lease_lock = Lock()


def _offset(instant):
    return instant.utcoffset() if instant.tzinfo else instant.astimezone().utcoffset()


def _begin_lease(version, instant):
    with _lease_lock:
        now = monotonic()
        for key in [key for key, (end, _) in _leases.items() if end <= now]:
            _leases.pop(key, None)
        _leases[version] = (now + ACK_WINDOW.total_seconds(), _offset(instant))


def _display_status(status, claimed, now, version, offset):
    if status == 'claimed' and claimed:
        elapsed = now - datetime.fromisoformat(claimed)
        with _lease_lock:
            lease = _leases.get(version)
            if lease and elapsed < ACK_WINDOW and monotonic() < lease[0] and lease[1] == offset:
                if elapsed >= timedelta():
                    return status
            else:
                _leases.pop(version, None)
    return 'unknown' if status in ('sent', 'claimed') else status


def quiet(plan, now):
    a, b = map(daily_tasks.minutes, (plan['quietFrom'], plan['quietTo']))
    t = now.hour * 60 + now.minute
    return a <= t < b if a <= b else t >= a or t < b


def muted(db, uid, day):
    return bool(db.execute('SELECT 1 FROM reminder_quiet_days WHERE user_id=? AND date=?',
                           (uid, day)).fetchone())


def mute_revision(db, uid, day):
    row = db.execute("SELECT revision FROM reminder_controls WHERE user_id=? AND date=? AND setting='mute'",
                     (uid, day)).fetchone()
    return digest([uid, day, muted(db, uid, day), row[0] if row else None, diary_guard.stamp(db,uid)])


def _occurrence(db, uid, day, key, at):
    # A grant change invalidates delivery rights but does not create another
    # workout. Only a real edit to this task or a different due time can do so.
    mark = db.execute("SELECT revision FROM daily_task_revisions WHERE user_id=? AND date=? AND task=?",
                      (uid, day, key)).fetchone()
    return digest(['local', uid, day, key, mark[0] if mark else None, at])


def mute(db, uid, data, now=None):
    instant = now or datetime.now()
    local = _local(instant)
    day = local.date().isoformat()
    if data.get('date') != day or type(data.get('muted')) is not bool:
        raise ValueError('请重新核对今天的静音设置。')
    if data['muted']:
        db.execute('INSERT OR IGNORE INTO reminder_quiet_days VALUES(?,?)', (uid, day))
    elif db.execute('DELETE FROM reminder_quiet_days WHERE user_id=? AND date=?', (uid, day)).rowcount:
        # A manual resume is not a request for the last ten minutes of alerts.
        # Capture the exact post-mute revisions, even after a suspended desktop
        # missed every poll. A later edit or new task at the same time is valid.
        missed = [(uid, e['date'], 'silenced:'+e['task'],
                   _occurrence(db, uid, e['date'], e['task'], e['at']))
                  for e in events(None, db, uid, instant)
                  if e['status'] in ('scheduled', 'later') and datetime.fromisoformat(e['at']) <= local]
        db.executemany('INSERT OR REPLACE INTO reminder_controls VALUES(?,?,?,?)', missed)
    return {'ok': True, 'muted': data['muted']}


def _event(db, uid, task, day, plan, row, now, quiet_days, controls, offset):
    key = task['key']
    flag, lead, label = TYPES[key]
    if (task.get('timeHeld') or not plan[flag] or task['actual'] or task['status'] != 'planned'
            or task['mealStatus'] in ('done', 'skipped')):
        return None
    start = day + 'T' + task['time']
    scheduled = datetime.fromisoformat(start) - timedelta(minutes=lead)
    due = scheduled
    status, attempts, channel, retry = 'scheduled', 0, None, None
    if row:
        # Cancelling one service day's alert survives edits to the task.
        if start == row['start_at'] and not row['superseded']:
            status = _display_status(row['status'], row['claimed_at'], now, row['version'], offset)
            if status == 'later' and row['snooze_revision'] and row['snooze_revision'] != task['revision']:
                return None
            due = datetime.fromisoformat(row['fire_at'])
            attempts, channel, retry = row['attempts'], row['channel'], row['retry_at']
        elif row['status'] == 'cancel':
            status = 'cancel'
    if due < now-GRACE or due > now+timedelta(days=1):
        return None
    when = _clock(due)
    silenced = controls.get((day, 'silenced:'+key))
    if silenced and status in ('scheduled', 'later'):
        # Accept a previous build's grant-bound marker until it ages out.
        if (silenced == _occurrence(db, uid, day, key, when)
                or silenced == digest([uid, day, key, task['revision'], when])):
            return None
    revision = digest([uid, day, key, start, when, task['revision'],
                       controls.get(('', flag)), controls.get(('', 'quietFrom')), controls.get(('', 'quietTo')),
                       controls.get((due.date().isoformat(), 'mute')),
                       controls.get(((due+GRACE).date().isoformat(), 'mute')),
                       row['version'] if row else None, row['superseded'] if row else 0])
    silent = (due.date().isoformat() in quiet_days or
              due <= now and now.date().isoformat() in quiet_days)
    if retry:
        retry_time = datetime.fromisoformat(retry)
        if (row['attempt_proof'] != revision or quiet(plan, retry_time) or silent or
                retry_time.date().isoformat() in quiet_days):
            retry = None
    return dict(task=key, date=day, at=when, startAt=start,
                scheduledAt=scheduled.isoformat(timespec='minutes'),
                status=status, quiet=quiet(plan, due), muted=silent,
                attempts=attempts, channel=channel, retryAt=retry, label=label,
                revision=revision, taskRevision=task['revision'])


def _sync_gate(store, db, uid, first, last, now, offset):
    """Read existing local evidence only. No transport, token, diary title or profile data.

    Never use yesterday's connection after a restart, or replay a backlog while
    the next cycle is waiting for its first owner-checked acknowledgement.
    A purely local task should still work without any diary connection.
    """
    grant = db.execute("SELECT first,scopes,checked FROM diary_auto WHERE user_id=? AND first<=?",
                       (uid, last)).fetchone()
    if not grant:
        return lambda day, key, at: False
    start, raw, stamp = grant
    try:
        scopes = json.loads(raw)
        if not isinstance(scopes, list) or not all(isinstance(k, str) for k in scopes):
            raise ValueError
    except (TypeError, ValueError, RecursionError):
        return lambda day, key, at: day >= start
    pending = {r[0] for r in db.execute("""
        SELECT day FROM diary_dirty WHERE user_id=? AND day BETWEEN ? AND ?
        UNION SELECT day FROM diary_outbox WHERE user_id=? AND day BETWEEN ? AND ?
        UNION SELECT day FROM diary_decision WHERE user_id=? AND day BETWEEN ? AND ?""",
        (uid, first, last) * 3)}
    changing = diary_guard.changing(db, uid)
    online = None
    since = None

    def suspended(day, key, at):
        nonlocal online, since
        scope = 'training' if key == 'training' else 'meals' if key in daily_tasks.MEALS else 'recovery'
        if day < start or (scope not in scopes and 'schedule' not in scopes):
            return False
        if day in pending or changing or not stamp:
            return True
        if online is None:
            try:
                # The desktop bridge verifies its window, live grant, sync epoch,
                # last check age, pending edits and unresolved conflicts together.
                current = store.reminder_sync_status()
                online = (current.get('verified') is True and current.get('enabled') is True
                          and current.get('code') == 'on' and current.get('checked') == stamp)
                if online:
                    observed = datetime.fromisoformat(current['checkedSince'])
                    if observed.utcoffset() is None:
                        raise ValueError
                    since = observed.astimezone(timezone.utc).replace(tzinfo=None) + offset
                    online = since <= now
            except Exception:
                online = False
        if not online:
            return True
        # Reuse the next regular read after this occurrence becomes due.
        # Neither a heartbeat nor a check begun before a snooze/new day can
        # say whether another device already recorded this task.
        due = datetime.fromisoformat(at)
        return due <= now and (since < due or since.date()!=now.date())
    return suspended


def events(store, db, uid, now=None):
    instant = now or datetime.now()
    now, offset = _local(instant), _offset(instant)
    plan = schedule.settings(db, uid)
    if not any(plan[k] for k, _, _ in TYPES.values()):
        return []
    first, last = ((now.date()+timedelta(days=i)).isoformat() for i in (-1, 1))
    suspended = _sync_gate(store, db, uid, first, last, now, offset)
    quiet_days = {r[0] for r in db.execute(
        'SELECT date FROM reminder_quiet_days WHERE user_id=? AND date BETWEEN ? AND ?',
        (uid, first, last))}
    controls = {(d, k): v for d, k, v in db.execute(
        "SELECT date,setting,revision FROM reminder_controls WHERE user_id=? AND (date='' OR date BETWEEN ? AND ?)",
        (uid, first, last))}
    history = {(r['date'], r['task']): r for r in db.execute(
        'SELECT r.*,d.*,g.revision AS attempt_proof,s.task_revision AS snooze_revision FROM reminder_state r '
        'JOIN reminder_delivery d USING(user_id,date,task) '
        'LEFT JOIN reminder_attempt_guard g USING(user_id,date,task,version) '
        'LEFT JOIN reminder_snooze_guard s USING(user_id,date,task,version) '
        'WHERE r.user_id=? AND r.date BETWEEN ? AND ?', (uid, first, last))}
    # Timing checks never need recipe text, ingredients, photos or calculations.
    meals = [dict(r) for r in db.execute('SELECT date,name FROM meals '
             'WHERE user_id=? AND date BETWEEN ? AND ?', (uid, first, last))]
    metrics = [dict(r) for r in db.execute(
        "SELECT date,json_extract(data,'$.sleep') AS sleep,json_extract(data,'$.sleepQuality') AS sleepQuality,"
        "json_extract(data,'$.fatigue') AS fatigue,json_extract(data,'$.bedtime') AS bedtime,"
        "json_extract(data,'$.wakeTime') AS wakeTime FROM body_metrics WHERE user_id=? AND date BETWEEN ? AND ?",
        (uid, first, last))] if plan['notifyRecovery'] else []
    rows = [dict(r) for r in db.execute(
        "SELECT id,date,json_extract(data,'$.sets') AS sets,json_extract(data,'$.done') AS done,"
        "json_extract(data,'$.failed') AS failed, coalesce(json_extract(data,'$.completedSets'),"
        "json_extract(data,'$.done')*json_extract(data,'$.sets'),0) AS completedSets "
        "FROM workouts WHERE user_id=? AND date BETWEEN ? AND ?", (uid, first, last))] if plan['notifyTraining'] else []
    result = []
    for day in (first, now.date().isoformat(), last):
        state = dict(today=day, workouts=rows, metrics=metrics, meals=meals)
        agenda = daily_tasks.timeline(db, uid, state, now, plan)
        for task in agenda['items']:
            key = task['key']
            if key not in TYPES or (key == 'training' and (not agenda['total'] or agenda['completed'])):
                continue
            event = _event(db, uid, task, day, plan, history.get((day, key)), now, quiet_days, controls, offset)
            if event:
                if suspended(day, key, event['retryAt'] or event['at']):
                    event.update(syncPending=True, retryAt=None)
                result.append(event)
    return sorted(result, key=lambda row: row['at'])


def history(db, uid, now=None, *, store=None):
    """Report the latest processing state and last confirmed channel result separately."""
    instant = now or datetime.now()
    now, offset = _local(instant), _offset(instant)
    first = (now.date()-timedelta(days=6)).isoformat()
    current = now.isoformat(timespec='seconds')
    rows = db.execute("""
        SELECT r.date, r.task, r.fire_at, r.status, d.claimed_at, d.attempts, d.channel,
               d.superseded, d.retry_at, d.version, a.start_at, a.fire_at, a.recorded_at, a.channel, a.outcome
        FROM reminder_state r JOIN reminder_delivery d USING(user_id,date,task)
        LEFT JOIN reminder_last_receipt a USING(user_id,date,task)
        WHERE r.user_id=? AND r.date>=? AND (r.fire_at<=? OR a.recorded_at<=?)""",
        (uid, first, current, current))
    result = []
    live_retries = None
    for day, task, at, status, claimed, attempts, channel, superseded, retry, version, start, due, recorded, source, outcome in rows:
        if task not in TYPES:
            continue
        proof = None
        if recorded and recorded <= current:
            proof = dict(startAt=start, at=due, receivedAt=recorded, status=outcome, channel=source,
                         delivery='unknown')
        if status in ('scheduled','later') or at > current:
            if not proof:
                continue
            # Snoozing, moving or restoring a reminder must not erase a receipt
            # or offer actions for the old occurrence.
            at, status, channel, attempts, superseded, retry = due, outcome, source, None, True, None
        status = _display_status(status, claimed, now, version, offset)
        if retry:
            if live_retries is None:
                live_retries = {(e['date'], e['task']): e['retryAt']
                                for e in events(store, db, uid, instant) if e['status']=='failed'}
            retry = live_retries.get((day, task))
        result.append(dict(date=day, task=task, at=at, status=status, attempts=attempts,
                           channel=channel, label=daily_tasks.SLOTS[task][0],
                           superseded=bool(superseded), retryAt=retry, receipt=proof))
    return sorted(result, key=lambda row: row['at'], reverse=True)[:42]


def _mark(db, uid, event, status, *, claim_id=None, claimed_at=None, retry=None, version=None):
    key = (uid, event['date'], event['task'])
    version = version or uuid4().hex
    db.execute('INSERT OR REPLACE INTO reminder_state VALUES(?,?,?,?,?)',
               (*key, event['at'], status))
    db.execute('''INSERT OR REPLACE INTO reminder_delivery
        (user_id,date,task,start_at,version,attempts,channel,claim_id,claimed_at,retry_at)
        VALUES(?,?,?,?,?,?,?,?,?,?)''',
        (*key, event['startAt'], version, event['attempts'], event['channel'],
         claim_id, claimed_at, retry))
    if status == 'later':
        db.execute('INSERT OR REPLACE INTO reminder_snooze_guard VALUES(?,?,?,?,?)',
                   (*key, version, event['taskRevision']))
    else:
        db.execute('DELETE FROM reminder_snooze_guard WHERE user_id=? AND date=? AND task=?', key)


def _current(store, db, uid, data, now):
    if not isinstance(data, dict):
        raise ValueError('请核对提醒。')
    event = next((r for r in events(store, db, uid, now)
                  if all(r[k] == data.get(k) for k in ('date', 'task', 'at', 'revision'))), None)
    if event is None:
        raise ValueError('提醒或日程已变化，请重新核对。')
    return event


def _claim_digest(event, nonce):
    if not isinstance(nonce, str) or len(nonce) != 32 or not nonce.isascii():
        raise ValueError('领取已失效，请核对近期提醒。')
    return digest([event['revision'], nonce])


def claim(store, db, uid, now=None, channel='web'):
    instant = now or datetime.now()
    now = _local(instant)
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    if channel not in ('web', 'tray', 'test') or quiet(schedule.settings(db, uid), now) or muted(db, uid, now.date().isoformat()):
        return None
    for event in events(store, db, uid, instant):
        if event.get('syncPending'):
            continue
        due = datetime.fromisoformat(event['at'])
        retry = event['status'] == 'failed' and event['retryAt'] and datetime.fromisoformat(event['retryAt']) <= now
        if (not retry and event['status'] not in ('scheduled', 'later')) or event['quiet'] or event['muted'] or due > now:
            continue
        event.update(channel=channel, attempts=event['attempts']+1)
        claim_id = uuid4().hex
        version = uuid4().hex
        _mark(db, uid, event, 'claimed', claimed_at=now.isoformat(timespec='seconds'), version=version)
        _begin_lease(version, instant)
        claimed = next(r for r in events(store, db, uid, instant)
                       if (r['task'], r['date']) == (event['task'], event['date']))
        # Never accept a previous claim id spliced onto an updated public event.
        db.execute('UPDATE reminder_delivery SET claim_id=? WHERE user_id=? AND date=? AND task=?',
                   (_claim_digest(claimed, claim_id), uid, event['date'], event['task']))
        db.execute('INSERT OR REPLACE INTO reminder_attempt_guard VALUES(?,?,?,?,?)',
                   (uid, event['date'], event['task'], version, claimed['revision']))
        return {**claimed, 'claimId': claim_id}
    return None


def validate(store, db, uid, data, now=None):
    """Recheck revocations, edits and completion between claim and display."""
    instant = now or datetime.now()
    now = _local(instant)
    event = _current(store, db, uid, data, instant)
    row = db.execute('SELECT claim_id FROM reminder_delivery WHERE user_id=? AND date=? AND task=?',
                     (uid, event['date'], event['task'])).fetchone()
    if (not row or not row[0] or row[0] != _claim_digest(event, data.get('claimId'))
            or event.get('syncPending') or event['quiet'] or event['muted'] or datetime.fromisoformat(event['at']) > now
            or quiet(schedule.settings(db, uid), now)
            or muted(db, uid, now.date().isoformat()) or event['status'] != 'claimed'):
        raise ValueError('提醒已变化。')
    return event


def receipt(store, db, uid, data, now=None):
    """Record channel acceptance (never a read receipt) or a definite failure."""
    instant = now or datetime.now()
    now = _local(instant)
    event = _current(store, db, uid, data, instant)
    outcome = data.get('outcome')
    row = db.execute('SELECT claim_id, version, claimed_at FROM reminder_delivery WHERE user_id=? AND date=? AND task=?',
                     (uid, event['date'], event['task'])).fetchone()
    if (outcome not in ('accepted', 'failed') or event['status'] not in ('claimed', outcome)
            or not row or not row[0] or row[0] != _claim_digest(event, data.get('claimId'))):
        raise ValueError('领取已失效，请核对近期提醒。')
    if event['status'] == outcome:
        return event
    if event.get('syncPending') or event['muted'] or event['quiet'] or quiet(schedule.settings(db, uid), now):
        raise ValueError('提醒已变化。')
    retry = None
    if outcome == 'failed' and event['attempts'] <= len(RETRY):
        later = now + RETRY[event['attempts']-1]
        if later <= datetime.fromisoformat(event['at']) + GRACE:
            retry = later.isoformat(timespec='seconds')
    _mark(db, uid, event, outcome, retry=retry, claim_id=row[0], version=row[1], claimed_at=row[2])
    # An acknowledgement is evidence of channel acceptance or failure only.
    # Replaying a receipt returns above and never advances its observed time.
    db.execute('INSERT OR REPLACE INTO reminder_last_receipt VALUES(?,?,?,?,?,?,?,?)',
               (uid, event['date'], event['task'], event['startAt'], event['at'],
                now.isoformat(timespec='seconds'), event['channel'], outcome))
    return next(r for r in events(store, db, uid, instant)
                if (r['task'], r['date']) == (event['task'], event['date']))


def change(store, db, uid, data, now=None):
    instant = now or datetime.now()
    now = _local(instant)
    event = _current(store, db, uid, data, instant)
    action = data.get('action')
    if event.get('syncPending') and action not in ('cancel', 'dismiss'):
        raise ValueError('等待日记同步核对进度，请稍后再操作。')
    if 'claimId' in data:
        row = db.execute('SELECT claim_id FROM reminder_delivery WHERE user_id=? AND date=? AND task=?',
                         (uid, event['date'], event['task'])).fetchone()
        if (not row or row[0] != _claim_digest(event, data['claimId'])
                or event['status'] not in ('claimed', 'accepted') or event['muted']):
            raise ValueError('原提醒已失效，请重新打开日程。')
    if action == 'restore':
        if event['status'] != 'cancel':
            raise ValueError('仅可恢复已取消的提醒。')
        _mark(db, uid, {**event, 'attempts': 0, 'channel': None}, 'scheduled')
    elif action == 'later' and event['status'] != 'cancel':
        later = max(now, datetime.fromisoformat(event['at'])) + timedelta(minutes=10)
        if later.microsecond:
            later = later.replace(microsecond=0)+timedelta(seconds=1)
        if later.date() > date.fromisoformat(event['date']) + timedelta(days=1):
            raise ValueError('提醒最多延至次日。')
        _mark(db, uid, {**event, 'at':_clock(later),
                        'attempts':0, 'channel':None}, action)
    elif action == 'cancel':
        _mark(db, uid, event, action)
    elif action == 'dismiss' and event['status'] in ('accepted', 'unknown', 'claimed'):
        _mark(db, uid, event, 'dismissed')
    elif action == 'skip':
        daily_tasks.update(db, uid, event['date'], dict(task=event['task'], status='skipped',
                                                        revision=event['taskRevision']))
        _mark(db, uid, event, 'cancel')
    else:
        raise ValueError('提醒已变化，请重新打开日程。')
    return {'ok':True}


def _slot_state(db, uid, day, key):
    clocks = schedule.settings(db, uid)
    meals = daily_tasks._meal_tasks(db, uid, day)
    changes = {r[0]: r[1:] for r in db.execute(
        "SELECT task,clock,status FROM daily_tasks WHERE user_id=? AND date=?", (uid,day))}
    revision = daily_tasks._revisions(db,uid,day,changes,clocks,meals)[key]
    start = day+'T'+(changes.get(key,(None,))[0] or meals.get(key,(None,))[0] or clocks[key])
    return start, revision


def _snooze_proof(db, uid, day, key):
    # Changing the course may supersede the delivery row but must not restore
    # it if the user changed the reminder, its controls or its authorization.
    row = db.execute("""SELECT d.version,d.start_at,r.status,r.fire_at FROM reminder_delivery d
        JOIN reminder_state r USING(user_id,date,task)
        WHERE d.user_id=? AND d.date=? AND d.task=?""", (uid,day,key)).fetchone()
    controls = db.execute("""SELECT date,setting,revision FROM reminder_controls WHERE user_id=? AND
        ((date='' AND setting IN (?,'quietFrom','quietTo')) OR
         (setting='mute' AND date BETWEEN date(?,'-1 day') AND date(?,'+1 day')))
        ORDER BY date,setting""", (uid,TYPES[key][0],day,day))
    return digest([uid,day,key,diary_guard.stamp(db,uid),tuple(row) if row else None,[tuple(r) for r in controls]])


def day_undo_markers(db, uid, day, key, *, moved):
    """Opaque evidence for a future snooze. No lease, claim ID or receipt."""
    start, revision = _slot_state(db, uid, day, key)
    at = _clock(datetime.fromisoformat(start) - timedelta(minutes=TYPES[key][1]))
    saved = dict(start=start, at=at, moved=moved)
    delivery = db.execute("""SELECT r.status,r.fire_at,s.task_revision FROM reminder_state r
        JOIN reminder_delivery d USING(user_id,date,task)
        LEFT JOIN reminder_snooze_guard s USING(user_id,date,task,version)
        WHERE r.user_id=? AND r.date=? AND r.task=? AND d.start_at=? AND NOT d.superseded""",
        (uid,day,key,start)).fetchone()
    if delivery and delivery[0]=='later' and delivery[2]==revision:
        saved.update(later=delivery[1], proof=_snooze_proof(db,uid,day,key))
    elif moved and delivery and delivery[0] not in ('scheduled','cancel'):
        saved['silenced'] = True
    silent = db.execute("SELECT revision FROM reminder_controls WHERE user_id=? AND date=? AND setting=?",
                        (uid,day,'silenced:'+key)).fetchone()
    due = saved.get('later',at)
    if silent and silent[0] in (_occurrence(db,uid,day,key,due),digest([uid,day,key,revision,due])):
        saved['silenced'] = True
    return saved


def restore_day_markers(db, uid, day, key, saved, now):
    """Bind only an unchanged, upcoming snooze to the restored local slot.

    Moving away and back invalidates a pending dispatch. Never reopen that
    lease or release an already elapsed alert during undo. A genuine later
    edit has its own task revision and is not blocked by the silence marker.
    """
    start, revision = _slot_state(db, uid, day, key)
    now = _local(now)
    if saved is None:
        # A pre-upgrade receipt proves only the restored slot. No previous
        # lease/snooze is reusable; an elapsed alert may have been delivered.
        due = datetime.fromisoformat(start) - timedelta(minutes=TYPES[key][1])
        saved = dict(start=start, at=_clock(due), moved=True, silenced=due<=now)
    if start != saved['start']:
        return
    due = saved['at']
    if ('later' in saved and datetime.fromisoformat(saved['later']) >= now
            and not saved.get('silenced') and saved['proof'] == _snooze_proof(db,uid,day,key)):
        if saved['moved']:
            _mark(db, uid, dict(date=day,task=key,at=saved['later'],startAt=start,attempts=0,
                                channel=None,taskRevision=revision), 'later')
        else:
            # Shortening a workout does not change the time or the reminder.
            db.execute("UPDATE reminder_snooze_guard SET task_revision=? WHERE user_id=? AND date=? AND task=?",
                       (revision,uid,day,key))
        return
    if saved.get('silenced') or saved['moved'] and ('later' in saved or datetime.fromisoformat(due) < now):
        db.execute("INSERT OR REPLACE INTO reminder_controls VALUES(?,?,?,?)",
                   (uid,day,'silenced:'+key,_occurrence(db,uid,day,key,due)))


def meal_undo_markers(db, uid, day, key):
    """Preserve only a valid snooze or missed-while-muted mark, never a claim."""
    if key not in daily_tasks.MEALS:
        return {}
    old = db.execute("""SELECT r.status,r.fire_at,d.start_at,s.task_revision FROM reminder_state r
        JOIN reminder_delivery d USING(user_id,date,task)
        LEFT JOIN reminder_snooze_guard s USING(user_id,date,task,version)
        WHERE r.user_id=? AND r.date=? AND r.task=? AND NOT d.superseded""", (uid,day,key)).fetchone()
    silent = db.execute("SELECT revision FROM reminder_controls WHERE user_id=? AND date=? AND setting=?",
                        (uid,day,'silenced:'+key)).fetchone()
    if not silent and not (old and old['status']=='later' and old['task_revision']):
        return {}
    start, revision = _slot_state(db, uid, day, key)
    prior = old if old and start==old['start_at'] else None
    at = prior['fire_at'] if prior else start
    return dict(at=at, revision=revision,
                snoozed=bool(prior and prior['status']=='later' and prior['task_revision']==revision),
                silenced=bool(silent and silent[0] in (_occurrence(db,uid,day,key,at),
                                                       digest([uid,day,key,revision,at]))))


def restore_meal_markers(db, uid, day, key, saved):
    """Caller already verified the original serving, schedule and notification version."""
    if not saved['snoozed'] and not saved['silenced']:
        return
    current = meal_undo_markers(db, uid, day, key)
    if not current:
        raise ValueError('提醒已变，请重新核对。')
    if saved['snoozed']:
        db.execute("UPDATE reminder_snooze_guard SET task_revision=? WHERE user_id=? AND date=? AND task=?",
                   (current['revision'], uid, day, key))
    if saved['silenced']:
        db.execute("UPDATE reminder_controls SET revision=? WHERE user_id=? AND date=? AND setting=?",
                   (_occurrence(db,uid,day,key,current['at']), uid, day, 'silenced:'+key))
