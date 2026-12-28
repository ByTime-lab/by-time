"""Local wall-clock preferences and conservative, explicitly accepted schedule changes."""
from datetime import date, datetime, timedelta
import json
from . import daily_tasks, calendar_file, diary_guard, workout_sets
from .daily_tasks import minutes
from .device_data import digest

SCHEMA = '''
CREATE TABLE IF NOT EXISTS schedules(user_id INTEGER PRIMARY KEY REFERENCES users(id), settings TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS training_windows(user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL,
    minutes INTEGER NOT NULL, PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS busy_spans(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
    start TEXT NOT NULL, end TEXT NOT NULL, origin TEXT NOT NULL, UNIQUE(user_id,start,end));
'''
DEFAULT = {**{key:v[1] for key,v in daily_tasks.SLOTS.items()},'end':'22:00','duration':60,
           'notifyTraining':False,'notifyMeal':False,'notifyBed':False,'notifyRecovery':False,
           'quietFrom':'23:00','quietTo':'06:30'}


def overrides(db,uid):
    row = db.execute('SELECT settings FROM schedules WHERE user_id=?',(uid,)).fetchone()
    return json.loads(row[0]) if row else {}


def settings(db,uid):
    return {**DEFAULT,**overrides(db,uid)}


def preference_revision(db, uid):
    """Bind a settings form to its local owner and the last actual preference edit."""
    row = db.execute("SELECT revision FROM reminder_controls "
                     "WHERE user_id=? AND date='' AND setting='settings'", (uid,)).fetchone()
    return digest([uid, diary_guard.stamp(db, uid), row[0] if row else None, overrides(db, uid)])


def save(db,uid,values):
    if not isinstance(values,dict) or set(values)-DEFAULT.keys()-{'revision'}:
        raise ValueError('请核对日程设置。')
    old=overrides(db,uid)
    if 'revision' in values and values['revision']!=preference_revision(db,uid):
        raise ValueError('日程设置已变化，请重新打开核对。')
    custom={**old,**{k:v for k,v in values.items() if k!='revision'}}
    plan={**DEFAULT,**custom}
    for k,v in plan.items():
        if k.startswith('notify'):
            if type(v) is not bool:
                raise ValueError('请核对提醒开关。')
        elif k=='duration':
            if type(v) is not int or not 5<=v<=180:
                raise ValueError('训练时长为五至一百八十分钟。')
        else:
            minutes(v)
    if minutes(plan['training'])+plan['duration']>minutes(plan['end']):
        raise ValueError('训练时长超出当天窗口，请调整起止时间。')
    if old == custom:
        return {'ok':True}
    db.execute('INSERT OR REPLACE INTO schedules VALUES(?,?)',(uid,json.dumps(custom)))
    # The version also changes when settings are edited and then changed back.
    # It is intentionally separate from the per-task delivery controls.
    db.execute("""INSERT INTO reminder_controls(user_id,date,setting,revision)
                  VALUES(?,'','settings',lower(hex(randomblob(16))))
                  ON CONFLICT(user_id,date,setting) DO UPDATE SET revision=excluded.revision""", (uid,))
    for key in daily_tasks.SLOTS:
        if plan[key] != old.get(key, DEFAULT[key]):
            db.execute("""UPDATE reminder_delivery SET superseded=superseded+1
                WHERE user_id=? AND task=? AND NOT EXISTS (
                    SELECT 1 FROM daily_tasks d WHERE d.user_id=reminder_delivery.user_id
                    AND d.task=reminder_delivery.task AND d.date=reminder_delivery.date
                    AND d.clock IS NOT NULL) AND NOT EXISTS (
                    SELECT 1 FROM planned_meals p WHERE p.user_id=reminder_delivery.user_id
                    AND p.slot=reminder_delivery.task AND p.date=reminder_delivery.date
                    AND json_extract(p.data,'$.start') IS NOT NULL)""", (uid,key))
    return {'ok':True}


def clock(value):
    return f'{value//60:02d}:{value%60:02d}'


def add_busy(db, uid, selected, data):
    start,end=data.get('start'),data.get('end')
    if minutes(start)>=minutes(end):
        raise ValueError('结束时间须晚于开始时间。')
    db.execute('INSERT OR IGNORE INTO busy_spans(user_id,start,end,origin) VALUES(?,?,?,?)',
               (uid,selected+'T'+start+':00',selected+'T'+end+':00','manual'))
    return {'ok':True}


def calendar(db,uid,data,write=False):
    spans,ignored=calendar_file.parse(data.get('text'))
    spans=[pair for pair in spans if not db.execute('SELECT 1 FROM busy_spans WHERE user_id=? AND start=? AND end=?',
                                                   (uid,*pair)).fetchone()]
    token=digest([uid,spans])
    if write:
        if data.get('confirm') is not True or data.get('token')!=token:
            raise ValueError('日历内容已变化，请重新预览。')
        db.executemany('INSERT INTO busy_spans(user_id,start,end,origin) VALUES(?,?,?,?)',
                       [(uid,a,b,'file') for a,b in spans])
    return dict(spans=spans,ignored=ignored,token=token)


