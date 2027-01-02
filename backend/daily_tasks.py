"""Daily checklist. Explicit check marks never manufacture meals, measurements or sets."""
from datetime import datetime
import re
from .device_data import digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_tasks (
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    clock TEXT, status TEXT, PRIMARY KEY(user_id,date,task)
);
CREATE TABLE IF NOT EXISTS daily_task_revisions (
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    revision TEXT NOT NULL, PRIMARY KEY(user_id,date,task)
);
"""
SLOTS = {
    'recovery': ('晨间恢复', '07:00'), 'breakfast': ('早餐', '07:30'),
    'measure': ('身体测量', '08:00'), 'lunch': ('午餐', '12:00'),
    'training': ('训练', '18:00'), 'dinner': ('晚餐', '19:30'), 'bed': ('就寝', '23:00'),
}
MEALS = {'breakfast', 'lunch', 'dinner'}
MEAL_LABELS = {'早餐':'breakfast', '午餐':'lunch', '晚餐':'dinner',
               '早饭':'breakfast', '午饭':'lunch', '晚饭':'dinner', '中餐':'lunch'}


def _watch(table, suffix, key, *, fields=(), columns=(), relevant='1'):
    """Track effective edits, including deletes followed by re-use of the same row id."""
    change = ['OLD.user_id IS NOT NEW.user_id', 'OLD.date IS NOT NEW.date']
    change.extend(f'OLD.{col} IS NOT NEW.{col}' for col in columns)
    change.extend(f"json_extract(OLD.data,'$.{field}') IS NOT json_extract(NEW.data,'$.{field}')"
                  for field in fields)
    sql = ''
    for op, refs in [('INSERT', ('NEW',)), ('DELETE', ('OLD',)), ('UPDATE', ('OLD','NEW'))]:
        when = ' WHEN ' + ' OR '.join(change) if op == 'UPDATE' else ''
        sql += f'CREATE TRIGGER IF NOT EXISTS task_revision_{suffix}_{op} AFTER {op} ON {table}{when} BEGIN\n'
        for ref in refs:
            task = key.replace('@', ref)
            sql += f"""
            INSERT INTO daily_task_revisions(user_id,date,task,revision)
            SELECT {ref}.user_id,{ref}.date,{task},lower(hex(randomblob(16)))
            WHERE ({task}) IS NOT NULL AND ({relevant.replace('@', ref)})
            ON CONFLICT(user_id,date,task) DO UPDATE SET revision=excluded.revision;
            """
        sql += 'END;\n'
    return sql


SCHEMA += _watch('daily_tasks', 'slot', '@.task', columns=('clock','status'),
                 relevant='@.clock IS NOT NULL OR @.status IS NOT NULL')
SCHEMA += _watch('workouts', 'training', "'training'",
                 fields=('sets', 'completedSets', 'done', 'failed', 'exerciseId', 'reps', 'weight',
                         'weightUnknown', 'phase', 'measure', 'durationSeconds', 'distanceMeters', 'perSide'))
SCHEMA += _watch('workouts', 'attempt_meta', "'training'", fields=('side','failedReps'),
                 relevant="json_type(@.data,'$.side') IS NOT NULL OR json_type(@.data,'$.failedReps') IS NOT NULL")
SCHEMA += _watch('planned_meals', 'plan', '@.slot', fields=('start','end','status','items'))
_meal = "CASE @.name " + ' '.join(f"WHEN '{label}' THEN '{slot}'" for label,slot in MEAL_LABELS.items()) + ' END'
SCHEMA += _watch('meals', 'meal', _meal, columns=('name',))
for _slot, _fields in [('measure', ('weight','bodyFat','waist')),
                       ('recovery', ('sleep','sleepQuality','fatigue','bedtime','wakeTime'))]:
    _present = ' OR '.join(f"json_extract(@.data,'$.{field}') IS NOT NULL" for field in _fields)
    SCHEMA += _watch('body_metrics', _slot, f"'{_slot}'", fields=_fields, relevant=_present)


def recovery_logged(reading):
    return (any(reading.get(k) is not None for k in ('sleep','sleepQuality','fatigue')) or
            all(reading.get(k) for k in ('bedtime','wakeTime')))


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise ValueError('请使用二十四小时制的时、分。')
    return int(value[:2]) * 60 + int(value[-2:])


def _meal_tasks(db, uid, selected):
    return {r[0]: (r[1], r[2]) for r in db.execute(
        "SELECT slot,json_extract(data,'$.start'),json_extract(data,'$.status') "
        "FROM planned_meals WHERE user_id=? AND date=?", (uid, selected))}


def _revisions(db, uid, selected, changes, clocks, meals):
    """Only opaque change markers and public schedule fields enter task revisions."""
    from . import diary_guard
    grant = diary_guard.stamp(db, uid)
    marks = {(day, key): token for day,key,token in db.execute(
        "SELECT date,task,revision FROM daily_task_revisions WHERE user_id=? AND date IN ('',?)",
        (uid, selected))}
    result = {}
    for key, (_, default) in SLOTS.items():
        custom = changes.get(key, (None,))[0] or meals.get(key, (None,))[0]
        override = changes.get(key)
        if override and not any(override):
            override = None
        result[key] = digest([uid, grant, selected, key, override, meals.get(key),
                              custom or clocks.get(key, default), marks.get((selected, key)),
                              None if custom else marks.get(('', key))])
    return result


def update(db, uid, selected, data):
    if (not isinstance(data, dict) or set(data) - {'task', 'clock', 'status', 'revision'}
            or not {'clock', 'status'}.intersection(data)):
        raise ValueError('请核对日程选项。')
    key = data.get('task')
    if not isinstance(key, str) or key not in SLOTS:
        raise ValueError('请选择有效的日程。')
    changes = {r[0]: r[1:] for r in db.execute(
        'SELECT task,clock,status FROM daily_tasks WHERE user_id=? AND date=?', (uid, selected))}
    if 'revision' in data:
        from . import schedule
        revision = _revisions(db, uid, selected, changes, schedule.settings(db, uid),
                              _meal_tasks(db, uid, selected))[key]
        if revision != data['revision']:
            raise ValueError('日程或执行进度已更新，请重新核对。')
    row = changes.get(key, (None, None))
    clock, status = data.get('clock', row[0]), data.get('status', row[1])
    if clock is not None:
        minutes(clock)
    if status not in (None, 'done', 'skipped', 'active', 'planned') or (status == 'active' and key != 'training'):
        raise ValueError('日程状态无效。')
    db.execute('INSERT INTO daily_tasks VALUES(?,?,?,?,?) ON CONFLICT(user_id,date,task) '
               'DO UPDATE SET clock=excluded.clock,status=excluded.status', (uid, selected, key, clock, status))
    return {'ok': True}


def training_time_held(db, uid, selected):
    return db.execute("SELECT 1 FROM diary_training_holds WHERE user_id=? AND day=?",
                      (uid, selected)).fetchone() is not None


def timeline(db, uid, state, now=None, clocks=None):
    selected = state['today']
    now = now or datetime.now()
    current = now.hour * 60 + now.minute
    if clocks is None:
        from . import schedule
        clocks = schedule.settings(db, uid)
    changes = {row[0]: row[1:] for row in db.execute(
        'SELECT task,clock,status FROM daily_tasks WHERE user_id=? AND date=?', (uid, selected))}
    meal_tasks = _meal_tasks(db, uid, selected)
    revisions = _revisions(db, uid, selected, changes, clocks, meal_tasks)
    readings = next((x for x in state['metrics'] if x['date'] == selected), {})
    meals = {}
    for meal in state['meals']:
        slot = MEAL_LABELS.get(meal['name'])
        if slot and meal['date'] == selected:
            meals.setdefault(slot, []).append(meal.get('id'))
    attempted = any(w['date'] == selected and w.get('failed') for w in state['workouts'])
    rows = [w for w in state['workouts'] if w['date'] == selected and not w.get('failed')]
    first = {}
    for row in rows:
        if 'setGroup' in row:
            first.setdefault(row['setGroup'], row['id'])
    rows.sort(key=lambda row:(first.get(row.get('setGroup'),row.get('flowAnchor',row.get('flowStart',row['id']))),
                              row.get('flowMove',0),row.get('setIndex',row.get('flowPosition',0))))
    total = sum(w['sets'] for w in rows)
    done = sum(w['completedSets'] for w in rows)
    recorded = {'training': total > 0 and total == done,
                'measure': any(readings.get(k) is not None for k in ('weight','bodyFat','waist')),
                'recovery': recovery_logged(readings)}
    timeline = []
    for key, (label, default) in SLOTS.items():
        held = key == 'training' and training_time_held(db, uid, selected)
        override, status = (None, None) if held else changes.get(key, (None, None))
        meal_clock, meal_status = meal_tasks.get(key, (None, None))
        clock = override or meal_clock or clocks.get(key, default)
        actual = recorded.get(key, key in meals)
        # Explicitly ending a partial session pauses suggestions, preserving its actual volume.
        started = key == 'training' and total and (done or attempted)
        derived = 'done' if actual else 'active' if started else 'planned'
        if not actual and meal_status in ('skipped', 'done'):
            derived = meal_status
        if status == 'active' and (not total or actual):
            status = None
        if status == 'planned' and (actual or started):
            status = None
        if key == 'training' and not total:
            label = '安排训练'
        timeline.append(dict(key=key, label=label, time=clock, status=status or derived,
                             actual=actual, manual=status is not None, customTime=override is not None,
                             mealStatus=meal_status, revision=revisions[key]))
        if held:
            timeline[-1]['timeHeld'] = True
        if key in meals and len(meals[key]) == 1 and meals[key][0] is not None:
            timeline[-1]['mealId'] = meals[key][0]
    timeline.sort(key=lambda t: (bool(t.get('timeHeld')),t['time']))
    pending = [i for i in timeline if i['status'] in ('planned','active')]
    def priority(item):
        key = item['key']
        delta = minutes(item['time']) - current
        if item['status'] == 'active':
            return (0, 0)
        if item.get('timeHeld'):
            return (8, 0)
        if key == 'bed' and -120 <= delta <= 60:
            return (1, 0)
        if key == 'training' and total and -60 <= delta <= 45:
            return (2, 0)
        if key in MEALS and -90 <= delta <= 45:
            return (3, abs(delta))
        if key == 'recovery' and -90 <= delta <= 120:
            return (4, 0)
        if key == 'training' and not total:
            return (7, abs(delta))
        return (5 if delta >= -15 else 6, abs(delta))
    chosen = min(pending, key=priority)['key'] if pending else None
    return dict(items=timeline, current=chosen, total=total, completed=done,
                exercise=next((w['id'] for w in rows if not w['done']), None))
