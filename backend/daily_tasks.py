"""Daily checklist. Explicit check marks never manufacture meals, measurements or sets."""
from datetime import datetime
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_tasks (
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    clock TEXT, status TEXT, PRIMARY KEY(user_id,date,task)
);
"""
SLOTS = {
    'recovery': ('晨间恢复', '07:00'), 'breakfast': ('早餐', '07:30'),
    'measure': ('身体测量', '08:00'), 'lunch': ('午餐', '12:00'),
    'training': ('训练', '18:00'), 'dinner': ('晚餐', '19:30'), 'bed': ('就寝', '23:00'),
}
MEALS = {'breakfast', 'lunch', 'dinner'}


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise ValueError('请使用二十四小时制的时、分。')
    return int(value[:2]) * 60 + int(value[-2:])


def update(db, uid, selected, data):
    if set(data) - {'task', 'clock', 'status'} or len(data) < 2:
        raise ValueError('请核对日程选项。')
    key = data.get('task')
    if not isinstance(key, str) or key not in SLOTS:
        raise ValueError('请选择有效的日程。')
    row = db.execute('SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task=?',
                     (uid, selected, key)).fetchone() or (None, None)
    clock, status = data.get('clock', row[0]), data.get('status', row[1])
    if clock is not None:
        minutes(clock)
    if status not in (None, 'done', 'skipped', 'active', 'planned') or (status == 'active' and key != 'training'):
        raise ValueError('日程状态无效。')
    db.execute('INSERT INTO daily_tasks VALUES(?,?,?,?,?) ON CONFLICT(user_id,date,task) '
               'DO UPDATE SET clock=excluded.clock,status=excluded.status', (uid, selected, key, clock, status))
    return {'ok': True}


def timeline(db, uid, state, now=None, clocks=None):
    selected = state['today']
    now = now or datetime.now()
    current = now.hour * 60 + now.minute
    clocks = clocks or {}
    changes = {row[0]: row[1:] for row in db.execute(
        'SELECT task,clock,status FROM daily_tasks WHERE user_id=? AND date=?', (uid, selected))}
    readings = next((x for x in state['metrics'] if x['date'] == selected), {})
    meals = {m['name'] for m in state['meals'] if m['date'] == selected}
    rows = [w for w in state['workouts'] if w['date'] == selected and not w.get('failed')]
    first = {}
    for row in rows:
        if 'setGroup' in row:
            first.setdefault(row['setGroup'], row['id'])
    rows.sort(key=lambda row:(first.get(row.get('setGroup'),row['id']),row.get('setIndex',0)))
    total = sum(w['sets'] for w in rows)
    done = sum(w['completedSets'] for w in rows)
    recorded = {'training': total > 0 and total == done,
                'measure': any(readings.get(k) is not None for k in ('weight','bodyFat','waist')),
                'recovery': any(readings.get(k) is not None for k in ('sleep','sleepQuality','fatigue'))}
    timeline = []
    for key, (label, default) in SLOTS.items():
        override, status = changes.get(key, (None, None))
        clock = override or clocks.get(key, default)
        actual = recorded.get(key, label in meals)
        # Explicitly ending a partial session pauses suggestions, preserving its actual volume.
        derived = 'done' if actual else 'active' if key == 'training' and done else 'planned'
        if status == 'active' and (not total or actual):
            status = None
        if key == 'training' and not total:
            label = '安排训练'
        timeline.append(dict(key=key, label=label, time=clock, status=status or derived,
                             actual=actual, manual=status is not None, customTime=override is not None))
    timeline.sort(key=lambda t: t['time'])
    pending = [i for i in timeline if i['status'] in ('planned','active')]
    def priority(item):
        key = item['key']
        delta = minutes(item['time']) - current
        if item['status'] == 'active':
            return (0, 0)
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
