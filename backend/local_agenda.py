"""Local-only operations. File previews are read-only and revalidated before acceptance."""
from datetime import date
from . import daily_tasks, device_data, reminders, schedule


def attach(db,uid,state):
    plan=schedule.settings(db,uid)
    state['agenda']=daily_tasks.timeline(db,uid,state,clocks=plan)
    state['schedule']=schedule.summary(db,uid,state)
    state['schedule']['defaultDuration']='duration' in schedule.overrides(db,uid)
    state['schedule']['customDuration']=bool(db.execute('SELECT 1 FROM training_windows WHERE user_id=? AND date=?',
                                                       (uid,state['today'])).fetchone())
    return state


def overview(store,db,uid):
    today=date.today().isoformat()
    state=attach(db,uid,store.state(db,uid,today))
    return dict(settings=schedule.settings(db,uid),schedule=state['schedule'],busy=schedule.busy(db,uid,today,31),
                otherBusy=schedule.outside_window(db,uid,today,31),
                events=reminders.events(store,db,uid),device=device_data.status(db,uid),
                trends=device_data.trends(state['metrics'],today),today=today,
                readings=next((m for m in state['metrics'] if m['date']==today),{}))


def remove(db,uid,data):
    if type(data.get('id')) is not int:
        raise ValueError('请选择要移除的忙碌时段。')
    if not db.execute('DELETE FROM busy_spans WHERE user_id=? AND id=?',(uid,data['id'])).rowcount:
        raise ValueError('该忙碌时段已不存在。')
    return {'ok':True}


def dispatch(store,db,uid,selected,method,route,data):
    actions={
        ('GET','schedule'):lambda:overview(store,db,uid),
        ('PUT','schedule'):lambda:schedule.save(db,uid,data),
        ('POST','schedule/busy'):lambda:schedule.add_busy(db,uid,selected,data),
        ('POST','schedule/remove'):lambda:remove(db,uid,data),
        ('POST','schedule/choose'):lambda:schedule.reschedule(store,db,uid,selected,data),
        ('POST','schedule/preview'):lambda:schedule.calendar(db,uid,data),
        ('POST','schedule/import'):lambda:schedule.calendar(db,uid,data,True),
        ('POST','devices/preview'):lambda:device_data.preview(store,db,uid,data.get('file')),
        ('POST','devices/import'):lambda:device_data.apply(store,db,uid,data),
        ('POST','reminders/claim'):lambda:dict(event=reminders.claim(store,db,uid)),
        ('POST','reminders/change'):lambda:reminders.change(store,db,uid,data),
    }
    run=actions.get((method,route))
    if not run:
        raise ValueError('不支持该日程操作。')
    db.execute('BEGIN' if method=='GET' or route.endswith('/preview') else 'BEGIN IMMEDIATE')
    result=run()
    db.commit()
    return result
