"""A missing load is never an observed zero. Use only an isolated synthetic diary."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from backend import diary_records, workout_sets
from backend.store import Store


class UnknownLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = Store(Path(root) / "reference.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.seed.backup(self.db)
        self.day = date.today().isoformat()
        self.yesterday = (date.today() - timedelta(days=1)).isoformat()

    def records(self):
        return self.store.records(self.db, 2, "workouts")

    def write(self, **values):
        row = dict(exerciseId=1, date=self.day, weight=0, weightUnknown=True, sets=3, completedSets=0, reps=7)
        return self.store.write(self.db, 2, "workouts", "POST", None, {**row, **values})["id"]

    def preview(self, edit=None, exercise=1, kind="record"):
        return workout_sets.preview(self.store, self.db, 2, self.day, exercise, kind, edit)

    def submit(self, draft, edit=None, kind="record", request="edited-sample"):
        return workout_sets.save(self.store, self.db, 2, dict(date=draft["date"], exerciseId=draft["exerciseId"],
            kind=kind, editId=edit, rows=draft["rows"], revision=draft["revision"], requestId=request))

    def operation(self, ident, action="complete", key="operation-sample", **values):
        return dict(id=ident, date=self.day, action=action, requestId=key,
                    revision=workout_sets.revision(self.db, 2, self.records()), **values)

    def step(self, payload):
        return workout_sets.step(self.store, self.db, 2, payload)

    def test_unprovided_load_keeps_unknown_on_direct_entry(self):
        row = dict(date=self.day, exerciseId=1, reps=6, sets=1, completedSets=1)
        self.store.write(self.db, 2, "workouts", "POST", None, row)
        self.assertTrue(self.records()[0]["weightUnknown"])

    def test_replayed_completion_cannot_point_to_a_replacement(self):
        ident = self.write()
        payload = self.operation(ident)
        self.step(payload)
        self.assertTrue(self.step(payload)["alreadySaved"])
        self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (ident,))
        self.assertEqual(self.write(completedSets=1), ident)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.step(payload)
        self.assertEqual(self.records()[0]["completedSets"], 1)

    def test_stale_group_after_round_trip_of_identical_values(self):
        ident = self.write()
        old = self.preview(edit=ident)
        for reps in (8, 7):
            self.store.write(self.db, 2, "workouts", "PUT", ident, {"reps": reps})
        new = self.preview(edit=ident)
        self.assertNotEqual(new["editVersion"], old["editVersion"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.submit(old, edit=ident)
        self.submit(new, edit=ident)

    def test_defaults_and_explicit_zero_survive_plan_then_actual(self):
        plan = self.preview(kind="plan")
        self.assertTrue(all(row["weightUnknown"] for row in plan["rows"]))
        self.assertFalse(any(row.get("weightUnknown") for row in self.preview(exercise=13)["rows"]))
        self.submit(plan, kind="plan", request="new-plan")
        actual = self.preview()
        self.assertTrue(all(row["weightUnknown"] for row in actual["rows"]))
        actual["rows"][1].pop("weightUnknown")
        actual["rows"][2].update(weight=17.5, weightUnknown=False)
        self.submit(actual)
        self.assertTrue(self.submit(actual)["alreadySaved"])
        first, second, third = self.records()
        self.assertEqual([(r["weight"], bool(r.get("weightUnknown"))) for r in self.records()],
                         [(0, True), (0, False), (17.5, False)])
        self.assertIsNone(first["e1rm"])
        self.assertNotIn("kg", diary_records.work_wire(first, False))
        self.assertEqual(diary_records.work_wire(second, False)["kg"], 0)
        self.assertEqual(third["volume"], 17.5 * 8)

    def test_unknown_stays_unknown_during_legacy_edit_without_weight(self):
        ident = self.write(completedSets=1)
        draft = self.preview(edit=ident)
        self.assertEqual([row["done"] for row in draft["rows"]], [True, False, False])
        for row in draft["rows"]:
            row.pop("weightUnknown")
            row.pop("weight")
        self.submit(draft, edit=ident)
        self.assertTrue(all(row["weightUnknown"] for row in self.records()))
        self.assertEqual([row["completedSets"] for row in self.records()], [1, 0, 0])

    def test_known_weight_preserved_when_omitted(self):
        ident = self.write(sets=1, weight=28, weightUnknown=False)
        draft = self.preview(edit=ident)
        draft["rows"][0].pop("weight")
        self.submit(draft, edit=ident)
        self.assertEqual(self.records()[0]["weight"], 28)

    def test_zero_and_nonzero_override_only_current_set(self):
        ident = self.write(sets=4, completedSets=1)
        payload = self.operation(ident, weight=0)
        saved = self.step(payload)
        self.assertTrue(self.step(payload)["alreadySaved"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.step(dict(payload, requestId="stale-sample"))
        first, second, third, fourth = self.records()
        self.assertEqual(second["id"], saved["id"])
        self.assertTrue(first["weightUnknown"])
        self.assertNotIn("weightUnknown", second)
        self.assertEqual(second["weight"], 0)
        self.assertTrue(third["weightUnknown"] and fourth["weightUnknown"])
        self.step(self.operation(third["id"], key="override-next", weight=15))
        self.assertEqual([(r["weight"], r["completedSets"], bool(r.get("weightUnknown"))) for r in self.records()],
                         [(0, 1, True), (0, 1, False), (15, 1, False), (0, 0, True)])

    def test_step_unmeasured_and_replace_only_remaining(self):
        ident = self.write()
        self.step(self.operation(ident))
        self.assertTrue(self.records()[0]["weightUnknown"])
        self.step(self.operation(ident, "replace", "replace-next", exerciseId=4))
        self.assertEqual([row["exerciseId"] for row in self.records()], [1, 4, 4])
        self.assertTrue(all(row["weightUnknown"] for row in self.records()))
        self.step(self.operation(self.records()[1]["id"], "replace", "replace-again", exerciseId=13))
        self.assertEqual([bool(row.get("weightUnknown")) for row in self.records()], [True, False, False])
        self.assertEqual([row["completedSets"] for row in self.records()], [1, 0, 0])

    def test_unmeasured_history_never_infers_low_warmup(self):
        unknown = dict(weightUnknown=True, weight=0, reps=4)
        known = dict(weight=36, reps=4)
        self.assertEqual(workout_sets.classify([unknown, known, known]), ["work"] * 3)
        self.assertEqual(workout_sets.classify([{**unknown, "phaseOverride": "warmup"}, known, known]),
                         ["warmup", "work", "work"])
        self.write(date=self.yesterday, phase="warmup", sets=1, completedSets=1)
        self.write(date=self.yesterday, sets=1, completedSets=1)
        self.assertTrue(all(row["weightUnknown"] for row in self.preview()["rows"]))
        self.write(weight=36, weightUnknown=False, sets=2)
        self.assertEqual([row["weight"] for row in self.preview()["rows"]], [36, 36])

    def test_invalid_unknown_flags_rejected_without_writes(self):
        for bad in (dict(weight=10, weightUnknown=True), dict(weight=0, weightUnknown=1),
                    dict(weight=0, weightUnknown=True, measure="seconds", durationSeconds=30),
                    dict(weightUnknown=False)):
            preview = self.preview()
            preview["rows"] = [{"reps": 5, "done": True, **bad}]
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.submit(preview)
        self.assertEqual(self.records(), [])

    def test_plan_mode_cannot_replace_actual_or_failed_attempts(self):
        done = self.write(completedSets=1)
        failed = self.write(failed=True)
        before = self.records()
        for ident in (done, failed):
            with self.subTest(ident=ident), self.assertRaisesRegex(ValueError, "剩余组"):
                self.preview(edit=ident, kind="plan")
            self.assertTrue(self.preview(edit=ident, kind="record")["rows"])
        self.assertEqual(self.records(), before)


if __name__ == "__main__":
    unittest.main()
