"""Position hints are projection-only. Never create set/editor membership."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import daily_tasks, day_fit, day_context, diary_auto as auto, diary_sync, strength_history, workout_sets
from backend.store import Store
from test_diary_auto import Journal, ORIGIN, TODAY


class PositionJournal(Journal):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.features.update(trainingSteps=True, failedSetRetry="explicit/1",
                             trainingSessions="positions/1", trainingRest="plan/1")
        self.kinds = {}

    def add(self, key, name, sets=1, *, slot=None, pending=None, kg=80, session=1, movement=1, failed=False):
        self.change("work", key, dict(name=name, sets=sets, completedSets=int(slot is not None and not failed),
                                     phase="正式", kg=kg, reps=5, measure="reps", **({"failed":True} if failed else {})))
        self.kinds[key] = dict(session=session, movementNumber=movement)
        if slot is not None:
            self.kinds[key].update(setNumber=slot)
        elif pending:
            self.kinds[key].update(firstOpenSet=pending[0], totalSets=pending[1])
        else:
            self.kinds[key] = {}

    def __call__(self, q):
        reply = super().__call__(q)
        if q["action"] != "download":
            return reply
        row, = reply["result"]["days"]
        if q.get("failedSetRetry") == 1:
            reply["failedSetRetry"] = "explicit/1"
            row.update(lockedAttempts=[],retryLinks=[])
        if q.get("trainingSessions") == 1:
            reply["trainingSessions"] = "positions/1"
            row["positions"] = []
        if q.get("trainingRest") == 1:
            reply["trainingRest"] = "plan/1"
            row["plannedPositions"] = []
        for number,r in enumerate((v for v in row["records"] if v["kind"] == "work"),1):
            info = self.kinds.get(r["id"], {})
            if "positions" in row and (r["value"]["completedSets"] or r["value"].get("failed")):
                row["positions"].append(dict(recordNumber=number,**info))
            elif "plannedPositions" in row and info.get("firstOpenSet"):
                row["plannedPositions"].append(dict(recordNumber=number,**info))
        return reply


class PlannedPositions(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder / "synthetic.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        cfg = auto.new_grant(ORIGIN, TODAY, ["training"])
        self.peer = PositionJournal(cfg)
        with self.db:
            self.cfg = auto.bind(self.db, cfg, self.peer.policy)

    def cycle(self, transform=None):
        def send(q):
            reply = self.peer(q)
            if transform and q["action"] == "download":
                transform(reply["result"]["days"][0])
            return reply
        return auto.Cycle(self.store, self.cfg, send).run()

    def load(self):
        report = self.cycle()
        self.assertFalse(report["invalid"] or report["conflicts"] or report["holds"])
        return self.store.records(self.db,2,"workouts")

    def gap(self):
        p = self.peer
        p.add("set-first","平板卧推",slot=1,kg=95)
        p.add("second-exercise","哑铃肩推",3,kg=15,movement=2,pending=(1,3))
        p.add("set-third","平板卧推",slot=3,kg=75)
        p.add("remaining","平板卧推",2,kg=70,pending=(2,4))

    def check_order(self, rows, expected, pick):
        ordered = day_fit.ordered(rows)
        self.assertEqual([x["weight"] for x in ordered],expected)
        target = next(x for x in rows if x["weight"] == pick)
        self.assertEqual(daily_tasks.timeline(self.db,2,dict(today=TODAY,workouts=rows,meals=[],metrics=[]))["exercise"],
                         target["id"])
        snap = day_context.snapshot(self.store,self.db,2,datetime.now())["training"]
        self.assertEqual([x["weight"] for x in snap["rows"]],expected)
        self.assertEqual(snap["next"],target["id"])
        self.assertEqual(snap["main"]["id"],target["id"])
        self.assertFalse(any(x.get("setGroup") for x in rows))
        self.assertFalse(self.db.execute("SELECT 1 FROM workout_set_members WHERE workout_id=?",(target["id"],)).fetchone())
        self.assertNotIn("remaining",diary_sync.encode(snap["rows"]))

    def test_gap_then_refill_keeps_stage_and_first_unfilled_number(self):
        self.gap()
        rows=self.load()
        self.check_order(rows,[95,70,75,15],70)
        target=next(r for r in rows if r["weight"]==70)
        self.assertEqual((target["flowPosition"],target["flowSize"]),(2,4))
        self.peer.add("set-second","平板卧推",slot=2,kg=85)
        self.peer.add("remaining","平板卧推",1,kg=70,pending=(4,4))
        rows=self.load()
        self.check_order(rows,[95,85,75,70,15],70)
        target=next(r for r in rows if r["weight"]==70)
        self.assertEqual((target["flowPosition"],target["flowSize"]),(4,4))
        result=strength_history.query(self.db,2,self.store,dict(exerciseId=target["exerciseId"],kind="last"))["session"]
        self.assertEqual([s["setIndex"] for b in result["blocks"] for s in b["sources"]],[1,2,3])
        self.assertEqual(result["volume"],1275)

    def test_trim_does_not_release_a_gap_below_a_completed_set(self):
        self.gap()
        rows=self.load()
        pending=next(w for w in rows if w["weight"]==70)
        shoulder=next(w for w in rows if w["weight"]==15)
        self.assertEqual(pending.get("minimumOpenSets"),1)
        short=day_fit.fit(rows,6,keep=shoulder["exerciseId"])
        if short["feasible"]:
            self.assertTrue(any(x["id"]==pending["id"] and x["sets"]>=1 for x in short["kept"]))
        else:
            self.assertIn("组号",short["reason"])
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"组号"):
            with self.db:
                self.store.single_workout(self.db,2,"DELETE",pending["id"],{},versioned=True)
        self.assertEqual(rows,self.store.records(self.db,2,"workouts"))
        # Dropping only the last, unstarted fourth set is still legal.
        with self.db:
            self.store.single_workout(self.db,2,"PUT",pending["id"],{"sets":1},versioned=True)
        self.assertEqual(next(w for w in self.store.records(self.db,2,"workouts") if w["id"]==pending["id"])["sets"],1)

    def test_two_holes_need_two_remaining_positions_and_cannot_be_regrouped(self):
        self.peer.add("set-third","平板卧推",slot=3,kg=95)
        self.peer.add("remaining","平板卧推",3,kg=70,pending=(1,4))
        rows=self.load()
        pending=next(w for w in rows if w["weight"]==70)
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"组号"):
            with self.db:
                self.store.single_workout(self.db,2,"PUT",pending["id"],{"sets":1},versioned=True)
        snap=workout_sets.preview(self.store,self.db,2,TODAY,pending["exerciseId"],"plan",pending["id"])
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"逐组"):
            with self.db:
                workout_sets.save(self.store,self.db,2,dict(date=TODAY,kind="plan",exerciseId=pending["exerciseId"],
                    revision=snap["revision"],editId=pending["id"],rows=snap["rows"]))
        self.assertEqual(rows,self.store.records(self.db,2,"workouts"))

    def test_substitute_preserves_original_movement_order_without_changing_history(self):
        self.peer.add("set-first","平板卧推",slot=1,kg=95)
        self.peer.add("second-exercise","哑铃肩推",3,kg=15,movement=2,pending=(1,3))
        self.peer.add("remaining","俯卧撑",3,kg=0,pending=(2,4))
        rows=self.load()
        self.check_order(rows,[95,0,15],0)
        bench=next(r for r in rows if r["weight"]==95)
        pending=next(r for r in rows if not r["weight"])
        self.assertEqual((pending["flowPosition"],pending["flowSize"]),(2,4))
        self.assertEqual(strength_history.query(self.db,2,self.store,dict(exerciseId=bench["exerciseId"],kind="last"))["session"]["sets"],1)
        self.assertIsNone(strength_history.query(self.db,2,self.store,dict(exerciseId=pending["exerciseId"],kind="last"))["session"])

    def submit(self, row, action, request, **fields):
        before=self.store.records(self.db,2,"workouts")
        with self.db:
            workout_sets.step(self.store,self.db,2,dict(id=row["id"],date=TODAY,action=action,
                                  requestId="position-"+request,
                                  revision=workout_sets.revision(self.db,2,before),**fields))
        return self.store.records(self.db,2,"workouts")

    def test_offline_completion_fills_gap_only_then_undo_and_correction(self):
        self.gap()
        rows=self.load()
        target=next(r for r in rows if r["weight"]==70)
        rows=self.submit(target,"complete","second",weight=76)
        self.check_order(rows,[95,76,75,70,15],70)
        next_one=next(r for r in rows if r["weight"]==70)
        self.assertEqual((next_one["flowPosition"],next_one["flowSize"]),(4,4))
        self.assertEqual((next_one["sets"],next_one["completedSets"]),(1,0))
        session=strength_history.query(self.db,2,self.store,dict(exerciseId=target["exerciseId"],kind="last"))["session"]
        self.assertTrue(session["pendingSync"])
        self.assertFalse(session["verifiedSession"])
        self.assertEqual(session["volume"],1230)
        self.assertEqual([s["setIndex"] for b in session["blocks"] for s in b["sources"]],[1,2,3])
        rows=self.submit(target,"correct","fix-second",weight=77)
        self.check_order(rows,[95,77,75,70,15],70)
        before=next(r for r in rows if r["weight"]==77)
        self.assertTrue(before["historyPending"])
        rows=self.submit(before,"undo","undo-second")
        self.check_order(rows,[95,70,75,15],70)
        self.assertFalse(any(w.get("historyPending") for w in rows))
        self.assertEqual(next(r["flowPosition"] for r in rows if r["weight"]==70),2)
        self.assertEqual(self.cycle()["outgoing"],0)

    def test_insufficient_or_malformed_position_proof_cannot_reorder(self):
        self.gap()
        for change in (lambda a:a.append(a[0]),lambda a:a[1].update(recordNumber=1),
                       lambda a:a[1].update(recordNumber=999),lambda a:a[1].update(session=True),
                       lambda a:a[1].update(movementNumber=41),lambda a:a[1].update(totalSets=3),
                       lambda a:a[1].update(firstOpenSet=4),lambda a:a[1].update(firstOpenSet=3),
                       lambda a:a[1].update(unexpected=True),lambda a:a[1].update(totalSets=101),
                       lambda a:a[1].update(firstOpenSet=2.0),lambda a:a[1].pop("totalSets")):
            self.assertEqual(self.cycle(lambda d:change(d["plannedPositions"]))["invalid"],[TODAY])
            self.assertEqual(self.store.records(self.db,2,"workouts"),[])
        self.assertEqual(self.cycle(lambda d:d.pop("plannedPositions"))["invalid"],[TODAY])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_planned_positions").fetchone())
        self.check_order(self.load(),[95,70,75,15],70)

    def test_scope_change_old_version_changed_row_and_disconnect_cancel_proof(self):
        self.gap()
        rows=self.load()
        def active():
            return bool(any(w.get("flowAnchor") for w in self.store.records(self.db,2,"workouts")))
        self.assertTrue(active())
        for statement in ("UPDATE diary_head SET version=version+1",
                          "UPDATE diary_features SET features='{}'",
                          "INSERT INTO diary_policy VALUES (2,'2000-01-01','[]')"):
            with self.db:
                self.db.execute("SAVEPOINT withdrawn")
                self.db.execute(statement)
                self.assertFalse(active())
                self.db.execute("ROLLBACK TO withdrawn")
                self.db.execute("RELEASE withdrawn")
                self.assertTrue(active())
        prior=next(w for w in rows if w["weight"]==75)
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",prior["id"],dict(weight=80))
            self.store.write(self.db,2,"workouts","PUT",prior["id"],dict(weight=75))
        self.assertFalse(active())
        with self.db:
            auto.disable(self.db)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_planned_positions").fetchone())
        self.assertFalse(active())

    def test_old_peer_and_hidden_rows_do_not_advance_the_next_movement(self):
        self.gap()
        self.peer.features.pop("trainingRest")
        self.assertFalse(any(r.get("flowAnchor") for r in self.load()))
        self.peer.features["trainingRest"]="plan/1"
        self.peer.records()["hidden"]=[dict(kind="work",id="missing")]
        self.peer.records()["version"]+=1
        self.assertFalse(any(r.get("flowAnchor") for r in self.load()))

    def test_visible_grouping_does_not_depend_on_actual_or_load_name(self):
        self.peer.add("later","平板卧推",2,kg=15,movement=2,pending=(1,2))
        self.peer.add("earlier","平板卧推",1,kg=95,movement=1,pending=(1,1))
        self.peer.add("another","平板卧推",2,kg=45,movement=1,pending=(1,2),session=2)
        rows=self.load()
        self.check_order(rows,[95,15,45],95)
        self.assertEqual(len({w["flowAnchor"] for w in rows}),2)
        self.assertEqual(len({w["flowStart"] for w in rows}),3)

    def test_editing_a_provisional_remainder_invalidates_the_entire_position_chain(self):
        self.gap()
        target=next(r for r in self.load() if r["weight"]==70)
        rows=self.submit(target,"complete","second",weight=76)
        rest=next(r for r in rows if r["weight"]==70)
        self.assertTrue(any(r.get("historyPending") for r in rows))
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",rest["id"],dict(weight=78))
        rows=self.store.records(self.db,2,"workouts")
        self.assertFalse(any(r.get("historyPending") or r.get("flowAnchor") for r in rows))
        with self.db:
            auto.disable(self.db)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_focus_positions").fetchone())

    def test_multiple_open_slots_can_be_filled_and_unwound_offline(self):
        self.peer.add("first","平板卧推",slot=1,kg=95)
        self.peer.add("after","哑铃肩推",2,kg=15,movement=2,pending=(1,2))
        self.peer.add("third","平板卧推",slot=3,kg=80)
        self.peer.add("fifth","平板卧推",slot=5,kg=70)
        self.peer.add("pending","平板卧推",3,kg=60,pending=(2,6))
        rows=self.load()
        changed=[]
        for slot in (2,4,6):
            target=next(r for r in rows if r["weight"]==60)
            self.assertEqual((target["flowPosition"],target["flowSize"]),(slot,6))
            rows=self.submit(target,"complete",f"fill-{slot}",weight=60+slot)
            changed.append(target["id"])
        self.check_order(rows,[95,62,80,64,70,66,15],15)
        for slot in (6,4,2):
            ident=changed.pop()
            rows=self.submit(next(w for w in rows if w["id"]==ident),"undo",f"unwind-{slot}")
            self.assertEqual(next(r["flowPosition"] for r in rows if r["weight"]==60),slot)
        self.check_order(rows,[95,60,80,70,15],60)
        self.assertEqual(self.cycle()["outgoing"],0)
