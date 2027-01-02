"""A previously acknowledged stop may be undone without duplicating prior attempts."""
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import diary_auto as auto, diary_sync as sync, strength_history, workout_sets
from backend.store import Store
from test_diary_auto import Journal, ORIGIN, TODAY


class FailedSetSync(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder / "synthetic.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        cfg = auto.new_grant(ORIGIN, TODAY, ["training"])
        self.peer = Journal(cfg)
        self.peer.features.update(trainingSteps=True, checkBatch=True, stepCorrections=True)
        with self.db:
            self.cfg = auto.bind(self.db, cfg, self.peer.policy)
        self.parent = "original-plan"
        self.child = sync.digest(["remaining/1", TODAY, self.parent])[:32]
        self.plan = dict(name="杠铃深蹲", sets=1, reps=5, completedSets=0, phase="正式", kg=105, measure="reps")
        self.peer.change("work", self.parent, dict(self.plan, sets=2))
        self.cycle()
        self.peer.change("work", self.parent, dict(self.plan, completedSets=1))
        self.peer.change("work", self.child, self.plan)
        self.cycle()
        self.peer.change("work", "missed-last", dict(self.plan, failed=True))
        self.cycle()

    def cycle(self, conflict=False):
        r = auto.Cycle(self.store, self.cfg, self.peer).run()
        self.assertFalse(r["invalid"])
        self.assertEqual(bool(r["conflicts"]), conflict)
        return r

    def rows(self):
        return self.store.records(self.db, 2, "workouts")

    def stop(self):
        self.peer.change("work", self.child, None)
        self.cycle()
        self.assertEqual(len(self.rows()), 2)

    def test_prior_remote_stop_then_restore_preserves_each_actual(self):
        self.stop()
        def actuals():
            # Grouping hints are derived anew when the pending set reappears.
            return [{k: v for k, v in r.items() if k not in ("flowStart", "flowPosition", "flowSize")}
                    for r in self.rows() if r["completedSets"] or r["failed"]]
        before = actuals()
        self.peer.change("work", self.child, self.plan)
        self.assertEqual(self.cycle()["incoming"], 1)
        self.assertEqual(actuals(), before)
        self.assertEqual(self.cycle()["incoming"], 0)
        self.assertEqual(len(self.rows()), 3)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_training_remainder").fetchone())

    def test_local_deletion_does_not_grant_future_remote_restoration(self):
        pending, = [r for r in self.rows() if not r["completedSets"] and not r["failed"]]
        with self.db:
            self.store.write(self.db, 2, "workouts", "DELETE", pending["id"], {})
        self.cycle()
        self.peer.change("work", self.child, self.plan)
        self.cycle(conflict=True)
        self.assertEqual(len(self.rows()), 2)

    def test_revised_weight_is_not_a_reversal(self):
        self.stop()
        self.peer.change("work", self.child, dict(self.plan, kg=95))
        self.cycle(conflict=True)
        self.assertEqual(len(self.rows()), 2)

    def test_cannot_replace_a_missing_attempt_with_an_automatic_restoration(self):
        self.stop()
        failed, = [r for r in self.rows() if r["failed"]]
        with self.db:
            self.store.write(self.db, 2, "workouts", "DELETE", failed["id"], {})
        self.peer.change("work", self.child, self.plan)
        self.cycle(conflict=True)
        self.assertFalse(any(not r["completedSets"] and not r["failed"] for r in self.rows()))

    def test_disconnect_removes_reversal_proof(self):
        self.stop()
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_training_remainder").fetchone())
        with self.db:
            auto.disable(self.db)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_training_remainder").fetchone())


class RetryJournal(Journal):
    """Protocol double. The task IDs are intentionally different from SQLite IDs."""
    def __call__(self, q):
        reply = super().__call__(q)
        if q.get("failedSetRetry") == 1:
            assert self.features["failedSetRetry"] == "explicit/1"
            assert "training" in self.policy["scopes"]
            reply["failedSetRetry"] = "explicit/1"
            if q["action"] == "download":
                d, = reply["result"]["days"]
                records = {e["id"]:e["value"] for e in d["records"] if e["kind"] == "work"}
                pending = "set-original" in records and not records["set-original"]["completedSets"]
                failed = "set-failed" in records
                d["lockedAttempts"] = (["set-failed"] if failed else []) + ([] if pending else ["set-original"])
                d["retryLinks"] = ([dict(id="set-original",retryOf="set-failed",movementNumber=1,
                                         setNumber=2,canRetry=True)] if pending and failed else [])
                if q.get("trainingSessions") == 1:
                    reply["trainingSessions"]="positions/1"
                    order = list(records)
                    d["positions"] = [dict(recordNumber=order.index(key)+1,session=1,movementNumber=1,setNumber=n)
                                      for key,n in (("set-first",1),("set-failed",2),("set-original",2))
                                      if key in records and (records[key]["completedSets"] or records[key].get("failed"))]
        return reply


class ExplicitRetry(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder / "local.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        cfg = auto.new_grant(ORIGIN, TODAY, ["training"])
        self.peer = RetryJournal(cfg)
        self.peer.features.update(trainingSteps=True, checkBatch=True, failedSetRetry="explicit/1")
        with self.db:
            self.cfg = auto.bind(self.db, cfg, self.peer.policy)
        self.plan = dict(name="杠铃深蹲", sets=1, completedSets=0, phase="正式", kg=105, reps=5, measure="reps")
        self.peer.change("work", "set-original", self.plan)
        self.peer.change("work", "set-failed", dict(self.plan, failed=True))
        self.assertEqual(self.cycle()["incoming"], 2)
        self.option, = self.choices()
        self.pc = self.option["id"]
        self.failure = self.option["failedId"]
        self.peer.calls.clear()

    def choices(self):
        return auto.retry_choices(self.db, 2, TODAY)

    def cycle(self, transport=None):
        return auto.Cycle(self.store, self.cfg, transport or self.peer).run()

    def save(self, action="complete", **patch):
        rows = self.store.records(self.db, 2, "workouts")
        with self.db:
            return workout_sets.step(self.store, self.db, 2, dict(date=TODAY, id=self.pc, action=action,
                  requestId="explicit-retry-" + action, revision=workout_sets.revision(self.db,2,rows), **patch))

    def edit(self, **values):
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",self.pc,values)

    def uploads(self):
        return [q for q in self.peer.calls if q["action"] == "upload" and q["args"]["days"][0]["changes"]]

    def test_explicit_only_preserves_failure_and_submits_no_private_fields(self):
        self.assertEqual(auto.retry_choices(self.db,1,TODAY),[])
        self.assertEqual(auto.retry_choices(self.db,2,"2000-01-01"),[])
        for patch in ({},dict(retryOf=None),dict(retryOf=True),dict(retryOf=self.pc)):
            with self.assertRaises(ValueError):
                self.save(**patch)
        self.assertTrue(self.option["canRetry"])
        self.save(retryOf=self.failure,weight=92,reps=4)
        self.assertEqual(self.choices(),[])
        self.assertEqual(self.cycle()["outgoing"],1)
        request, = self.uploads()
        self.assertEqual(request["failedSetRetry"],1)
        self.assertEqual(request["failedRetries"],[dict(id="set-original",retryOf="set-failed")])
        self.assertEqual(self.peer.records()["records"]["work","set-original"]["kg"],92)
        self.assertEqual(self.peer.records()["records"]["work","set-failed"],dict(self.plan, failed=True))
        self.assertEqual(self.cycle()["outgoing"],0)
        with self.assertRaises(ValueError):
            self.save("undo")

    def test_undo_before_upload_does_not_write(self):
        self.save(retryOf=self.failure,weight=90)
        self.save("undo")
        self.assertEqual(self.cycle()["outgoing"],0)
        self.assertEqual(self.choices(),[self.option])
        self.assertEqual(self.uploads(),[])

    def test_focus_feedback_distinguishes_waiting_and_committed_attempts(self):
        def guards():
            return {r["id"]:r["canUndo"] for r in auto.retry_feedback(self.db,2,TODAY)}
        self.assertEqual(auto.retry_feedback(self.db,1,TODAY),[])
        self.assertEqual(auto.retry_feedback(self.db,2,"2000-01-01"),[])
        self.assertEqual(guards(),{self.failure:False})
        self.save(retryOf=self.failure,weight=95)
        self.assertEqual(guards(),{self.failure:False,self.pc:True})
        def offline(q):
            if q["action"]=="upload":
                self.assertEqual(guards(),{self.failure:False,self.pc:False})
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        self.assertEqual(guards(),{self.failure:False,self.pc:False})
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertEqual(guards(),{self.failure:False,self.pc:False})
        self.cycle()
        self.assertEqual(guards(),{self.failure:False,self.pc:False})
        with self.db:
            auto.disable(self.db)
        self.assertFalse(guards())

    def test_feedback_removes_undo_if_the_attempt_has_changed(self):
        self.save(retryOf=self.failure,weight=95)
        self.edit(weight=100)
        self.assertFalse(any(r["canUndo"] for r in auto.retry_feedback(self.db,2,TODAY)))
        with self.assertRaises(ValueError):
            self.save("undo")

    def test_repeat_after_network_loss_keeps_original_approval_and_batch(self):
        self.save(retryOf=self.failure,weight=90)
        packets=[]
        def offline(q):
            if q["action"]=="upload":
                packets.append(q)
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        active, = packets
        sync.before_handoff(self.store,self.db,self.cfg,active)
        for patch in [dict(failedRetries=[]),dict(failedSetRetry=True),dict(failedRetries=[dict(id="other",retryOf="set-failed")])]:
            with self.assertRaises(auto.LinkError):
                sync.before_handoff(self.store,self.db,self.cfg,{**active,**patch})
        with self.assertRaises(ValueError):
            self.save("undo")
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertEqual(self.uploads(),packets)

    def test_downgrade_holds_approved_work(self):
        self.save(retryOf=self.failure)
        self.peer.features.pop("failedSetRetry")
        self.assertEqual(self.cycle()["waitRetries"],[TODAY])
        self.assertEqual(self.uploads(),[])
        self.peer.features["failedSetRetry"]="explicit/1"
        self.assertEqual(self.cycle()["outgoing"],1)

    def test_ordinary_editor_cannot_supply_implicit_retry(self):
        self.edit(completedSets=1)
        self.assertEqual(self.cycle()["waitRetries"],[TODAY])
        self.assertEqual(self.uploads(),[])

    def test_changed_in_editor_after_confirmation_is_not_the_same_attempt(self):
        self.save(retryOf=self.failure)
        self.edit(weight=90)
        self.assertEqual(self.cycle()["waitRetries"],[TODAY])
        self.assertEqual(self.uploads(),[])

    def test_unreviewed_failure_or_prescription_edits_disable_retry(self):
        for key in [self.pc, self.failure]:
            with self.db:
                self.db.execute("SAVEPOINT edit")
                self.store.write(self.db,2,"workouts","PUT",key,dict(weight=65))
                self.assertFalse(any(c["canRetry"] for c in self.choices()))
                self.db.execute("ROLLBACK TO edit")
                self.db.execute("RELEASE edit")
            self.assertEqual(self.choices(),[self.option])

    def test_handoff_binds_weight_to_the_confirmed_row_not_the_queued_json(self):
        self.save(retryOf=self.failure,weight=95)
        packets=[]
        def offline(q):
            if q["action"]=="upload":
                packets.append(q)
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        active,=packets
        with self.db:
            state=json.loads(self.db.execute("SELECT state FROM diary_outbox").fetchone()[0])
            state["pushes"][0]["value"]["kg"]=75
            active["args"]["days"][0]["changes"]=state["pushes"]
            self.db.execute("UPDATE diary_outbox SET state=?",(sync.encode(state),))
        with self.assertRaises(auto.LinkError):
            sync.before_handoff(self.store,self.db,self.cfg,active)

    def test_lost_ack_after_remote_commit_cannot_reopen_local_undo(self):
        self.save(retryOf=self.failure,weight=95)
        def lost(q):
            result=self.peer(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.assertEqual(len(self.uploads()),1)
        # Reconcile the lost receipt, then lose connectivity before the fresh download.
        def briefly_online(q):
            if q["action"]=="download" and not q.get("checkBatch"):
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(briefly_online)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        with self.assertRaises(ValueError):
            self.save("undo")
        self.assertFalse(self.cycle()["outgoing"])
        self.assertEqual(len(self.uploads()),1)

    def test_broken_cross_day_links_are_not_authority(self):
        self.save(retryOf=self.failure)
        def wrong(q):
            response=self.peer(q)
            if q["action"]=="download":
                response["result"]["days"][0]["retryLinks"][0]["retryOf"]="previous-owner"
            return response
        self.assertEqual(self.cycle(wrong)["invalid"],[TODAY])
        self.assertEqual(self.uploads(),[])

    def test_deleted_failure_cannot_bind_a_reused_sqlite_number(self):
        with self.db:
            self.store.write(self.db,2,"workouts","DELETE",self.failure,{})
            substitute=self.store.write(self.db,2,"workouts","POST",None,dict(
                exerciseId=1,sets=1,reps=5,weight=105,failed=True,completedSets=0,date=TODAY))
        self.assertEqual(substitute["id"],self.failure)
        choice,=self.choices()
        self.assertFalse(choice["canRetry"])
        self.assertIsNone(choice["failedId"])
        with self.assertRaises(ValueError):
            self.save(retryOf=self.failure)

    def test_missing_batch_probe_does_not_replay_an_unknown_result(self):
        self.save(retryOf=self.failure,weight=95)
        def lost(q):
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.peer.change("work","set-failed",dict(self.plan,failed=True))
        self.assertEqual(self.cycle()["waitRetries"],[TODAY])
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        self.assertEqual(self.uploads(),[])

    def test_malformed_download_does_not_modify_pending_approval(self):
        self.save(retryOf=self.failure,weight=95)
        def broken(q):
            reply=self.peer(q)
            if q["action"]=="download":
                for x in reply["result"]["days"][0]["records"]:
                    if x["id"]=="set-failed":
                        x["value"]=["invalid"]
            return reply
        self.assertEqual(self.cycle(broken)["invalid"],[TODAY])
        self.assertEqual(self.uploads(),[])
        self.assertEqual(self.cycle()["outgoing"],1)

    def test_revoking_while_staged_forgets_both_proofs_and_upload(self):
        self.save(retryOf=self.failure,weight=95)
        packets=[]
        def lost(q):
            if q["action"]=="upload":
                packets.append(q)
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        with self.db:
            auto.disable(self.db)
        with self.assertRaises(auto.LinkError):
            sync.before_handoff(self.store,self.db,self.cfg,packets[0])
        for table in ("diary_retry_link","diary_retry_review","diary_outbox"):
            self.assertFalse(self.db.execute("SELECT 1 FROM "+table).fetchone())
        self.assertFalse(self.choices())
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),2)

    def test_planned_rest_is_read_only_separate_from_measured_rest_and_expires(self):
        from backend import day_fit
        self.peer.features.update(trainingSessions="positions/1",trainingRest="plan/1")
        self.peer.change("work","set-first",dict(self.plan,completedSets=1))
        def deliver(q):
            reply=self.peer(q)
            if q["action"]=="download":
                self.assertEqual(q.get("trainingRest"),1)
                reply["trainingRest"]="plan/1"
                row,=reply["result"]["days"]
                row["plannedPositions"]=[]
                for entry in row["positions"]:
                    entry["planRestSeconds"]=240
            return reply
        self.assertFalse(self.cycle(deliver)["invalid"])
        def snapshot():
            return self.store.records(self.db,2,"workouts")
        row,=[r for r in snapshot() if r["completedSets"]]
        self.assertEqual(row["planRestSeconds"],240)
        self.assertIsNone(row.get("rest"))
        next_row=dict(row,id=row["id"]+999,completedSets=0,done=False)
        next_row.pop("planRestSeconds")
        def estimate(**values):
            return day_fit.fit([dict(row,**values),next_row],12)
        self.assertEqual(estimate()["seconds"],270)
        self.assertIn("计划休息","".join(estimate()["assumptions"]))
        self.assertEqual(estimate(rest=0)["seconds"],30)
        self.assertEqual(estimate(rest=110)["seconds"],140)
        self.assertEqual(day_fit.fit([row,next_row],12,rest_remaining=10)["seconds"],40)
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",row["id"],dict(weight=99))
        self.assertNotIn("planRestSeconds",next(x for x in snapshot() if x["id"]==row["id"]))
        with self.db:
            auto.disable(self.db)
        self.assertFalse(any("planRestSeconds" in x for x in snapshot()))
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_planned_rest").fetchone())

    def test_plan_rest_requires_an_acknowledged_version_and_a_completed_position(self):
        self.peer.features.update(trainingSessions="positions/1",trainingRest="plan/1")
        self.peer.change("work","set-first",dict(self.plan,completedSets=1))
        def invalid(value,ack=True,linked=True):
            def mutate(q):
                reply=self.peer(q)
                if q["action"]=="download":
                    if ack:
                        reply["trainingRest"]="plan/1"
                    row,=reply["result"]["days"]
                    row["plannedPositions"]=[]
                    p=row["positions"][0]
                    p["planRestSeconds"]=value
                    if not linked:
                        for k in ("session","setNumber","movementNumber"):
                            p.pop(k)
                return reply
            self.assertEqual(self.cycle(mutate)["invalid"],[TODAY])
            self.assertFalse(self.db.execute("SELECT 1 FROM diary_planned_rest").fetchone())
        invalid(240,ack=False)
        invalid(240,linked=False)
        for bad in (True,-1,3601,2.4,"180",None):
            invalid(bad)

    def test_history_matches_the_original_slot_and_never_changes_execution_fields(self):
        self.peer.features["trainingSessions"]="positions/1"
        self.peer.change("work","set-first",dict(self.plan,completedSets=1))
        self.assertFalse(self.cycle()["invalid"])
        def recent():
            return strength_history.query(self.db,2,self.store,dict(exerciseId=1,kind="last"))["session"]
        proof=recent()
        self.assertEqual((proof["sets"],proof["failedAttempts"],proof["volume"]),(1,1,525))
        self.assertTrue(proof["verifiedSession"])
        self.assertEqual(self.choices(),[self.option])
        self.save(retryOf=self.failure,weight=95)
        for step in range(3):
            if step:
                report=self.cycle()
                self.assertFalse(report["invalid"] or report["holds"])
            proof=recent()
            self.assertEqual((proof["sets"],proof["failedAttempts"],proof["volume"]),(2,1,1000))
            self.assertEqual([b["weight"] for b in proof["blocks"]],[105,105,95])
            self.assertEqual([b["sources"][0]["setIndex"] for b in proof["blocks"]],[1,2,2])
            self.assertNotIn("set-failed",sync.encode(proof))
        self.assertEqual(len(self.uploads()),1)
        self.assertNotIn("history",sync.encode(self.uploads()))
        self.assertNotIn("positions",sync.encode(self.uploads()))
        self.assertFalse(self.db.execute("SELECT 1 FROM workout_set_members WHERE workout_id=?",(self.pc,)).fetchone())

    def test_duplicate_omitted_or_out_of_range_positions_are_rejected(self):
        self.peer.features["trainingSessions"]="positions/1"
        self.peer.change("work","set-first",dict(self.plan,completedSets=1))
        def mutate(edit):
            def bad(q):
                reply=self.peer(q)
                if q["action"]=="download":
                    edit(reply["result"]["days"][0]["positions"])
                return reply
            return bad
        for edit in (lambda a:a.pop(),lambda a:a.append(a[0]),lambda a:a[0].update(recordNumber=True),
                     lambda a:a[0].update(recordNumber=99),lambda a:a[0].update(session=-1),
                     lambda a:a[1].update(setNumber=3),lambda a:a[0].update(extra="unexpected"),
                     lambda a:a[0].update(failedWithoutReps=True),lambda a:a[0].update(setNumber=2)):
            self.assertEqual(self.cycle(mutate(edit))["invalid"],[TODAY])
            self.assertFalse(self.db.execute("SELECT 1 FROM diary_training_positions").fetchone())
            self.assertEqual(len(self.store.records(self.db,2,"workouts")),2)
        self.assertFalse(self.cycle()["invalid"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM diary_training_positions").fetchone()[0],2)

    def test_session_proof_expires_on_local_edit_and_withdrawal(self):
        self.peer.features["trainingSessions"]="positions/1"
        self.peer.change("work","set-first",dict(self.plan,completedSets=1))
        self.cycle()
        def linked():
            return [w["id"] for w in self.store.records(self.db,2,"workouts") if w.get("historySession")]
        self.assertIn(self.failure,linked())
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",self.failure,dict(weight=95))
        self.assertNotIn(self.failure,linked())
        with self.db:
            auto.disable(self.db)
        self.assertFalse(linked())
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_training_positions").fetchone())

    def test_lost_response_and_later_change_must_check_exact_handoff_again(self):
        self.save(retryOf=self.failure)
        packets=[]
        def offline(q):
            if q["action"]=="upload":
                packets.append(q)
                raise auto.LinkError("offline")
            return self.peer(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        self.edit(weight=90)
        with self.assertRaises(auto.LinkError):
            sync.before_handoff(self.store,self.db,self.cfg,packets[0])
        self.assertEqual(self.cycle()["waitRetries"],[TODAY])
        self.assertEqual(self.uploads(),[])
