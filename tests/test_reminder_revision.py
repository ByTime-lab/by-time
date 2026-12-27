"""Local schedule revisions, simulated wall clocks and isolated SQLite only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import daily_tasks, diary_records, local_agenda, meal_plans, reminders, schedule
from backend.store import Store
from desktop_reminders import DesktopReminders


class ReminderRevisions(TestCase):
    day = '2024-03-13'
    tomorrow = '2024-03-14'

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(folder) / 'alarms.sqlite3')
        self.db = self.enterContext(closing(self.store.connect()))
        schedule.save(self.db, 2, dict(training='16:40', notifyTraining=True))
        self.work = self.store.write(self.db, 2, 'workouts', 'POST', None, dict(
            exerciseId=1, date=self.day, sets=3, reps=4, weight=63, completedSets=0))['id']

    def at(self, clock, day=None):
        return datetime.fromisoformat((day or self.day)+'T'+clock)

    def claim(self, clock, day=None):
        return reminders.claim(self.store, self.db, 2, self.at(clock, day))

    def alter(self, event, action, clock='16:25'):
        return reminders.change(self.store, self.db, 2, {**event, 'action':action}, self.at(clock))

    def sync(self, value, day=None):
        diary_records.apply_day(self.store, self.db, 2, day or self.day,
                                [dict(kind='slot', id='training', value=value)], False)

    def receipt(self, event, outcome='accepted', clock='16:25'):
        return reminders.receipt(self.store, self.db, 2, {**event, 'outcome':outcome}, self.at(clock))

    def current(self, clock='16:25'):
        return next(e for e in reminders.events(self.store, self.db, 2, self.at(clock))
                    if e['task']=='training' and e['date']==self.day)

    def test_claim_then_snooze_then_edit_slot(self):
        prior = self.claim('16:25')
        self.alter(prior, 'later')
        daily_tasks.update(self.db, 2, self.day, dict(task='training', clock='18:50'))
        self.assertIsNone(self.claim('16:35'))
        self.assertEqual(self.claim('18:35')['at'], self.day+'T18:35')
        self.assertIsNone(self.claim('18:35'))

    def test_clock_preference_after_first_claim(self):
        self.assertIsNotNone(self.claim('16:25'))
        schedule.save(self.db, 2, dict(training='17:10'))
        self.assertIsNotNone(self.claim('16:55'))

    def test_sync_repeated_and_twice_rescheduled(self):
        first = self.claim('16:25')
        self.alter(first, 'later')
        for clock in ['17:10','18:50','18:50']:
            self.sync(dict(clock=clock))
        self.assertIsNone(self.claim('16:35'))
        self.assertIsNone(self.claim('16:55'))
        self.assertIsNotNone(self.claim('18:35'))
        self.sync(dict(clock='18:50'))
        self.assertIsNone(self.claim('18:35'))

    def test_removed_slot_reverts_to_default_without_old_snooze(self):
        self.sync(dict(clock='15:00'))
        self.alter(self.claim('14:45'), 'later', '14:45')
        self.sync(None)
        self.assertIsNone(self.claim('14:55'))
        self.assertIsNotNone(self.claim('16:25'))

    def test_moved_day_skips_old_reminder_and_deleted_plan_stops_new_one(self):
        self.alter(self.claim('16:25'), 'later')
        self.store.write(self.db, 2, 'workouts', 'PUT', self.work, dict(date=self.tomorrow))
        self.sync(dict(clock='15:20'), self.tomorrow)
        self.assertIsNone(self.claim('16:35'))
        self.assertEqual(self.claim('15:05', self.tomorrow)['date'], self.tomorrow)
        self.store.write(self.db, 2, 'workouts', 'DELETE', self.work, {})
        self.assertFalse(reminders.events(self.store, self.db, 2, self.at('15:06', self.tomorrow)))

    def test_edit_before_any_claim_control(self):
        self.sync(dict(clock='18:50'))
        self.assertIsNone(self.claim('16:25'))
        self.assertIsNotNone(self.claim('18:35'))

    def test_stale_banner_cannot_change_revised_slot(self):
        event = self.claim('16:25')
        self.sync(dict(clock='17:10'))
        with self.assertRaises(ValueError):
            self.alter(event, 'later', '16:27')

    def test_manual_planned_never_restarts_partial_training(self):
        self.store.write(self.db, 2, 'workouts', 'PUT', self.work, dict(completedSets=1))
        self.sync(dict(clock='16:40', status='planned'))
        self.assertIsNone(self.claim('16:25'))

    def test_schedule_preference_is_conditional_and_keeps_overridden_task(self):
        self.sync(dict(clock='16:40'))
        self.receipt(self.claim('16:25'))
        self.db.commit()
        saved = local_agenda.dispatch(self.store, self.db, 2, self.day, 'GET','schedule',{})
        schedule.save(self.db, 2, dict(training='18:10', revision=saved['revision']))
        self.assertIsNone(self.claim('16:26'))
        with self.assertRaises(ValueError):
            schedule.save(self.db, 2, dict(training='19:40',revision=saved['revision']))
        self.assertEqual(schedule.settings(self.db, 2)['training'], '18:10')
        self.assertEqual(self.current()['status'], 'accepted')

    def test_clock_changed_away_and_back_discards_old_snooze(self):
        self.alter(self.claim('16:25'), 'later')
        before = self.current()
        self.sync(dict(clock='17:05'))
        self.sync(dict(clock='16:40'))
        self.assertNotEqual(before['revision'], self.current()['revision'])
        self.assertEqual(self.claim('16:26')['at'], self.day+'T16:25')
        self.assertIsNone(self.claim('16:35'))

    def test_cancelled_or_skipped_task_does_not_revive(self):
        self.alter(self.claim('16:25'), 'cancel')
        self.sync(dict(clock='18:05'))
        self.assertIsNone(self.claim('17:50'))
        self.assertEqual(self.current('17:50')['status'],'cancel')
        self.alter(self.current('17:50'), 'restore', '17:50')
        self.alter(self.claim('17:50'), 'skip', '17:50')
        self.assertIsNone(self.claim('17:51'))
        self.assertEqual(self.store.records(self.db, 2, 'workouts')[0]['completedSets'],0)
        self.assertEqual(self.db.execute("SELECT status FROM daily_tasks WHERE user_id=2").fetchone()[0],'skipped')

    def test_revising_a_pending_status_cannot_overwrite_a_new_completion(self):
        stale = self.current()['taskRevision']
        self.store.write(self.db, 2, 'workouts', 'PUT', self.work, dict(completedSets=3))
        with self.assertRaises(ValueError):
            daily_tasks.update(self.db, 2, self.day, dict(task='training', clock='17:05', revision=stale))
        self.assertIsNone(self.claim('16:25'))
        self.assertEqual(self.store.records(self.db, 2, 'workouts')[0]['completedSets'],3)

    def test_receipt_is_bound_to_owner_claim_attempt_and_slot(self):
        event = self.claim('16:25')
        self.assertEqual((event['status'], event['channel'], event['attempts']), ('claimed','web',1))
        self.assertNotIn('claimId', self.current())
        for bad in (dict(claimId='missing'), dict(revision='old'), dict(task='bed'), dict(date=self.tomorrow)):
            with self.assertRaises(ValueError):
                self.receipt({**event, **bad})
        with self.assertRaises(ValueError):
            reminders.receipt(self.store, self.db, 1, dict(event, outcome='accepted'), self.at('16:25'))
        accepted = self.receipt(event)
        self.assertEqual(accepted['status'], 'accepted')
        self.assertEqual(accepted, self.receipt(event))
        with self.assertRaises(ValueError):
            self.receipt(event, 'failed')
        self.alter(accepted, 'dismiss')
        self.assertEqual(self.current()['status'], 'dismissed')
        self.assertFalse(self.db.execute('SELECT 1 FROM daily_tasks WHERE user_id=2').fetchone())
        self.assertFalse(self.claim('16:26'))

    def test_snooze_does_not_change_task_and_waits_full_ten_minutes(self):
        first = self.claim('16:25:39')
        self.alter(first, 'later', '16:25:39')
        with self.assertRaises(ValueError):
            self.alter(first, 'later', '16:26')
        self.assertIsNone(self.claim('16:35:38'))
        second = self.claim('16:35:39')
        self.assertEqual(second['startAt'], first['startAt'])
        self.assertEqual(second['scheduledAt'], first['scheduledAt'])
        self.assertEqual(second['taskRevision'], first['taskRevision'])
        self.assertNotEqual(second['claimId'], first['claimId'])
        self.assertIsNone(self.db.execute('SELECT clock FROM daily_tasks WHERE user_id=2').fetchone())
        self.alter(second, 'cancel', '16:35:40')
        self.assertEqual(self.current('16:36')['status'],'cancel')

    def test_cannot_confirm_old_claim_after_disable_reschedule_or_completion(self):
        old = self.claim('16:25')
        schedule.save(self.db, 2, dict(notifyTraining=False))
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, 2, old, self.at('16:26'))
        with self.assertRaises(ValueError):
            self.receipt(old)
        schedule.save(self.db, 2, dict(notifyTraining=True))
        self.sync(dict(clock='17:10'))
        with self.assertRaises(ValueError):
            self.receipt(old)
        new = self.claim('16:55')
        self.store.write(self.db, 2, 'workouts', 'PUT', self.work, dict(completedSets=1))
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, 2, new, self.at('16:55'))
        self.assertIsNone(self.claim('16:55'))

    def test_lost_receipt_unknown_across_restart_and_no_duplicate(self):
        event = self.claim('16:25')
        self.db.commit()
        restarted = Store(self.store.path)
        with closing(restarted.connect()) as other, other:
            self.assertIsNone(reminders.claim(restarted, other, 2, self.at('16:27'), 'tray'))
            self.assertEqual(reminders.events(restarted, other, 2, self.at('16:27'))[0]['status'], 'unknown')
        with self.assertRaises(ValueError):
            self.receipt(event, clock='16:27')
        self.assertFalse(reminders.events(self.store, self.db, 2, self.at('16:36')))

    def test_explicit_failure_retry_backoff_and_limit(self):
        first = self.claim('16:25')
        one = self.receipt(first, 'failed')
        self.assertEqual((one['status'],one['retryAt']),('failed',self.day+'T16:25:30'))
        self.assertIsNone(self.claim('16:25:29'))
        second = self.claim('16:25:30')
        self.assertNotEqual(first['claimId'], second['claimId'])
        with self.assertRaises(ValueError):
            self.receipt(first)
        two = self.receipt(second, 'failed','16:25:30')
        self.assertEqual(two['retryAt'],self.day+'T16:27:30')
        self.assertIsNone(self.claim('16:27:29'))
        third = self.claim('16:27:30')
        done = self.receipt(third, 'failed','16:27:30')
        self.assertIsNone(done['retryAt'])
        self.assertEqual(done['attempts'],3)
        self.assertIsNone(self.claim('16:32'))

    def test_grace_and_quiet_do_not_blast_after_resume(self):
        schedule.save(self.db, 2, dict(quietFrom='16:21',quietTo='16:27'))
        self.assertIsNone(self.claim('16:25'))
        self.assertIsNone(self.claim('16:28'))
        self.assertIsNone(self.claim('16:36'))
        schedule.save(self.db, 2, dict(quietFrom='00:00',quietTo='00:00'))
        self.assertIsNone(self.claim('16:35:01'))
        near_end = self.claim('16:34:48')
        self.assertIsNone(self.receipt(near_end, 'failed','16:34:48')['retryAt'])
        self.assertIsNone(self.claim('16:35'))

    def test_today_only_mute_and_midnight_service_day(self):
        schedule.save(self.db, 2, dict(notifyBed=True, bed='00:24', quietFrom='00:00',quietTo='00:00'))
        reminders.mute(self.db, 2, dict(date=self.day,muted=True), self.at('16:20'))
        self.assertIsNone(self.claim('16:25'))
        self.assertIsNone(self.claim('23:54'))
        self.assertIsNone(self.claim('00:02',self.tomorrow))
        self.assertEqual(self.claim('23:54',self.tomorrow)['task'],'bed')
        self.assertFalse(reminders.muted(self.db, 1, self.day))
        with self.assertRaises(ValueError):
            reminders.mute(self.db, 2, dict(date=self.day,muted=False), self.at('09:00',self.tomorrow))
        self.assertFalse(self.db.execute("SELECT 1 FROM daily_tasks WHERE user_id=2").fetchone())

    def test_offset_changes_do_not_repeat_a_wall_clock_claim(self):
        east = self.at('16:25').replace(tzinfo=timezone(timedelta(hours=9)))
        west = east.replace(tzinfo=timezone(timedelta(hours=-3)))
        event = reminders.claim(self.store, self.db, 2, east)
        self.assertEqual(event['date'], self.day)
        self.assertIsNone(reminders.claim(self.store, self.db, 2, west))

    def test_empty_meal_and_recovery_only_without_known_facts(self):
        schedule.save(self.db, 2, dict(notifyMeal=True, notifyRecovery=True))
        self.assertEqual(self.claim('07:00')['task'], 'recovery')
        self.assertEqual(self.claim('07:30')['label'], '早餐还没记录')
        self.store.write(self.db, 2, 'metrics','POST',None,dict(date=self.tomorrow, sleep=0))
        self.store.write(self.db, 2, 'meals','POST',None,dict(date=self.tomorrow, name='早餐',
                         dishes=[dict(name='测试餐')]))
        self.assertIsNone(self.claim('07:00',self.tomorrow))
        self.assertIsNone(self.claim('07:30',self.tomorrow))

    def test_planned_meal_time_and_status_match_checklist(self):
        schedule.save(self.db, 2, dict(notifyMeal=True))
        plan = dict(items=[dict(foodId=1, grams=75)],status='planned', start='12:36')
        meal_plans.set_plan(self.db, 2, self.day, 'lunch', plan)
        self.assertIsNone(self.claim('12:00'))
        self.assertEqual(self.claim('12:36')['task'], 'lunch')
        plan.update(status='skipped',start='12:55')
        meal_plans.set_plan(self.db, 2, self.day, 'lunch', plan)
        self.assertIsNone(self.claim('12:55'))
        slot = next(r for r in local_agenda.day_tasks(self.store,self.db,2,self.day)['items'] if r['key']=='lunch')
        self.assertEqual((slot['time'],slot['status']), ('12:55','skipped'))
        self.assertFalse(self.store.records(self.db, 2,'meals'))

    def test_competing_tabs_and_tray_only_one_receives_claim(self):
        self.db.commit()
        gate = Barrier(3)
        def compete(channel):
            with closing(self.store.connect()) as db,db:
                gate.wait(timeout=10)
                return reminders.claim(self.store,db,2,self.at('16:25'),channel)
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(compete, ['web','web','tray']))
        winner, = [e for e in replies if e]
        self.assertEqual(self.receipt(winner)['status'],'accepted')
        self.assertIsNone(self.claim('16:26'))

    def test_legacy_receipt_migration_is_idempotent(self):
        self.db.execute("INSERT INTO reminder_state VALUES(?,?,?,?,?)",
                        (2,self.day,'training',self.day+'T16:25','sent'))
        self.db.commit()
        for _ in range(2):
            Store(self.store.path)
            self.assertEqual(self.current()['status'],'unknown')
        self.assertIsNone(self.claim('16:25'))
        self.sync(dict(clock='18:30'))
        self.assertEqual(self.claim('18:15')['status'],'claimed')

    def test_mock_tray_exception_recovery_and_private_content(self):
        self.db.commit()
        calls=[]
        def simulated(*args):
            calls.append(args)
            if len(calls)==1:
                raise RuntimeError('模拟渠道私密报错不应出现在日志')
        tray=SimpleNamespace(active=True, quitting=False, form=SimpleNamespace(Visible=False),
                             icon=SimpleNamespace(ShowBalloonTip=simulated),
                             forms=SimpleNamespace(ToolTipIcon=SimpleNamespace(Info=1)))
        bridge=DesktopReminders(self.store,SimpleNamespace(_local=lambda task:task()))
        bridge.test_sink=False
        bridge.tray=tray
        bridge.reminder_profile('personal')
        at=self.at('16:25')
        with patch('backend.reminders.datetime',wraps=datetime) as clock:
            clock.now.return_value=at
            with self.assertLogs('desktop_reminders','WARNING') as logs:
                bridge.tick()
            self.assertNotIn('模拟渠道私密报错',str(logs.output))
            self.assertEqual(self.current()['status'],'failed')
            clock.now.return_value=at+timedelta(seconds=31)
            tray.quitting=True
            bridge.tick()
            self.assertEqual(len(calls),1)
            tray.quitting=False
            bridge.tick()
            bridge.tick()
            self.assertEqual(len(calls),2)
            self.assertNotIn('训练',str(calls))
            self.assertEqual(self.current()['status'],'accepted')
            bridge.dispose()
            clock.now.return_value=at+timedelta(minutes=2)
            bridge.tick()
            self.assertEqual(len(calls),2)

    def tray_clicks(self, simultaneous):
        if simultaneous:
            schedule.save(self.db, 2, dict(notifyMeal=True, lunch='16:25'))
        self.db.commit()
        scripts=[]
        origin='http://127.0.0.1:1/'
        webview=SimpleNamespace(Source=SimpleNamespace(GetLeftPart=lambda _:origin),
                                 CoreWebView2=SimpleNamespace(ExecuteScriptAsync=scripts.append))
        companion=SimpleNamespace(_local=lambda task:task(),closed=False,url=origin,
                                  host=SimpleNamespace(webview=webview),_path_part=lambda:None)
        bridge=DesktopReminders(self.store,companion)
        bridge.test_sink=True
        bridge.tray=SimpleNamespace(active=True, quitting=False, restore=lambda:None,
                                    form=SimpleNamespace(Visible=False))
        bridge.reminder_profile('personal')
        with patch('backend.reminders.datetime',wraps=datetime) as clock:
            clock.now.return_value=self.at('16:25')
            bridge.tick()
            bridge.tick()
            self.assertEqual(len(reminders.history(self.db,2,self.at('16:25'))), 2 if simultaneous else 1)
        return bridge,scripts

    def test_ambiguous_tray_clicks_never_open_the_latest_task_as_if_identified(self):
        bridge,scripts=self.tray_clicks(True)
        bridge.open_last()
        bridge.open_last()
        bridge.open_last()
        self.assertEqual(len(scripts),2)
        for script in scripts:
            self.assertIn('"review"',script)
            self.assertNotIn('"task"',script)
            self.assertNotIn('"revision"',script)

    def test_single_tray_click_opens_correct_task_once_without_claim_identifier(self):
        bridge,scripts=self.tray_clicks(False)
        bridge.open_last()
        bridge.open_last()
        self.assertEqual(len(scripts),1)
        self.assertIn(self.day,scripts[0])
        self.assertIn('"training"',scripts[0])
        self.assertNotIn('claimId',scripts[0])

    def test_old_profile_notification_is_discarded_even_when_clicking_after_switching_back(self):
        bridge,scripts=self.tray_clicks(False)
        bridge.reminder_profile('demo')
        bridge.reminder_profile('personal')
        bridge.open_last()
        self.assertEqual(scripts,[])

    def test_click_review_returns_only_reminder_status_and_current_slots(self):
        self.tray_clicks(True)
        with patch('backend.reminders.datetime', wraps=datetime) as clock:
            clock.now.return_value=self.at('16:25')
            data = local_agenda.dispatch(self.store,self.db,2,self.day,'GET','reminders/history',{})
            self.assertEqual(set(data), {'events','deliveries'})
            self.assertEqual({r['task'] for r in data['deliveries']}, {'training','lunch'})
            self.assertNotIn('claimId', str(data))
            self.assertNotIn('weight', str(data))
            other = local_agenda.dispatch(self.store,self.db,1,self.day,'GET','reminders/history',{})
            self.assertFalse(other['deliveries'])

    def test_wake_time_and_legacy_meal_alias_already_logged(self):
        schedule.save(self.db,2,dict(notifyRecovery=True, notifyMeal=True))
        self.store.write(self.db, 2, 'metrics','POST',None,dict(date=self.day,bedtime='23:42',wakeTime='06:37'))
        self.store.write(self.db, 2, 'meals','POST',None,dict(date=self.day, name='早饭',
                         dishes=[dict(name='测试餐')]))
        self.assertIsNone(self.claim('07:00'))
        self.assertIsNone(self.claim('07:30'))

    def test_cancelled_slot_does_not_recover_stale_snooze_after_clock_change(self):
        plan = dict(items=[dict(foodId=1,grams=52)], status='planned', start='12:22')
        schedule.save(self.db,2,dict(notifyMeal=True))
        meal_plans.set_plan(self.db,2,self.day,'lunch',plan)
        self.alter(self.claim('12:22'),'later','12:22')
        meal_plans.set_plan(self.db,2,self.day,'lunch',dict(plan,start='12:38'))
        meal_plans.set_plan(self.db,2,self.day,'lunch',plan)
        self.assertIsNotNone(self.claim('12:23'))
        self.assertIsNone(self.claim('12:32'))

    def test_no_delivery_of_old_or_unverified_channel_messages(self):
        old = self.claim('16:25')
        self.assertTrue(reminders.validate(self.store,self.db,2,old,self.at('16:25')))
        with self.assertRaises(ValueError):
            reminders.validate(self.store,self.db,2,dict(old, claimId='wrong'),self.at('16:25'))
        with self.assertRaises(ValueError):
            reminders.validate(self.store,self.db,2,old,self.at('16:24'))

    def test_failed_attempt_is_training_evidence(self):
        self.store.write(self.db, 2, 'workouts','POST',None,dict(date=self.day,
                         exerciseId=2, sets=1, reps=1, failed=True, weight=53))
        self.assertIsNone(self.claim('16:25'))

    def test_previous_misses_are_inspectable_without_personal_identifiers(self):
        attempt = self.claim('16:25')
        self.receipt(attempt,'failed')
        self.assertEqual(reminders.events(self.store,self.db,2,self.at('16:40')),[])
        old, = reminders.history(self.db,2,self.at('16:40'))
        self.assertEqual(old['status'],'failed')
        self.assertNotIn('claimId', old)
        self.assertNotIn('user_id',old)
        self.assertNotIn('weight',str(old))
        self.assertFalse(reminders.history(self.db,1,self.at('16:40')))
        self.assertFalse(reminders.history(self.db,2,self.at('16:40','2024-03-22')))
