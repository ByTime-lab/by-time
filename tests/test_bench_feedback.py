"""Local pause feedback before and after a change to the source exercise."""

from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import bench_feedback, diary_records, next_training as training, store, workout_sets


class Clock(date):
    @classmethod
    def today(cls):
        return cls(2024, 3, 2)


def day(delta=0):
    return (Clock.today() + timedelta(days=delta)).isoformat()


class BenchFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = store.Store(Path(root) / "reference.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.enterContext(patch.object(store, "date", Clock))
        self.enterContext(patch.object(training, "date", Clock))
        self.enterContext(patch.object(bench_feedback, "date", Clock))
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.seed.backup(self.db)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.profile(trainingDays=3, experience="进阶", equipment="杠铃、固定器械", goals=["提升力量"])

    def profile(self, **fields):
        self.store.write(self.db, 2, "profile", "PUT", None, fields)

    def plan(self, offset=0, **changes):
        row = dict(date=day(offset), exerciseId=4, sets=6, completedSets=0, reps=8, rest=180, weight=45)
        return self.store.write(self.db, 2, "workouts", "POST", None, {**row, **changes})["id"]

    def update(self, ident, **changes):
        return self.store.write(self.db, 2, "workouts", "PUT", ident, changes)

    def rows(self):
        return {row["id"]: row for row in self.store.records(self.db, 2, "workouts")}

    def draft(self, selected=None, **preferences):
        return training.preview_for_db(self.db, 2, self.store, selected or day(), preferences)

    def accept(self, draft, **changes):
        fields = dict(confirm=True, token=draft["token"], requestId="sample-choice",
                      preferences=draft["preferences"], items=[item["key"] for item in draft["items"]])
        return training.apply(self.db, 2, self.store, day(), {**fields, **changes}, require_context=True)

    def state(self):
        return bench_feedback.state(self.db, 2, list(self.rows().values()), day())

    def note(self, ident, **options):
        request = dict(id=ident, date=self.rows()[ident]["date"], goal=1.25, outcome="missed", remind=True,
                       revision=self.state()["revision"], action="save", confirm=True)
        return bench_feedback.change(self.store, self.db, 2, {**request, **options})["benchFeedback"]

    def test_make_change_remove_invalidates_only_the_previews_not_the_workouts(self):
        source = self.plan(-4, completedSets=6, effort=7)
        self.plan()
        self.plan(exerciseId=1)
        before = self.rows()
        wire = [diary_records.work_wire(row, True) for row in before.values()]
        plain = self.draft()
        prior = self.note(source)
        cue = prior["cue"]
        self.assertEqual(cue, dict(id=source, date=day(-4), goal=1.25, target=day()))
        hinted = self.draft()
        self.assertNotEqual(plain["token"], hinted["token"])
        self.assertEqual([item["proposal"] for item in plain["items"]],
                         [item["proposal"] for item in hinted["items"]])
        self.assertEqual([item["exerciseId"] for item in hinted["items"] if item.get("benchCue")], [4])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(plain)
        updated = self.note(source, goal=1.5)
        self.assertEqual(updated["cue"]["goal"], 1.5)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(hinted)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.note(source, revision=prior["revision"])
        self.assertEqual(before, self.rows())
        self.assertEqual(wire, [diary_records.work_wire(row, True) for row in self.rows().values()])
        self.assertNotIn("goal", json.dumps(wire, ensure_ascii=False))
        remove = dict(id=source, date=day(-4), revision=updated["revision"], action="remove", confirm=True)
        bench_feedback.change(self.store, self.db, 2, remove)
        self.assertEqual(self.state()["items"], [])
        self.assertNotIn("benchCue", self.draft()["context"])
        self.assertEqual(before, self.rows())

    def test_stale_source_requires_new_confirmation_even_after_exact_reversal(self):
        source = self.plan(-1, completedSets=6)
        self.plan()
        self.note(source)
        draft = self.draft()
        for weight in (46.5, 45):
            self.update(source, weight=weight)
            self.assertTrue(self.state()["items"][0]["stale"])
            self.assertIsNone(self.state()["cue"])
            with self.assertRaises(workout_sets.StaleWorkout):
                self.accept(draft)
        self.assertEqual(self.note(source)["cue"]["id"], source)
        self.update(source, completedSets=0)
        self.update(source, completedSets=6)
        self.assertEqual(self.state()["items"], [])

    def test_failed_attempt_consumes_next_session_hint_but_not_warmup_or_other_movement(self):
        source = self.plan(-2, completedSets=3)
        self.note(source)
        self.plan(phase="warmup", completedSets=2)
        self.plan(exerciseId=1, completedSets=2)
        self.assertTrue(self.state()["cue"])
        self.plan(sets=1, reps=1, failed=True)
        self.assertIsNone(self.state()["cue"])
        with self.assertRaises(ValueError):
            self.note(source, goal=2)
        self.assertEqual(self.state()["items"][0]["goal"], 1.25)

    def test_single_active_reminder_per_user_with_no_future_or_negative_duration(self):
        source = self.plan(-2, completedSets=3)
        second = self.plan(-2, completedSets=1)
        self.note(source)
        state = self.note(second, goal=None, outcome="unclear")
        self.assertEqual(state["cue"]["id"], second)
        self.assertEqual(sum(r["remind"] for r in state["items"]), 1)
        for error in [{"goal":v} for v in (-.5, True, float("inf"), 3.027, 41)] + [
                {"remind":1},{"confirm":1},{"date":day(1)},{"outcome":"unchecked"},{"sample":"extra"}]:
            with self.assertRaises(ValueError):
                self.note(source, **error)
            self.assertEqual(state, self.state())

    def test_identical_deleted_workout_cannot_inherit_open_step_with_reused_id(self):
        source = self.plan()
        before = list(self.rows().values())
        token = workout_sets.revision(self.db, 2, before)
        self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (source,))
        self.assertEqual(self.plan(), source)
        self.assertEqual(before, list(self.rows().values()))
        self.assertNotEqual(token, workout_sets.revision(self.db, 2, before))
        with self.assertRaises(workout_sets.StaleWorkout):
            workout_sets.step(self.store, self.db, 2, dict(id=source, date=day(), action="complete",
                              requestId="older-step-test", revision=token))
        self.assertEqual(before, list(self.rows().values()))
