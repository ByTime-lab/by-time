from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import daily_tasks, device_data, calendar_file, schedule, reminders, workout_sets, local_agenda
from backend.store import Store
from desktop_reminders import DesktopReminders


class AgendaTests(TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.store=Store(Path(folder)/'agenda.sqlite3')
        self.db=self.enterContext(closing(self.store.connect()))
        self.day=date.today().isoformat()
        self.next=(date.today()+timedelta(days=1)).isoformat()
        self.now=datetime.fromisoformat(self.day+'T17:00')

    def exercise(self,completed=0):
        return self.store.write(self.db,2,'workouts','POST',None,dict(exerciseId=1,date=self.day,
                               sets=3,reps=5,weight=70,completedSets=completed))['id']

    def window(self):
        state=self.store.state(self.db,2,self.day)
        state['agenda']=daily_tasks.timeline(self.db,2,state,self.now,schedule.settings(self.db,2))
        return schedule.summary(self.db,2,state,self.now)

    def test_status_only_reads_switches_without_claiming_or_returning_schedule(self):
        def status(uid):
            return local_agenda.dispatch(self.store,self.db,uid,self.day,"GET","reminders/status",{})
        with self.db:
            schedule.save(self.db,2,dict(notifyTraining=True,quietFrom="06:00",quietTo="07:30"))
            reminders.mute(self.db,2,dict(date=self.day,muted=True),self.now)
        count=self.db.total_changes
        with patch.object(reminders,"_local",return_value=self.now),patch.object(reminders,"claim") as claim:
            self.assertEqual(status(2),dict(enabled=True,quiet=False,muted=True))
            self.assertEqual(status(1),dict(enabled=False,quiet=False,muted=False))
            claim.assert_not_called()
        with patch.object(reminders,"_local",return_value=self.now.replace(hour=6)):
            self.assertEqual(status(2),dict(enabled=True,quiet=True,muted=True))
        self.assertEqual(self.db.total_changes,count)

    def test_busy_rechecks_new_events_and_preserves_history(self):
        self.exercise()
        schedule.save(self.db,2,dict(training='18:30',end='21:00',duration=60))
        schedule.add_busy(self.db,2,self.day,dict(start='18:00',end='19:00'))
        proposal=self.window()
        self.assertTrue(proposal['conflict'])
        self.assertEqual([(i['clock'],i['minutes']) for i in proposal['choices']],[('19:15',60),('19:15',30),('18:30',60)])
        schedule.add_busy(self.db,2,self.day,dict(start='19:50',end='21:00'))
        with self.assertRaises(ValueError):
            schedule.reschedule(self.store,self.db,2,self.day,dict(choice=proposal['choices'][0],token=proposal['token']),self.now)
        reduced=self.window()
        self.assertEqual(reduced['choices'][0]['minutes'],30)
        schedule.reschedule(self.store,self.db,2,self.day,dict(choice=reduced['choices'][0],token=reduced['token']),self.now)
        self.assertFalse(self.window()['conflict'])
        self.assertEqual(self.window()['minutes'],30)
        self.assertEqual(self.store.records(self.db,2,'workouts')[0]['sets'],3)
        self.assertEqual(schedule.busy(self.db,1,self.day),[])

    def test_reschedule_preserves_group_and_blocks_partial_or_conflicting_tomorrow(self):
        draft=workout_sets.preview(self.store,self.db,2,self.day,1,'plan')
        workout_sets.save(self.store,self.db,2,dict(kind='plan',exerciseId=1,date=self.day,revision=draft['revision'],
            rows=[dict(weight=w,reps=5,done=False) for w in (20,70,70)]))
        schedule.add_busy(self.db,2,self.day,dict(start='17:00',end='23:00'))
        plan=self.window()
        self.assertEqual([i['date'] for i in plan['choices']],[self.next])
        payload=dict(choice=plan['choices'][0],token=plan['token'])
        schedule.reschedule(self.store,self.db,2,self.day,payload,self.now)
        rows=self.store.records(self.db,2,'workouts')
        self.assertEqual([(w['date'],w['setIndex'],w['completedSets']) for w in rows],[(self.next,i,0) for i in (1,2,3)])
        self.assertEqual(len(set(w['setGroup'] for w in rows)),1)
        with self.assertRaises(ValueError):
            schedule.reschedule(self.store,self.db,2,self.day,payload,self.now)
        daily_tasks.update(self.db,2,self.day,dict(task='training',status=None))
        ident=self.exercise()
        self.assertFalse(self.window()['choices'])
        self.store.write(self.db,2,'workouts','PUT',ident,dict(completedSets=1))
        self.assertFalse(self.window()['conflict'])

    def test_local_calendar_import_is_minimal_and_atomic(self):
        ics='BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'+''.join('BEGIN:VEVENT\nSUMMARY:绝密\nBEGIN:VALARM\nDESCRIPTION:个人信息\nEND:VALARM\n'+e+'\nEND:VEVENT\n' for e in (
            'DTSTART:20261214T180000\nDTEND:20261214T190000', 'DTSTART;VALUE=DATE:20261215',
            'TRANSP:TRANSPARENT', 'STATUS:CANCELLED','X-MICROSOFT-CDO-BUSYSTATUS:FREE'))+'END:VCALENDAR'
        preview=schedule.calendar(self.db,2,{'text':ics})
        self.assertEqual((len(preview['spans']),preview['ignored']),(2,3))
        self.assertEqual(schedule.busy(self.db,2,'2026-12-14'),[])
        self.assertNotIn('绝密',str(preview))
        with self.assertRaises(ValueError):
            schedule.calendar(self.db,2,dict(text=ics,token=preview['token']),True)
        schedule.calendar(self.db,2,dict(text=ics,token=preview['token'],confirm=True),True)
        self.assertEqual(schedule.calendar(self.db,2,{'text':ics})['spans'],[])
        self.assertEqual(len(schedule.busy(self.db,2,'2026-12-15')),1)
        for prefix in ('RRULE:FREQ=DAILY\n','DTSTART;TZID=Missing/Unknown:20261214T150000\nRRULE:FREQ=WEEKLY\n'):
            with self.assertRaises(ValueError):
                calendar_file.parse(ics.replace('SUMMARY:绝密',prefix+'SUMMARY:绝密'))
        self.assertEqual(calendar_file._instant(([], '20261214T160000Z'))[0],
                         calendar_file._instant((['TZID=Asia/Shanghai'], '20261215T000000'))[0])

    def test_notification_only_once_even_after_mode_change_and_midnight(self):
        schedule.save(self.db,2,dict(notifyBed=True,bed='00:20',quietFrom='00:00',quietTo='00:00'))
        due=datetime.fromisoformat(self.day+'T23:50')
        event=reminders.claim(self.store,self.db,2,due)
        self.assertEqual(event['date'],self.next)
        self.assertIsNone(reminders.claim(self.store,self.db,2,due))
        self.assertIsNone(reminders.claim(self.store,self.db,1,due))
        reminders.change(self.store,self.db,2,{**event,'action':'later'},due)
        self.assertIsNone(reminders.claim(self.store,self.db,2,due+timedelta(minutes=9)))
        second=reminders.claim(self.store,self.db,2,due+timedelta(minutes=10))
        self.assertEqual(second['at'],self.next+'T00:00')
        reminders.change(self.store,self.db,2,{**second,'action':'cancel'},due+timedelta(minutes=10))
        self.assertIsNone(reminders.claim(self.store,self.db,2,due+timedelta(minutes=11)))

    def test_quiet_hours_no_late_catchup_and_completed_tasks(self):
        schedule.save(self.db,2,dict(notifyMeal=True,breakfast='06:25',notifyTraining=True))
        for time in ('06:26','06:32','17:46'):
            self.assertIsNone(reminders.claim(self.store,self.db,2,datetime.fromisoformat(self.day+'T'+time)))
        self.exercise(1)
        self.assertIsNone(reminders.claim(self.store,self.db,2,datetime.fromisoformat(self.day+'T17:46')))
        daily_tasks.update(self.db,2,self.day,dict(task='lunch',status='skipped'))
        self.assertIsNone(reminders.claim(self.store,self.db,2,datetime.fromisoformat(self.day+'T12:00')))
        for invalid in (dict(end='17:00'),dict(training='24:30'),dict(notifyBed=1),dict(duration=True)):
            with self.assertRaises(ValueError):schedule.save(self.db,2,invalid)

    def test_tray_only_for_hidden_selected_profile(self):
        calls=[]
        tray=SimpleNamespace(active=True,quitting=False,form=SimpleNamespace(Visible=True),
            icon=SimpleNamespace(ShowBalloonTip=lambda *args:calls.append(args)),forms=SimpleNamespace(ToolTipIcon=SimpleNamespace(Info=1)))
        native=DesktopReminders(self.store,SimpleNamespace(_local=lambda task:task()))
        native.tray=tray
        native.reminder_profile('personal')
        with patch('desktop_reminders.reminders.claim',return_value={'label':'晚餐'}) as claim, \
                patch('desktop_reminders.reminders.validate') as validate, \
                patch('desktop_reminders.reminders.receipt',
                      return_value=dict(date=self.day,task='dinner',at='19:30',revision='first')) as receipt:
            native.tick();self.assertFalse(calls)
            tray.form.Visible=False
            native.tick();self.assertEqual(len(calls),1);self.assertEqual(claim.call_args.args[2],2)
            self.assertNotIn('晚餐',str(calls))
            validate.assert_called_once()
            self.assertEqual(receipt.call_args.args[-1]['outcome'],'accepted')
            native.reminder_profile(None);native.tick();native.dispose();native.tick()
            self.assertEqual(len(calls),1)

    def test_device_import_dates_units_retries_missing_manual_and_delete(self):
        at=(datetime.now(timezone.utc)-timedelta(days=1)).replace(microsecond=0)
        day=at.astimezone().date().isoformat()
        obs=dict(at=at.isoformat(),values=dict(sleep=[420,'min'],steps=[11000,'count'],pulse=[57,'bpm'],
            hrv=[.055,'s'],activeEnergy=[418.4,'kJ'],respiratoryRate=[14.5,'rpm'],completedWorkouts=[1,'count'],
            sleepQuality=[None,'score']))
        file=dict(source='测试设备',records=[obs,dict(obs,at=at.astimezone(timezone(timedelta(hours=8))).isoformat())])
        ident=self.store.write(self.db,2,'metrics','POST',None,dict(date=day,pulse=60,fatigue=6))['id']
        draft=device_data.preview(self.store,self.db,2,file)
        self.assertEqual((len(draft['rows']),draft['duplicates']),(7,7))
        self.assertEqual(device_data.status(self.db,2)['history'],[])
        result=device_data.apply(self.store,self.db,2,dict(file=file,token=draft['token'],confirm=True))
        self.assertEqual((result['saved'],result['skipped']),(6,1))
        read=lambda:self.store.records(self.db,2,'metrics')[0]
        self.assertEqual([read()[k] for k in ('pulse','sleep','hrv','activeEnergy','respiratoryRate','sleepQuality')],
                         [60,7,55,100,14.5,None])
        self.assertFalse(self.store.records(self.db,2,'workouts'))
        self.assertEqual(device_data.status(self.db,1)['history'],[])
        draft=device_data.preview(self.store,self.db,2,file)
        self.assertEqual(len(draft['rows']),1)
        device_data.apply(self.store,self.db,2,dict(file=file,token=draft['token'],confirm=True,overwrite=True))
        self.store.write(self.db,2,'metrics','PUT',ident,{'pulse':64})
        self.assertEqual(device_data.preview(self.store,self.db,2,file)['rows'],[])
        self.assertEqual(read()['pulse'],64)
        self.assertNotIn('pulse',[r['field'] for r in device_data.status(self.db,2)['history']])
        self.store.write(self.db,2,'metrics','DELETE',ident,{})
        self.assertEqual(device_data.status(self.db,2)['history'],[])
        self.assertEqual(len(device_data.preview(self.store,self.db,2,file)['rows']),7)

    def test_device_confirmation_bound_to_original_record_and_grant(self):
        at=(datetime.now(timezone.utc)-timedelta(days=3)).replace(microsecond=0)
        day=at.astimezone().date().isoformat()
        file=dict(source='离线样本',records=[dict(at=at.isoformat(),values={'pulse':[54,'bpm']})])
        def write(values):
            return self.store.write(self.db,2,'metrics','POST',None,dict(date=day,**values))['id']
        first=write(dict(pulse=64,fatigue=3))
        def preview():
            draft=device_data.preview(self.store,self.db,2,file)
            return dict(confirm=True,overwrite=True,file=file,token=draft['token'])
        def refuse(payload):
            with self.assertRaisesRegex(ValueError,'重新预览'):
                device_data.apply(self.store,self.db,2,payload)
            self.assertEqual(device_data.status(self.db,2)['history'],[])
            self.assertEqual(self.store.records(self.db,2,'metrics')[0]['pulse'],64)
        stale=preview()
        write(dict(pulse=65));write(dict(pulse=64))
        refuse(stale)
        stale=preview()
        self.store.write(self.db,2,'metrics','DELETE',first,{})
        write(dict(pulse=64,fatigue=3))
        refuse(stale)
        stale=preview()
        self.db.execute("INSERT INTO diary_consent VALUES(2,'sample','example',?)",(day,))
        self.db.execute("DELETE FROM diary_consent WHERE user_id=2")
        refuse(stale)
        fresh=preview()
        self.assertEqual(device_data.apply(self.store,self.db,2,fresh)['saved'],1)
        live=self.store.records(self.db,2,'metrics')[0]
        self.assertEqual((live['pulse'], live['fatigue']), (54,3))
        self.assertFalse(device_data.preview(self.store,self.db,2,file)['rows'])

    def test_stale_preview_invalid_vitals_and_trends(self):
        at=(datetime.now(timezone.utc)-timedelta(days=1)).replace(microsecond=0)
        file={'source':'设备','records':[{'at':at.isoformat(),'values':{'respiratoryRate':[15,'rpm']}}]}
        preview=device_data.preview(self.store,self.db,2,file)
        self.store.write(self.db,2,'metrics','POST',None,dict(date=at.astimezone().date().isoformat(),respiratoryRate=16))
        with self.assertRaises(ValueError):
            device_data.apply(self.store,self.db,2,dict(file=file,token=preview['token'],confirm=True,overwrite=True))
        self.assertEqual(local_agenda.overview(self.store,self.db,2)['trends'],[])
        for invalid in ([12,'ms'],[True,'rpm'],[-2,'rpm'],[120,'rpm']):
            file['records'][0]['values']['respiratoryRate']=invalid
            with self.assertRaises(ValueError):device_data.samples(file)
        rows=[dict(date=(date.today()-timedelta(days=i)).isoformat(),pulse=60+i) for i in range(10)]
        self.assertEqual(device_data.trends(rows,self.day)[0]['counts'],[3,7])


    def test_access_outside_window_and_duration_only_after_explicit_save(self):
        schedule.save(self.db,2,dict(notifyBed=True))
        self.assertFalse(local_agenda.overview(self.store,self.db,2)['schedule']['defaultDuration'])
        schedule.save(self.db,2,dict(duration=45))
        future=(date.today()+timedelta(days=40)).isoformat()
        schedule.add_busy(self.db,2,future,dict(start='16:00',end='18:00'))
        view=local_agenda.overview(self.store,self.db,2)
        self.assertEqual(view['busy'],[])
        self.assertEqual(len(view['otherBusy']),1)
        self.assertTrue(view['schedule']['defaultDuration'])
        with self.assertRaises(ValueError):local_agenda.remove(self.db,1,view['otherBusy'][0])
        local_agenda.remove(self.db,2,view['otherBusy'][0])
        self.assertEqual(schedule.busy(self.db,2,future),[])
        with self.assertRaises(ValueError):
            calendar_file.parse('BEGIN:VCALENDAR\nBEGIN:VFREEBUSY\nEND:VFREEBUSY\nEND:VCALENDAR')
        with self.assertRaises(ValueError):
            device_data.samples({'source':'运动手表','records':[{'at':'2020-01-01T10:00+08:70','values':{'steps':[50,'count']}}]})