def busy(db,uid,selected,days=1):
    until=(date.fromisoformat(selected)+timedelta(days=days)).isoformat()
    return [dict(r) for r in db.execute('SELECT id,start,end,origin FROM busy_spans WHERE user_id=? '
                'AND start<? AND end>? ORDER BY start',(uid,until,selected+'T00:00:00'))]


def outside_window(db,uid,selected,days):
    until=(date.fromisoformat(selected)+timedelta(days=days)).isoformat()
    return [dict(r) for r in db.execute('SELECT id,start,end,origin FROM busy_spans WHERE user_id=? '
                'AND (start>=? OR end<=?) ORDER BY start DESC',(uid,until,selected+'T00:00:00'))]


def _ranges(db,uid,day):
    base=datetime.fromisoformat(day)
    return [(int((datetime.fromisoformat(r['start'])-base).total_seconds()//60),
             int(((datetime.fromisoformat(r['end'])-base).total_seconds()+59)//60)) for r in busy(db,uid,day)]


def first_free(spans,start,end,duration):
    for a,b in spans:
        if a>=start+duration:
            break
        if b>start:
            start=b+15
    return start if start+duration<=end else None


def window(db,uid,day,plan):
    override=db.execute("SELECT clock FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",(uid,day)).fetchone()
    length=db.execute('SELECT minutes FROM training_windows WHERE user_id=? AND date=?',(uid,day)).fetchone()
    return (override and override[0]) or plan['training'], length[0] if length else plan['duration']


def _can_move_day(db,uid,day,tomorrow):
    from .store import can_move_workout
    return can_move_workout(db, uid, day, tomorrow)


def summary(db,uid,state,now=None):
    now=now or datetime.now()
    plan=settings(db,uid)
    day=state['today']
    tomorrow=(date.fromisoformat(day)+timedelta(days=1)).isoformat()
    at,length=window(db,uid,day,plan)
    start,end=minutes(at),minutes(plan['end'])
    spans=_ranges(db,uid,day)
    conflict=first_free(spans,start,end,length)!=start
    choices=[]
    work=[w for w in state['workouts'] if w['date']==day and not w.get('failed')]
    next_work=[w for w in state['workouts'] if w['date']==tomorrow]
    started=any(w['completedSets'] for w in work) or any(
        w['date']==day and w.get('failed') for w in state['workouts'])
    next_slot = db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? "
                           "AND task='training'",(uid,tomorrow)).fetchone()
    task=next(t for t in state['agenda']['items'] if t['key']=='training')
    if task.get('timeHeld') or task['status']!='planned' or started:
        conflict=False
    linked=False
    if conflict:
        earliest=max(start,now.hour*60+now.minute+int(bool(now.second)))
        for a,b in spans:
            if a<=start<b:
                earliest=max(earliest,b+15)
        for duration in (length,30) if length>30 else (length,):
            free=first_free(spans,earliest,end,duration)
            if free is not None:
                choices.append(dict(date=day,clock=clock(free),minutes=duration))
        next_at,_=window(db,uid,tomorrow,plan)
        free=first_free(_ranges(db,uid,tomorrow),minutes(next_at),end,length)
        if (free is not None and not next_work and work and not daily_tasks.training_time_held(db,uid,tomorrow) and
                not (next_slot and next_slot['status'] in ('active','skipped','done'))):
            if _can_move_day(db,uid,day,tomorrow):
                choices.append(dict(date=tomorrow,clock=clock(free),minutes=length))
            else:
                linked=True
    versions=workout_sets._versions(db,uid,[row['id'] for row in work+next_work])
    return dict(conflict=conflict,clock=at,minutes=length,choices=choices,linked=linked,
                token=digest([uid,day,plan,work,next_work,choices,task['revision'],versions,diary_guard.stamp(db,uid),
                              tuple(next_slot) if next_slot else None]),
                enabled=any(v for k,v in plan.items() if k.startswith('notify')))


def reschedule(store,db,uid,selected,data,now=None):
    now=now or datetime.now()
    if selected!=now.date().isoformat():
        raise ValueError('请重新读取当天日程。')
    state=store.state(db,uid,selected)
    state['agenda']=daily_tasks.timeline(db,uid,state,now,settings(db,uid))
    preview=summary(db,uid,state,now)
    choice=data.get('choice')
    if (data.get('token')!=preview['token'] or choice not in preview['choices'] or
            type(choice['minutes']) is not int):
        raise ValueError('可用时段已变化，请重新读取。')
    target=choice['date']
    if target!=selected:
        for w in state['workouts']:
            if w['date']!=selected or w.get('failed'):
                continue
            if w['completedSets']:
                raise ValueError('已开始的训练不能整体改期。')
            store.write(db,uid,'workouts','PUT',w['id'],{'date':target})
            if 'setGroup' in w:
                db.execute('INSERT INTO workout_set_members VALUES(?,?,?,?)',
                           (w['id'],w['setGroup'],w['setIndex'],w['phaseOverride']))
        daily_tasks.update(db,uid,selected,dict(task='training',status='skipped'))
    daily_tasks.update(db,uid,target,dict(task='training',clock=choice['clock'],status=None))
    db.execute('INSERT OR REPLACE INTO training_windows VALUES(?,?,?)',(uid,target,choice['minutes']))
    return dict(ok=True,date=target)
