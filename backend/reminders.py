"""One local notification per profile, task and service day. No OS jobs survive quit."""
from datetime import date, datetime, timedelta
from . import daily_tasks, schedule

SCHEMA='''
CREATE TABLE IF NOT EXISTS reminder_state(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, task TEXT NOT NULL,
    fire_at TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY(user_id,date,task));
'''
TYPES={'training':('notifyTraining',15,'训练准备'), 'bed':('notifyBed',30,'睡前准备'),
       **{k:('notifyMeal',0,daily_tasks.SLOTS[k][0]) for k in ('breakfast','lunch','dinner')}}


def quiet(plan,now):
    a,b=map(daily_tasks.minutes,(plan['quietFrom'],plan['quietTo']))
    t=now.hour*60+now.minute
    return a<=t<b if a<=b else t>=a or t<b


def events(store,db,uid,now=None):
    now=now or datetime.now()
    plan=schedule.settings(db,uid)
    if not any(plan[k] for k,_,_ in TYPES.values()):
        return []
    result=[]
    for offset in (-1,0,1):
        selected=(now.date()+timedelta(days=offset)).isoformat()
        rows=store.records(db,uid,'workouts',selected,selected)
        state=dict(today=selected,workouts=rows,metrics=[],meals=store.records(db,uid,'meals',selected,selected))
        agenda=daily_tasks.timeline(db,uid,state,now,plan)
        history={r['task']:r for r in db.execute('SELECT * FROM reminder_state WHERE user_id=? AND date=?',(uid,selected))}
        for t in agenda['items']:
            key=t['key']
            if key not in TYPES or t['status']!='planned' or t['actual'] or (key=='training' and not agenda['total']):
                continue
            flag,lead,label=TYPES[key]
            if not plan[flag]:
                continue
            due=datetime.fromisoformat(selected+'T'+t['time'])-timedelta(minutes=lead)
            status='scheduled'
            if key in history:
                status=history[key]['status']
                due=datetime.fromisoformat(history[key]['fire_at'])
            if due<now-timedelta(minutes=10) or due>now+timedelta(days=1):
                continue
            result.append(dict(task=key,date=selected,at=due.isoformat(timespec='minutes'),label=label,
                               status=status,quiet=quiet(plan,due)))
    return sorted(result,key=lambda row:row['at'])


def _mark(db,uid,event,status):
    db.execute('INSERT OR REPLACE INTO reminder_state VALUES(?,?,?,?,?)',
               (uid,event['date'],event['task'],event['at'],status))


def claim(store,db,uid,now=None):
    """Call inside BEGIN IMMEDIATE from a foreground tab or a hidden desktop window."""
    now=now or datetime.now()
    if quiet(schedule.settings(db,uid),now):
        return None
    for event in events(store,db,uid,now):
        if (event['status'] in ('scheduled','later') and not event['quiet'] and
                datetime.fromisoformat(event['at'])<=now):
            _mark(db,uid,event,'sent')
            return event
    return None


def change(store,db,uid,data,now=None):
    now=now or datetime.now()
    items=events(store,db,uid,now)
    event=next((r for r in items if all(r[k]==data.get(k) for k in ('date','task','at'))),None)
    action=data.get('action')
    if event is None or action not in ('later','cancel','restore'):
        raise ValueError('提醒已变化，请重新打开日程。')
    if action=='restore':
        if event['status']!='cancel':
            raise ValueError('仅可恢复已取消的提醒。')
        _mark(db,uid,event,'scheduled')
    elif action=='later':
        later=max(now,datetime.fromisoformat(event['at']))+timedelta(minutes=10)
        if later.date()>date.fromisoformat(event['date'])+timedelta(days=1):
            raise ValueError('提醒最多延至次日。')
        _mark(db,uid,{**event,'at':later.isoformat(timespec='minutes')},action)
    else:
        _mark(db,uid,event,action)
    return {'ok':True}
