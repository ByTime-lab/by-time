"""Local-only operations. File previews are read-only and revalidated before acceptance."""
from datetime import date
from . import daily_tasks, device_data, diary_guard, focus_clock, reminders, schedule


def attach(db,uid,state):
    from . import diary_auto
    plan=schedule.settings(db,uid)
    state['agenda']=daily_tasks.timeline(db,uid,state,clocks=plan)
    state['retryChoices']=diary_auto.retry_choices(db,uid,state['today'])
    state['retryFeedback']=diary_auto.retry_feedback(db,uid,state['today'])
    active=any(t['key']=='training' and t['status']=='active' for t in state['agenda']['items'])
    state['focus']=focus_clock.read(db,uid,state['today']) if active else None
    state['schedule']=schedule.summary(db,uid,state)
    state['schedule']['defaultDuration']='duration' in schedule.overrides(db,uid)
    state['schedule']['customDuration']=bool(db.execute('SELECT 1 FROM training_windows WHERE user_id=? AND date=?',
                                                       (uid,state['today'])).fetchone())
    return state


def day_tasks(store,db,uid,selected):
    """Resolve a tray click against the service day, even over midnight."""
    state = {name:store.records(db,uid,name,selected,selected)
             for name in ('workouts','metrics','meals')}
    agenda = daily_tasks.timeline(db,uid,{**state,'today':selected})
    return dict(date=selected, today=date.today().isoformat(), **agenda)


def overview(store,db,uid):
    today=date.today().isoformat()
    state=attach(db,uid,store.state(db,uid,today))
    busy = schedule.busy(db,uid,today,31)
    other = schedule.outside_window(db,uid,today,31)
    revisions = dict(db.execute("SELECT id,revision FROM busy_spans b JOIN busy_revisions v ON v.busy_id=b.id "
                                "WHERE b.user_id=?", (uid,)))
    for span in (*busy, *other):
        span['revision'] = revisions[span['id']]
    return dict(settings=schedule.settings(db,uid),schedule=state['schedule'],busy=busy,
                revision=schedule.preference_revision(db,uid),muted=reminders.muted(db,uid,today),
                muteRevision=reminders.mute_revision(db,uid,today),
                otherBusy=other,
                events=reminders.events(store,db,uid),deliveries=reminders.history(db,uid,store=store),
                device=device_data.status(db,uid),
                trends=device_data.trends(state['metrics'],today),today=today,
                readings=next((m for m in state['metrics'] if m['date']==today),{}))


def remove(db,uid,data):
    if (not isinstance(data,dict) or type(data.get('id')) is not int or not 0 < data['id'] < 2**63
            or not isinstance(data.get('revision'),str) or len(data['revision']) != 32):
        raise ValueError('请选择要移除的忙碌时段。')
    if not db.execute('DELETE FROM busy_spans WHERE user_id=? AND id=? AND EXISTS ('
                      'SELECT 1 FROM busy_revisions WHERE busy_id=busy_spans.id AND revision=?)',
                      (uid,data['id'],data['revision'])).rowcount:
        raise ValueError('忙碌时段已变化，请核对后重新选择。')
    return {'ok':True}


def update_task(db, uid, selected, data):
    # Legacy local-only clients had no task revisions. After any grant, an
    # older editor cannot prove it still refers to this profile and task.
    if not isinstance(data, dict) or ('revision' not in data and diary_guard.stamp(db, uid) is not None):
        raise ValueError('档案或日程已变化，请重新打开日程。')
    if data.get('task')=='training' and daily_tasks.training_time_held(db, uid, selected):
        raise ValueError('训练时段未确定。请先在私有日记或同步冲突中核对。')
    result=daily_tasks.update(db, uid, selected, data)
    if data.get('task')=='training' and 'status' in data:
        focus_clock.task(db,uid,selected,data['status'])
    return result


def _save(db, uid, data):
    if not isinstance(data, dict) or 'revision' not in data:
        raise ValueError('请重新打开日程设置。')
    return schedule.save(db, uid, data)


def _mute(db, uid, data):
    today = date.today().isoformat()
    if (not isinstance(data, dict) or set(data) != {'date', 'muted', 'muteRevision'} or
            data['date'] != today or data['muteRevision'] != reminders.mute_revision(db, uid, today)):
        raise ValueError('静音设置已变化，请重新核对。')
    return reminders.mute(db, uid, data)


def reminder_status(db,uid):
    """Minimum evidence for the local status panel, without schedule details."""
    now=reminders._local(None)
    plan=schedule.settings(db,uid)
    return dict(enabled=any(v is True for k,v in plan.items() if k.startswith("notify")),
                muted=reminders.muted(db,uid,now.date().isoformat()),quiet=reminders.quiet(plan,now))


def dispatch(store,db,uid,selected,method,route,data):
    actions={
        ('GET','schedule'):lambda:overview(store,db,uid),
        ('GET','schedule/day'):lambda:day_tasks(store,db,uid,selected),
        ('POST','schedule/rest'):lambda:focus_clock.adjust(db,uid,selected,data),
        ('PUT','schedule'):lambda:_save(db,uid,data),
        ('POST','schedule/busy'):lambda:schedule.add_busy(db,uid,selected,data),
        ('POST','schedule/remove'):lambda:remove(db,uid,data),
        ('POST','schedule/choose'):lambda:schedule.reschedule(store,db,uid,selected,data),
        ('POST','schedule/preview'):lambda:schedule.calendar(db,uid,data),
        ('POST','schedule/import'):lambda:schedule.calendar(db,uid,data,True),
        ('POST','devices/preview'):lambda:device_data.preview(store,db,uid,data.get('file')),
        ('POST','devices/import'):lambda:device_data.apply(store,db,uid,data),
        ('GET','reminders'):lambda:dict(events=reminders.events(store,db,uid)),
        ('GET','reminders/status'):lambda:reminder_status(db,uid),
        ('GET','reminders/history'):lambda:dict(events=reminders.events(store,db,uid),
                                                deliveries=reminders.history(db,uid,store=store)),
        ('POST','reminders/claim'):lambda:dict(event=reminders.claim(store,db,uid)),
        ('POST','reminders/validate'):lambda:reminders.validate(store,db,uid,data),
        ('POST','reminders/receipt'):lambda:reminders.receipt(store,db,uid,data),
        ('POST','reminders/mute'):lambda:_mute(db,uid,data),
        ('POST','reminders/change'):lambda:reminders.change(store,db,uid,data),
    }
    run=actions.get((method,route))
    if not run:
        raise ValueError('不支持该日程操作。')
    db.execute('BEGIN' if method=='GET' or route.endswith(('/preview','/validate')) else 'BEGIN IMMEDIATE')
    result=run()
    db.commit()
    return result
