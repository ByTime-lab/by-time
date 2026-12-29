"""Synthetic training sets. A missed repetition does not erase the repetitions before it."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import daily_tasks, diary_records, workout_sets, workout_summary
from backend.store import Store, prepare_workout
from test_diary_step_interleave import Desktop

TODAY = date.today().isoformat()


class AttemptDetails(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.store = Store(root / "attempts.sqlite3")
        cls.other = Store(root / "another.sqlite3")
        cls.empty = cls.enterClassContext(closing(sqlite3.connect(":memory:")))
        with closing(cls.store.connect()) as master:
            master.backup(cls.empty)

    def setUp(self):
        self.db = self.enterContext(closing(self.store.connect()))
        self.empty.backup(self.db)
        self.request = 0

    def rows(self):
        return self.store.records(self.db, 2, "workouts")

    def plan(self, **extra):
        with self.db:
            return self.store.write(self.db, 2, "workouts", "POST", None,
                {**dict(exerciseId=1, date=TODAY, sets=3, reps=5, weight=95), **extra})["id"]

    def submit(self, ident, action, **patch):
        self.request += 1
        rev = workout_sets.revision(self.db, 2, self.rows())
        cmd = dict(id=ident, action=action, date=TODAY, revision=rev, requestId=f"synthetic-step-{self.request}", **patch)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            result = workout_sets.step(self.store, self.db, 2, cmd)
        with self.db:
            self.assertTrue(workout_sets.step(self.store, self.db, 2, cmd)["alreadySaved"])
        return result["id"]

    def test_plan_is_not_a_measured_pause_or_an_effort_report(self):
        from backend.diary_records import work_wire
        from backend import day_fit
        for n in (1,3):
            with self.subTest(n=n):
                ident=self.plan(sets=n,rest=240,effort=7,effortMax=8,reserve=2)
                self.submit(ident,"complete")
                row=next(w for w in self.rows() if w["id"]==ident)
                self.assertEqual(row["planRestSeconds"],240)
                self.assertEqual((row["sets"],row["completedSets"]),(1,1))
                self.assertFalse(any(row.get(k) is not None for k in ("rest","effort","effortMax","reserve")))
                self.assertFalse(set(work_wire(row,False)) & {"rpe","rpeMax","rir","restSeconds","planRestSeconds"})
                if n>1:
                    group=[w for w in self.rows() if w.get("setGroup")==row["setGroup"]]
                    self.assertEqual([w.get("rest") for w in group],[None,240,240])
                    self.assertEqual(day_fit.fit(group,12)["seconds"],540)
                self.submit(ident,"correct",effort=9,reserve=1)
                corrected=next(w for w in self.rows() if w["id"]==ident)
                self.assertEqual((corrected["planRestSeconds"],corrected["effort"],corrected["reserve"]),(240,9,1))
                self.submit(ident,"undo")
                original=next(w for w in self.rows() if w["id"]==ident)
                self.assertEqual((original["rest"],original["effort"],original["effortMax"],original["reserve"]),(240,7,8,2))
                self.assertNotIn("planRestSeconds",original)

    def test_failed_attempt_retains_only_the_declared_plan_rest(self):
        ident=self.plan(sets=1,rest=0)
        self.submit(ident,"fail")
        failure=next(w for w in self.rows() if w.get("failed"))
        self.assertIsNone(failure["rest"])
        self.assertEqual(failure["planRestSeconds"],0)
        self.submit(failure["id"],"undo")
        self.assertEqual(self.rows()[0]["rest"],0)

    def test_resume_partial_legacy_row_does_not_invent_the_latest_ratings(self):
        from backend import strength_history
        first=self.plan(sets=4,completedSets=2,rest=240,effort=9,reserve=1,fatigue=8,pain="左侧",side="left")
        with self.db:
            key=diary_records.local_key(self.db,2,"work",first)
        third=self.submit(first,"complete",weight=95,reps=5)
        self.assertNotEqual(first,third)
        before,earlier,last,pending=self.rows()
        self.assertEqual(diary_records.local_id(self.db,2,"work",key),first)
        self.assertEqual((before["id"],last["id"]),(first,third))
        for item in (before,earlier):
            self.assertEqual((item["rest"],item["effort"],item["reserve"],item["fatigue"],item["pain"]),
                             (240,9,1,8,"左侧"))
        self.assertEqual((pending["completedSets"],pending["rest"]),(0,240))
        self.assertFalse(any(last.get(k) is not None for k in ("rest","effort","effortMax","reserve","fatigue")))
        self.assertEqual((last["planRestSeconds"],last["pain"],last["side"]),(240,"","left"))
        report=strength_history.query(self.db,2,self.store,dict(exerciseId=1,kind="last",side="left"))["session"]
        self.assertEqual((report["sets"],report["volume"]),(3,1425))
        self.assertEqual([b["recordIds"] for b in report["blocks"]],[[first,earlier["id"]],[third],[pending["id"]]])
        self.assertEqual([(b["sets"],b["effort"]) for b in report["blocks"]],[(2,9),(1,None),(0,None)])
        self.submit(third,"undo")
        self.assertEqual(self.rows()[:2],[before,earlier])
        self.assertEqual(self.rows()[2]["completedSets"],0)
        self.submit(third,"complete",weight=97.5,reps=4,failedReps=1,effort=9.5)
        retried=self.rows()[2]
        self.assertEqual((retried["effort"],retried["failedReps"],retried["reserve"],retried["fatigue"]),
                         (9.5,1,None,None))
        self.assertEqual(self.rows()[:2],[before,earlier])

    def test_partial_rating_or_zero_rest_is_not_reused_as_a_report(self):
        for detail,value in (("effort",8),("reserve",0),("rest",0),("fatigue",7),("pain","右肩")):
            with self.subTest(detail=detail):
                first=self.plan(completedSets=1,**{detail:value})
                second=self.submit(first,"complete",reps=5)
                self.assertNotEqual(first,second)
                by_id={w["id"]:w for w in self.rows()}
                self.assertEqual(by_id[first][detail],value)
                self.assertIn(by_id[second][detail],(None,""))

    def test_linked_aggregate_cannot_send_an_unconfirmed_split_suffix(self):
        peer=Desktop(self,self.other,{})
        peer.journal.features["attemptDetails"]="explicit/1"
        original=dict(name="平板卧推",phase="正式",kg=95,reps=5,sets=4,measure="reps",
                      completedSets=2,rpe=9,rir=1,restSeconds=240,side="left")
        peer.journal.change("work","old-press",original)
        self.assertEqual(peer.sync()["incoming"],1)
        self.db,self.store=peer.db,peer.store
        first,=self.rows()
        key=diary_records._linked_key(self.db,2,"work",first["id"])
        peer.journal.change("work","old-press",dict(original,kg=100))
        for action,fields in (("complete",dict(weight=97.5,reps=5)),("complete",dict(reps=5)),
                              ("correct",dict(setNumber=2,weight=90)),("replace",dict(exerciseId=9))):
            with self.subTest(action=action,fields=fields):
                with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"):
                    self.submit(first["id"],action,**fields)
                self.assertEqual(self.rows(),[first])
        edit=workout_sets.preview(self.store,self.db,2,TODAY,4,"record",first["id"])
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"),self.db:
            workout_sets.save(self.store,self.db,2,dict(date=TODAY,kind="record",exerciseId=4,
                revision=edit["revision"],editId=first["id"],rows=edit["rows"],requestId="aggregate-bulk"))
        result=peer.sync()
        self.assertEqual((result["outgoing"],result["incoming"],result["conflicts"]),(0,1,[]))
        self.assertEqual(diary_records.local_id(self.db,2,"work",key),first["id"])
        row,=self.rows()
        self.assertEqual((row["weight"],row["sets"],row["completedSets"],row["side"]),(100,4,2,"left"))
        self.assertEqual(peer.journal.records()["records"],{("work","old-press"):dict(original,kg=100)})

    def test_partial_upload_ack_loss_protects_original_but_not_independent_local_sets(self):
        from backend import diary_auto
        pc=Desktop(self,self.other,{})
        pc.journal.features.pop("checkBatch")
        self.db,self.store=pc.db,pc.store
        first=self.plan(completedSets=1,rest=90)
        def lost(q):
            result=pc.journal(q)
            if q["action"]=="upload":
                raise diary_auto.LinkError("offline")
            return result
        with self.assertRaisesRegex(diary_auto.LinkError,"offline"):
            pc.sync(send=lost)
        self.assertIsNone(self.db.execute("SELECT 1 FROM diary_base WHERE kind='work'").fetchone())
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"):
            self.submit(first,"complete",reps=5,weight=105)
        self.assertEqual(len(self.rows()),1)
        other=self.plan(exerciseId=9,completedSets=1,rest=60)
        self.assertNotEqual(self.submit(other,"complete",weight=40,reps=8),other)
        self.assertFalse(pc.sync()["invalid"])
        self.assertFalse(pc.sync()["outgoing"])
        original,=[v for v in pc.journal.records()["records"].values() if v["name"]==self.rows()[0]["name"]]
        self.assertEqual((original["completedSets"],original["sets"],original["kg"]),(1,3,95))

    def test_manual_confirmation_locks_only_the_shared_multi_group_entry(self):
        import test_diary_sync as manual
        bridge=manual.Sync()
        bridge.db,bridge.store=self.db,self.store
        bridge.bind()
        first=self.plan(sets=3,completedSets=1,effort=9)
        single=self.plan(exerciseId=9,sets=1,rest=90)
        bridge.preview()
        bridge.send()
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"):
            self.submit(first,"correct",setNumber=1,weight=105)
        bridge.ack()
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"):
            self.submit(first,"complete",weight=95)
        self.assertEqual(self.submit(single,"complete",weight=45),single)
        self.assertEqual([(w["sets"],w["completedSets"],w["weight"]) for w in self.rows()],[(3,1,95),(1,1,45)])

    def test_old_peer_plan_requires_atomic_split_but_plain_count_can_advance(self):
        pc=Desktop(self,self.other,{})
        pc.journal.features.pop("trainingSteps")
        pc.journal.change("work","legacy-only",dict(name="平板卧推",kg=95,reps=5,sets=3,measure="reps",
                                                      phase="正式",completedSets=0))
        self.assertEqual(pc.sync()["incoming"],1)
        self.db,self.store=pc.db,pc.store
        ident=self.rows()[0]["id"]
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"合并"):
            self.submit(ident,"complete",weight=105,reps=5)
        self.assertEqual(self.submit(ident,"complete",weight=95,reps=5),ident)
        self.assertEqual(pc.sync()["outgoing"],1)
        self.assertEqual(pc.journal.records()["records"]["work","legacy-only"]["completedSets"],1)
        self.assertEqual(len(pc.journal.records()["records"]),1)

    def test_pending_form_and_first_attempt_never_copy_symptoms_to_future_sets(self):
        ident=self.plan(sets=3,rest=120,effort=8,effortMax=9,fatigue=7,pain="手腕")
        entry=workout_sets.preview(self.store,self.db,2,TODAY,1,"record",ident)
        self.assertEqual([(w.get("fatigue"),w.get("pain")) for w in entry["rows"]],[(7,"手腕"),(None,None),(None,None)])
        self.submit(ident,"complete",reps=5)
        first,second,third=self.rows()
        self.assertEqual((first["fatigue"],first["pain"]),(7,"手腕"))
        for pending in (second,third):
            self.assertEqual((pending["fatigue"],pending["pain"],pending["rest"]),(None,"",120))
        self.submit(second["id"],"complete",reps=5)
        self.assertEqual((self.rows()[1]["fatigue"],self.rows()[1]["pain"]),(None,""))

    def test_last_rep_failed_correction_preserves_siblings_and_volume(self):
        first = self.plan()
        self.submit(first, "complete")
        second = self.submit(first, "complete", reps=4, failedReps=1, effort=9.5, reserve=0)
        third = self.rows()[2]["id"]
        self.submit(third, "complete")
        rows = self.rows()
        self.assertEqual([(r["reps"],r.get("failedReps"),r["volume"]) for r in rows],
                         [(5,None,475),(4,1,380),(5,None,475)])
        self.assertEqual(workout_summary.load_totals(rows)["volume"],1330)
        self.assertEqual(rows[1]["reserve"],0)
        self.assertIsNone(rows[1]["e1rm"])
        self.assertEqual(self.submit(second,"correct",weight=90, reps=4,failedReps=1),second)
        after=self.rows()
        self.assertEqual((after[0],after[2]),(rows[0],rows[2]))
        self.assertEqual(workout_summary.load_totals(after)["volume"],1310)
        self.assertEqual(after[1]["effort"],9.5)
        self.assertIn("未完成 1 次",workout_summary.movements(after)[0]["runs"][1]["detail"])
        self.submit(second,"correct",reps=5,failedReps=0)
        self.assertNotIn("failedReps",self.rows()[1])
        self.assertEqual(self.rows()[2],rows[2])

    def test_zero_success_adds_attempt_no_credit_or_plan_loss_then_undo(self):
        plan = self.plan(sets=1)
        attempt = self.submit(plan,"fail",weight=100,failedReps=1)
        self.assertNotEqual(attempt,plan)
        self.assertEqual(self.rows()[0]["weight"],95)
        self.assertEqual(self.rows()[1]["completedSets"],0)
        self.assertTrue(self.rows()[1]["failed"])
        self.assertEqual(self.rows()[1]["volume"],0)
        agenda=daily_tasks.timeline(self.db,2,dict(today=TODAY,metrics=[],meals=[],workouts=self.rows()))
        self.assertEqual((agenda["completed"],agenda["total"],agenda["exercise"]),(0,1,plan))
        self.submit(attempt,"undo")
        self.assertEqual([w["id"] for w in self.rows()],[plan])

    def test_undo_restores_original_unknown_weight_and_erases_partial_report(self):
        plan=self.plan(sets=1,weight=0,weightUnknown=True,effort=7,effortMax=8)
        self.submit(plan,"complete",weight=95,reps=4,failedReps=1,effort=9,reserve=0)
        self.assertIsNone(self.rows()[0].get("effortMax"))
        self.submit(plan,"undo")
        row,=self.rows()
        self.assertTrue(row.get("weightUnknown"))
        self.assertEqual((row["weight"],row["reps"],row["effort"],row["effortMax"]),(0,5,7,8))
        self.assertIsNone(row.get("failedReps"))
        self.assertIsNone(row.get("reserve"))

    def test_attempt_is_only_one_recorded_set_with_explicit_count(self):
        plan=self.plan()
        for fields in (dict(failedReps=1),dict(reps=4,failedReps=True),dict(reps=4,failedReps=0),
                       dict(reps=4,failedReps=.5),dict(reps=4,failedReps=501),dict(effort=0),dict(reserve=1.5)):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                self.submit(plan,"complete",**fields)
        with self.assertRaises(ValueError):
            self.submit(plan,"correct",reps=1)
        self.assertEqual(len(self.rows()),1)
        for patch in (dict(side="both"),dict(side="left",perSide=True),dict(side="right",measure="activity"),
                      dict(failedReps=1,done=False),dict(sets=2,failedReps=1),dict(failedReps=1,measure="activity")):
            with self.subTest(patch=patch),self.assertRaises(ValueError):
                prepare_workout({**dict(exerciseId=1,sets=1,reps=4,done=True),**patch})

    def test_separate_left_right_do_not_collapse_or_double(self):
        for side in ["left","right"]:
            self.plan(sets=1,weight=20,side=side,done=True)
        rows=self.rows()
        self.assertEqual([w.get("side") for w in rows],["left","right"])
        self.assertEqual([r["side"] for r in workout_summary.movements(rows)[0]["runs"]],["left","right"])
        self.assertEqual(workout_summary.load_totals(rows)["volume"],200)
        self.assertIsNone(workout_summary.comparison(workout_summary.movements(rows[:1])[0],
            {**workout_summary.movements(rows[1:])[0],"volume":80},TODAY))
        self.assertTrue(all(r["e1rm"] is None for r in rows))
        for row in rows:
            value=diary_records.work_wire(row,False)
            self.assertEqual(diary_records.checked_work(value,TODAY,False)["side"],row["side"])

    def test_limited_site_deferred_until_capability_then_sync_exactly_one_row(self):
        plan=self.plan(sets=1,side="left")
        self.submit(plan,"complete",reps=4,failedReps=1,effort=9)
        shared={}
        pc=Desktop(self,self.other,shared)
        self.db.backup(pc.db)
        from backend import diary_auto
        with pc.db:
            pc.cfg=diary_auto.bind(pc.db,pc.cfg,pc.journal.policy)
        before=pc.sync()
        self.assertFalse(any(c["action"]=="upload" for c in pc.journal.calls))
        self.assertEqual(before["holds"],[TODAY])
        self.assertEqual(before["waitAttempts"],[TODAY])
        self.assertEqual(pc.db.execute("SELECT count(*) FROM diary_outbox").fetchone()[0],0)
        pc.journal.features["attemptDetails"]="explicit/1"
        self.assertEqual(pc.sync()["outgoing"],1)
        self.assertFalse(pc.sync()["outgoing"])
        value,=shared[TODAY]["records"].values()
        self.assertEqual((value["failedReps"],value["side"],value["rpe"]),(1,"left",9))

    def test_linked_split_undo_restores_prescription_and_following_set_identity(self):
        days={}
        pc=Desktop(self,self.other,days)
        pc.journal.features["attemptDetails"]="explicit/1"
        pc.journal.change("work","synthetic-lift",dict(
            name="罗马尼亚硬拉",phase="正式",sets=3,reps=5,kg=95,measure="reps",completedSets=0,side="left"))
        self.assertEqual(pc.sync()["incoming"],1)
        self.db,self.store=pc.db,pc.store
        original=self.rows()[0]
        self.submit(original["id"],"complete",reps=4,failedReps=1,effort=9)
        self.assertEqual(len(self.rows()),2)
        self.submit(original["id"],"undo")
        row,=self.rows()
        self.assertEqual((row["sets"],row["reps"],row["completedSets"],row.get("side")),(3,5,0,"left"))
        self.assertFalse(row.get("failedReps"))
        self.assertIsNone(row["effort"])
        self.submit(row["id"],"complete",reps=4,failedReps=1,effort=9)
        self.assertGreater(pc.sync()["outgoing"],0)
        other=Desktop(self,type(self).store,days)
        other.journal.features["attemptDetails"]="explicit/1"
        self.assertEqual(other.sync()["incoming"],2)
        self.assertEqual([(w["sets"],w["completedSets"],w["reps"],w.get("failedReps")) for w in other.rows()],
                         [(1,1,4,1),(2,0,5,None)])
        self.assertEqual(other.sync()["outgoing"],0)

    def test_both_computers_continue_the_same_exercise_after_local_and_remote_steps(self):
        from backend import strength_history
        shared={}
        pc=Desktop(self,self.other,shared)
        peer=Desktop(self,self.store,shared)
        self.db,self.store=pc.db,pc.store
        move=dict(phase="正式",kg=95,reps=5,sets=3,measure="reps",completedSets=0)
        pc.journal.change("work","press-first",dict(move,name="平板卧推"))
        pc.journal.change("work","next-row",dict(move,name="坐姿划船"))
        self.assertEqual(pc.sync()["incoming"],2)
        self.assertEqual(peer.sync()["incoming"],2)
        first=self.rows()[0]["id"]
        def expect(device,n):
            rows=device.rows()
            agenda=daily_tasks.timeline(device.db,2,dict(today=TODAY,metrics=[],meals=[],workouts=rows))
            next_row=next(w for w in rows if w["id"]==agenda["exercise"])
            self.assertEqual((next_row["name"],next_row.get("flowPosition"),next_row.get("flowSize")),
                             ("平板卧推",n,3))
            return next_row["id"]
        self.submit(first,"complete",weight=95)
        second=expect(pc,2)
        self.assertFalse(pc.sync()["invalid"])
        self.assertFalse(peer.sync()["invalid"])
        expect(peer,2)
        self.submit(second,"complete",weight=95)
        self.assertFalse(pc.sync()["invalid"])
        self.assertFalse(peer.sync()["invalid"])
        for device in (pc,peer):
            third=expect(device,3)
            self.assertNotEqual(third,first)
            snapshot=strength_history.latest_actual(device.rows(),dict(exerciseId=4,weight=95,reps=5,
                date=(date.today()+timedelta(days=1)).isoformat()))
            self.assertEqual(snapshot["sets"],2)
            self.assertEqual(snapshot["blocks"][0]["sets"],2)
        self.submit(third,"complete",weight=95)
        self.assertFalse(pc.sync()["invalid"])
        self.assertFalse(peer.sync()["invalid"])
        for device in (pc,peer):
            agenda=daily_tasks.timeline(device.db,2,dict(today=TODAY,metrics=[],meals=[],workouts=device.rows()))
            self.assertEqual(next(w["name"] for w in device.rows() if w["id"]==agenda["exercise"]),"坐姿划船")
