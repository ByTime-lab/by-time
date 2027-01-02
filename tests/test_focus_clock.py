"""Reopen on another window, lose a receipt and switch days using only an isolated db."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sqlite3

from backend import local_agenda, workout_sets
from backend.store import Store


class ActiveClock(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day = date.today().isoformat()
        cls.store = Store(Path(cls.enterClassContext(TemporaryDirectory()))/'clock.sqlite3')
        cls.empty = cls.enterClassContext(closing(sqlite3.connect(':memory:')))
        with closing(cls.store.connect()) as db:
            db.backup(cls.empty)

    def setUp(self):
        self.db = self.enterContext(closing(self.store.connect()))
        self.empty.backup(self.db)
        self.at = 10000000
        self.counter = 0
        self.enterContext(patch("backend.focus_clock.time", side_effect=lambda:self.at))
        with self.db:
            self.first = self.add(4)
            self.second = self.add(9)

    def add(self, exercise):
        return self.store.write(self.db,2,'workouts','POST',None,dict(
            date=self.day,exerciseId=exercise,reps=5,weight=95,sets=1,rest=120))['id']

    def state(self,uid=2,day=None):
        current = self.store.state(self.db,uid,day or self.day)
        return local_agenda.attach(self.db,uid,current)

    def read(self):
        return self.state()['focus']

    def start(self, status='active'):
        task = next(t for t in self.state()['agenda']['items'] if t['key']=='training')
        with self.db:
            local_agenda.update_task(self.db,2,self.day,dict(task='training',status=status,revision=task['revision']))

    def adjust(self,data):
        return local_agenda.dispatch(self.store,self.db,2,self.day,'POST','schedule/rest',data)

    def submit(self,ident,action='complete',**details):
        self.counter+=1
        rev=workout_sets.revision(self.db,2,self.store.records(self.db,2,'workouts'))
        cmd=dict(action=action,id=ident,requestId=f'focus-clock-{self.counter}',date=self.day,revision=rev,**details)
        with self.db:
            result=workout_sets.step(self.store,self.db,2,cmd)
        return result['id'],cmd

    def test_resume_and_replayed_save_do_not_restart_clock(self):
        self.assertIsNone(self.read())
        self.start()
        self.at+=50
        _,original=self.submit(self.first,reps=4,failedReps=1)
        focus=self.read()
        self.assertEqual(focus['restUntil']-focus['startedAt'],170)
        self.assertEqual(focus['lastId'],self.first)
        self.at+=18
        self.db=self.enterContext(closing(self.store.connect()))
        self.assertEqual(self.read(),focus)
        self.assertTrue(workout_sets.step(self.store,self.db,2,original)['alreadySaved'])
        self.assertEqual(self.read(),focus)
        self.submit(self.first,'correct',weight=92.5)
        self.assertEqual(self.read()['restUntil'],focus['restUntil'])
        self.assertEqual(self.read()['startedAt'],focus['startedAt'])
        self.submit(self.first,'correct',effort=8,reserve=1)
        self.submit(self.first,'correct',effort=None,reserve=None)
        record=next(w for w in self.state()['workouts'] if w['id']==self.first)
        self.assertEqual((record.get('effort'),record.get('reserve')),(None,None))
        self.assertIsNone(self.state(uid=1)['focus'])
        from backend import focus_clock
        self.assertIsNone(focus_clock.read(self.db,2,(date.today()+timedelta(days=1)).isoformat()))
        self.at+=130
        self.assertLess(self.read()['restUntil'],self.at)
        with self.assertRaises(ValueError):
            self.adjust(dict(action='extend',version=self.read()['version']))

    def test_rest_control_is_bound_to_the_previous_step(self):
        self.start()
        self.submit(self.first)
        old=self.read()
        command=dict(version=old['version'],action='extend')
        new=self.adjust(command)
        self.assertEqual(new['restUntil'],old['restUntil']+15)
        self.assertEqual(self.read(),new)
        for wrong in (command,{'action':'skip'},dict(command,version=new['version'],until=300)):
            with self.db,self.assertRaises(ValueError):
                self.adjust(wrong)
        skipped=self.adjust(dict(action='skip',version=new['version']))
        self.assertFalse(skipped['restUntil'])
        self.assertFalse(self.read()['restUntil'])
        self.submit(self.first,'undo')
        self.assertIsNone(self.read()['lastId'])
        self.assertEqual(self.state()['agenda']['exercise'],self.first)

    def test_other_window_and_new_grant_do_not_reuse_origin(self):
        self.start()
        self.submit(self.first)
        old=self.read()
        with self.db:
            self.store.write(self.db,2,'workouts','PUT',self.first,dict(reps=3))
        self.assertIsNone(self.read())
        with self.assertRaises(ValueError):
            self.adjust(dict(action='extend',version=old['version']))
        self.db.rollback()
        self.start()
        self.assertIsNotNone(self.read())
        with patch("backend.diary_guard.stamp",return_value="new-synthetic-grant"):
            self.assertIsNone(self.read())
        self.start('done')
        self.assertIsNone(self.read())

    def test_old_rest_window_cannot_complete_or_write_after_the_original_timer_was_skipped(self):
        self.start()
        self.submit(self.first)
        clock=self.read()
        command=dict(action='complete',id=self.second,date=self.day,requestId='synthetic-bench-2',
                     revision=workout_sets.revision(self.db,2,self.store.records(self.db,2,'workouts')),
                     focusVersion=clock['version'])
        with self.assertRaisesRegex(ValueError,'休息'):
            workout_sets.step(self.store,self.db,2,command)
        self.db.rollback()
        next_clock=self.adjust(dict(action='skip',version=clock['version']))
        with self.assertRaises(workout_sets.StaleWorkout):
            workout_sets.step(self.store,self.db,2,command)
        command['focusVersion']=next_clock['version']
        with self.db:
            workout_sets.step(self.store,self.db,2,command)
        self.assertTrue(workout_sets.step(self.store,self.db,2,command)['alreadySaved'])
        self.assertEqual(self.state()['agenda']['completed'],2)

    def test_only_explicit_start_gets_a_session_time(self):
        self.submit(self.first)
        self.assertIsNone(self.read())
        self.start()
        extra,_=self.submit(self.second, 'fail', failedReps=1)
        self.assertEqual(self.read()['lastId'],extra)
        self.assertEqual(self.state()['agenda']['exercise'],self.second)
        self.submit(extra,'undo')
        self.assertIsNone(self.read()['lastId'])
        self.assertFalse(self.read()['restUntil'])
        self.submit(self.second)
        self.assertIsNone(self.read())
        self.assertEqual(self.state()['agenda']['completed'],2)

    def test_readonly_receipt_cannot_write_or_revive_an_edited_set(self):
        self.start()
        start=self.state()
        body=dict(id=self.first,action="complete",weight=87.5,reps=4,failedReps=1,
                  requestId="focus-receipt-proof",date=self.day,revision=workout_sets.revision(self.db,2,start["workouts"]),
                  focusVersion=start["focus"]["version"])
        def probe(data,uid=2):
            writes=self.db.total_changes
            try:
                return workout_sets.step_receipt(self.store,self.db,uid,data)
            finally:
                self.assertEqual(self.db.total_changes,writes)
        self.assertEqual(probe(body),dict(found=False,requestId=body["requestId"]))
        with self.db:
            result=workout_sets.step(self.store,self.db,2,body)
        self.assertEqual(result["requestId"],body["requestId"])
        self.assertEqual(result["action"],"complete")
        self.assertEqual(result["date"],self.day)
        after=self.state()
        self.assertEqual(probe(body,1),dict(found=False,requestId=body["requestId"]))
        self.assertEqual(probe(body),{**result,"alreadySaved":True,"found":True})
        with self.assertRaises(workout_sets.StaleWorkout):
            probe({**body,"weight":90})
        self.assertEqual(self.state()["focus"],after["focus"])
        with patch("backend.diary_guard.stamp",return_value="new-synthetic-grant"):
            with self.assertRaises(workout_sets.StaleWorkout):
                probe(body)
        self.submit(self.first,"correct",weight=90)
        with self.assertRaises(workout_sets.StaleWorkout):
            probe(body)

    def test_failed_attempt_and_undo_readbacks_cannot_restore_a_removed_attempt(self):
        self.start()
        extra,attempt=self.submit(self.first,"fail",failedReps=1)
        saved=workout_sets.step_receipt(self.store,self.db,2,attempt)
        self.assertEqual((saved["sourceId"],saved["id"]),(self.first,extra))
        _,undo=self.submit(extra,"undo")
        with self.assertRaises(workout_sets.StaleWorkout):
            workout_sets.step_receipt(self.store,self.db,2,attempt)
        check=workout_sets.step_receipt(self.store,self.db,2,undo)
        self.assertEqual((check["id"],check["action"],check["found"]),(extra,"undo",True))
        self.assertEqual(self.state()["agenda"]["completed"],0)
        self.submit(self.first)
        with self.assertRaises(workout_sets.StaleWorkout):
            workout_sets.step_receipt(self.store,self.db,2,undo)

    def test_expired_focus_session_cannot_save_yesterday_by_retrying(self):
        before=self.state()
        yesterday=(date.today()-timedelta(days=1)).isoformat()
        with self.db:
            old=self.store.write(self.db,2,'workouts','POST',None,dict(
                date=yesterday,exerciseId=4,reps=5,weight=70,sets=1))['id']
        cmd=dict(id=old,action="complete",requestId="old-session-retry",date=yesterday,focusVersion=None,
                 revision=workout_sets.revision(self.db,2,self.state()["workouts"]))
        with self.assertRaises(workout_sets.StaleWorkout):
            workout_sets.step(self.store,self.db,2,cmd)
        self.assertFalse(workout_sets.step_receipt(self.store,self.db,2,cmd)["found"])
        self.assertEqual(self.state()["agenda"]["completed"],before["agenda"]["completed"])
        # History is still editable from the calendar.
        del cmd["focusVersion"]
        self.assertTrue(workout_sets.step(self.store,self.db,2,cmd)["ok"])
