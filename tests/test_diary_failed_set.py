"""A previously acknowledged stop may be undone without duplicating prior attempts."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import diary_auto as auto, diary_sync as sync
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
