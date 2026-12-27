"""Exercises local preview, adoption and rollback against a synthetic clock and a memory-only diary."""

from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import daily_tasks, diary_records, next_training as training, schedule, store, workout_sets


class Clock(date):
    @classmethod
    def today(cls):
        return cls(2024, 3, 2)


def day(delta=0):
    return (Clock.today() + timedelta(days=delta)).isoformat()


class NextTrainingV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = store.Store(Path(root) / "reference.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.enterContext(patch.object(store, "date", Clock))
        self.enterContext(patch.object(training, "date", Clock))
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.seed.backup(self.db)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.profile(trainingDays=3, experience="进阶", equipment="杠铃、固定器械", goals=["提升力量"])

    def profile(self, **fields):
        self.store.write(self.db, 2, "profile", "PUT", None, fields)

    def plan(self, offset=0, **changes):
        row = dict(date=day(offset), exerciseId=1, sets=6, completedSets=0, reps=8, rest=180, weight=45)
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

    def undo(self, result, uid=2, **changes):
        return training.undo(self.db, uid, self.store, dict(confirm=True, undoToken=result["undoToken"]) | changes)

    def test_read_only_time_cap_preserves_partial_progress_and_undo(self):
        ident = self.plan(sets=9, completedSets=3, effort=7.5, targets={"weight": [45, 48]}, notes="仅留训练记录")
        before, total = self.rows(), self.db.total_changes
        draft = self.draft(minutes=10)
        row, = draft["items"]
        self.assertEqual((row["completedSets"], row["remainingSets"], row["proposal"]["sets"]), (3, 6, 3))
        self.assertIsNone(row["actual"])
        self.assertEqual(row["changedFields"], ["sets"])
        self.assertEqual(row["editableFields"], ["sets"])
        self.assertTrue(row["canApply"])
        self.assertLessEqual(draft["estimatedMinutes"], 10)
        self.assertEqual(draft["context"]["todayWorkingSets"], 3)
        for values in ({"confirm": False}, {"edits": {row["key"]: {"sets": 7}}},
                       {"edits": {row["key"]: {"weight": 8}}}, {"items": []}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.accept(draft, **values)
        self.assertEqual(total, self.db.total_changes)
        result = self.accept(draft)
        self.assertTrue(self.accept(draft)["repeated"])
        self.assertEqual(self.rows()[ident], {**before[ident], "sets": 6})
        self.assertFalse(self.draft(minutes=10)["items"][0]["canApply"])
        self.assertNotIn("仅留训练记录", json.dumps([draft, result], ensure_ascii=False))
        with self.assertRaises(ValueError):
            self.undo(result, uid=1)
        with self.assertRaises(ValueError):
            self.undo(result, confirm=False)
        self.assertEqual(self.undo(result)["restored"], 1)
        self.assertTrue(self.undo(result)["repeated"])
        self.assertEqual(self.rows(), before)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)

    def test_partial_time_intervals_never_rewrite_completed_durations(self):
        self.plan(exerciseId=10, sets=3, completedSets=1, weight=0, measure="seconds",
                  durationSeconds=540, minutes=9)
        before = self.rows()
        draft = self.draft(minutes=7)
        self.assertEqual(draft["items"], [])
        self.assertEqual(draft["deferred"][0]["sets"], 2)
        self.assertEqual(self.rows(), before)

    def test_existing_and_generated_moves_partial_selection_and_unknown_weight(self):
        ident = self.plan(weight=0, weightUnknown=True)
        draft = self.draft(parts=["quadriceps", "chest"])
        old, new = draft["items"]
        self.assertFalse(old["canApply"])
        self.assertEqual(old["recordId"], ident)
        self.assertTrue(new["proposal"]["weightUnknown"])
        pending = self.accept(draft, items=[new["key"]])
        row = self.rows()[pending["ids"][0]]
        self.assertEqual(row["completedSets"], 0)
        self.assertNotIn("kg", diary_records.work_wire(row, False))
        self.undo(pending)
        self.assertEqual(list(self.rows()), [ident])
        draft = self.draft()
        key = draft["items"][0]["key"]
        update = self.accept(draft, requestId="weight-choice", edits={key: {"weight": 32.5, "reps": 7}})
        self.assertEqual(self.rows()[ident]["weight"], 32.5)
        self.assertNotIn("weightUnknown", self.rows()[ident])
        self.undo(update)
        self.assertTrue(self.rows()[ident]["weightUnknown"])

    def test_candidate_history_filters_variant_role_units_attempts_and_day(self):
        prior = self.plan(-6, completedSets=4, weight=44, setRole="backoff")
        self.plan(-5, completedSets=4, weight=71, setRole="top")
        self.plan(-4, completedSets=4, weight=63, setRole="backoff", perSide=True)
        self.plan(-3, completedSets=4, weight=52, setRole="backoff", reps=1)
        self.plan(-2, completedSets=4, weight=65, exerciseId=4)
        self.plan(-1, completedSets=4, weight=21, phase="warmup")
        self.plan(-1, failed=True, weight=88)
        self.plan(-1, weight=77)
        self.plan(completedSets=1, setRole="backoff")
        self.plan(phase="warmup")
        row, warmup = self.draft()["items"]
        self.assertEqual(row["actual"]["recordIds"], [prior])
        self.assertEqual(row["actual"]["weight"], 44)
        self.assertIsNone(warmup["actual"])
        self.assertFalse(training.same_movement({"exerciseId": 1}, {"exerciseId": 1, "measure": "seconds"}))
        self.assertTrue(training.same_movement({"exerciseId": 1}, {"exerciseId": 1, "measure": "reps"}))
        self.assertFalse(training.same_movement({}, {}))

    def test_fatigue_can_bound_a_shorter_set_with_a_higher_repetition_reference(self):
        self.plan(-3, sets=3, completedSets=3, reps=11, weight=47.5)
        self.plan(1, reps=6, weight=50)
        candidate, = self.draft(fatigue=9)["items"]
        self.assertTrue(candidate["actual"]["comparable"])
        self.assertEqual(candidate["proposal"]["weight"], 42.7)
        self.assertEqual(candidate["proposal"]["sets"], 2)
        self.assertFalse(self.rows()[candidate["recordId"]]["done"])

    def test_longer_set_without_comparable_load_stays_unknown_despite_fatigue(self):
        self.profile(trainingPlanner={"split": "custom", "customDays": [["chest", "back"]],
                                      "goal": "strength-endurance", "method": "circuit"})
        self.plan(-8, exerciseId=4, sets=3, reps=8, weight=38, completedSets=3)
        row = self.draft(fatigue=9)["items"][0]
        self.assertEqual(row["exerciseId"], 4)
        self.assertGreater(row["proposal"]["reps"], 8)
        self.assertFalse(row["actual"]["comparable"])
        self.assertTrue(row["proposal"]["weightUnknown"])
        self.assertEqual(row["proposal"]["weight"], 0)
        self.assertNotIn("负重参考", "".join(row["reasons"]))
        self.plan(1, exerciseId=4, reps=12, weight=28)
        original = self.draft(fatigue=9)["items"][0]
        self.assertEqual(original["proposal"]["weight"], 28)
        self.assertNotIn("weightUnknown", original["proposal"])

    def test_working_sets_cannot_be_created_from_text_and_private_notes_never_round_trip(self):
        self.plan(sets=9, notes="草稿备注", pain="本地填写")
        self.profile(equipment="杠铃，额外说明", performanceGoal="个人意向")
        parsed = training.parse_preferences("想练腿，十五分钟，已做完四组")
        self.assertEqual(parsed["reportedCompletedSets"], 4)
        self.assertNotIn("reportedCompletedSets", training.parse_preferences("还没练完四组"))
        total = self.db.total_changes
        draft = self.draft(**parsed["preferences"])
        self.assertEqual(draft["context"]["todayWorkingSets"], 0)
        self.assertEqual(total, self.db.total_changes)
        encoded = json.dumps(draft, ensure_ascii=False)
        for marker in ("草稿备注", "本地填写", "额外说明", "个人意向"):
            self.assertNotIn(marker, encoded)

    def test_known_zero_and_unmeasured_have_paired_changes(self):
        ident = self.plan(weight=0, weightUnknown=True, sets=4)
        draft = self.draft(minutes=24)
        key = draft["items"][0]["key"]
        result = self.accept(draft, edits={key: {"weight": 0}})
        self.assertEqual(self.rows()[ident]["weight"], 0)
        self.assertNotIn("weightUnknown", self.rows()[ident])
        self.assertEqual(self.undo(result)["restored"], 1)
        self.assertTrue(self.rows()[ident]["weightUnknown"])

    def test_main_lift_progress_separate_from_other_moves_and_warmups(self):
        self.plan(phase="warmup", sets=2, completedSets=2)
        self.plan(sets=5, completedSets=3)
        self.plan(sets=1, completedSets=1)
        self.plan(exerciseId=4, sets=3, completedSets=2)
        parsed = training.parse_preferences("主项已经完成了四组，还有二十五分钟")
        self.assertEqual(parsed["reportedCompletedSets"], 4)
        self.assertTrue(parsed["reportedMain"])
        ctx = self.draft(**parsed["preferences"])["context"]
        self.assertEqual(ctx["todayWorkingSets"], 6)
        self.assertEqual([r["completedSets"] for r in ctx["todayProgress"]], [4, 2])

    def test_undo_skips_executed_or_edited_even_if_changed_back(self):
        ids = [self.plan(exerciseId=exercise) for exercise in (1, 4, 5, 7)]
        draft = self.draft()
        result = self.accept(draft, edits={item["key"]: {"sets": 4} for item in draft["items"]})
        self.update(ids[1], completedSets=1)
        self.update(ids[2], weight=56)
        self.update(ids[2], weight=45)
        self.store.write(self.db, 2, "workouts", "DELETE", ids[-1], {})
        self.plan(exerciseId=7, sets=4)
        reverted = self.undo(result)
        self.assertEqual((reverted["restored"], reverted["skipped"]), (1, 3))
        self.assertEqual([w["sets"] for w in self.rows().values()], [6, 4, 4, 4])
        self.assertEqual(self.rows()[ids[1]]["completedSets"], 1)
        again = self.undo(result)
        self.assertTrue(again["repeated"])
        self.assertEqual((again["restored"], again["skipped"]), (1, 3))

    def test_undo_refuses_modified_expired_or_pending_export(self):
        self.plan()
        result = self.accept(self.draft(minutes=9))
        before, total = self.rows(), self.db.total_changes
        tamper = json.loads(json.dumps(result["undoToken"]))
        tamper["rows"][0]["before"]["sets"] = 35
        with self.assertRaises(ValueError):
            self.undo(result, undoToken=tamper)
        with patch.object(training, "time", return_value=tamper["at"] + training.UNDO_SECONDS + 1):
            with self.assertRaises(workout_sets.StaleWorkout):
                self.undo(result)
        self.assertEqual(self.db.total_changes, total)
        self.db.execute("INSERT INTO diary_outbox VALUES(2,?,?,?)", ("sample", day(), "{}"))
        with self.assertRaises(workout_sets.StaleWorkout):
            self.undo(result)
        self.assertEqual(self.rows(), before)
        self.db.execute("DELETE FROM diary_outbox")
        self.assertEqual(self.undo(result)["restored"], 1)

    def test_browser_number_roundtrip_and_different_grant(self):
        ident = self.plan(weight=46.0)
        draft = self.draft()
        result = self.accept(draft, edits={draft["items"][0]["key"]: {"weight": 34}})
        token = json.loads(json.dumps(result["undoToken"]), parse_float=lambda value: int(float(value)))
        self.assertEqual(self.undo(result, undoToken=token)["restored"], 1)
        self.assertEqual(self.rows()[ident]["weight"], 46)
        again = self.accept(self.draft(minutes=6), requestId="second-selection")
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("local-test", "sample", day()))
        with self.assertRaises(ValueError):
            self.undo(again)
        self.assertNotEqual(self.rows()[ident]["sets"], 6)

    def test_staged_export_holds_adoption_until_the_batch_is_resolved(self):
        self.plan()
        draft = self.draft(minutes=7)
        self.db.execute("INSERT INTO diary_outbox VALUES(2,?,?,?)", ("sample", day(), "{}"))
        before = self.rows()
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)
        self.assertEqual(self.rows(), before)
        self.db.execute("DELETE FROM diary_outbox")
        self.assertFalse(self.accept(draft)["repeated"])

    def test_set_order_comes_from_editor_and_keeps_started_rows_untouched(self):
        actual = self.plan(sets=1, completedSets=1, weight=13, phase="warmup", rest=30)
        work = self.plan(sets=1, weight=50)
        warm = self.plan(sets=1, weight=22, phase="warmup", rest=120)
        group = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (2)").lastrowid
        self.db.executemany("INSERT INTO workout_set_members VALUES(?,?,?,?)",
                            [(actual, group, 1, "warmup"), (warm, group, 2, "warmup"), (work, group, 3, "work")])
        original = self.rows()
        draft = self.draft(minutes=8)
        first, second = draft["items"]
        self.assertEqual([first["recordId"], second["recordId"]], [warm, work])
        self.assertNotIn("sets", second["editableFields"])
        with self.assertRaises(ValueError):
            self.accept(draft, items=[second["key"]], edits={second["key"]: {"sets": 2}})
        saved = self.accept(draft, items=[second["key"]], edits={second["key"]: {"weight": 44}})
        self.assertEqual(self.rows()[actual], original[actual])
        self.assertEqual(self.rows()[work]["setIndex"], 3)
        self.assertEqual(self.rows()[work]["weight"], 44)
        self.db.execute("UPDATE workout_set_members SET position=4 WHERE workout_id=?", (work,))
        self.assertEqual(self.undo(saved)["skipped"], 1)
        self.assertEqual(self.rows()[work]["weight"], 44)

    def test_edited_rest_includes_unedited_sets_in_duration(self):
        first, second = self.plan(sets=1, rest=30), self.plan(sets=1, rest=30)
        group = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (2)").lastrowid
        self.db.executemany("INSERT INTO workout_set_members VALUES(?,?,?,?)",
                            [(first, group, 1, "work"), (second, group, 2, "work")])
        draft = self.draft(minutes=6)
        key = draft["items"][0]["key"]
        with self.assertRaisesRegex(ValueError, "超出可用时长"):
            self.accept(draft, items=[key], edits={key: {"rest": 360}})
        self.assertEqual(self.rows()[first]["rest"], 30)

    def test_partial_selection_rechecks_full_retained_dose(self):
        self.plan()
        self.plan(exerciseId=4)
        draft = self.draft(minutes=11)
        keys = [item["key"] for item in draft["items"]]
        self.assertEqual(len(keys), 2)
        before = self.db.total_changes

        def estimate(chosen):
            return training.review(self.db, 2, self.store, day(), dict(
                token=draft["token"], preferences=draft["preferences"], items=chosen))

        self.assertTrue(estimate(keys[:1])["over"])
        self.assertFalse(estimate(keys)["over"])
        self.assertEqual(before, self.db.total_changes)
        with self.assertRaisesRegex(ValueError, "超出可用时长"):
            self.accept(draft, items=keys[:1])
        self.assertEqual(before, self.db.total_changes)

    def test_edit_whitelist_time_budget_and_atomicity(self):
        first, second = self.plan(), self.plan(exerciseId=4)
        draft = self.draft(minutes=11)
        keys = [item["key"] for item in draft["items"]]
        self.assertEqual(len(keys), 2)
        before, total = self.rows(), self.db.total_changes
        for edit in ({"sets": 11}, {"completedSets": 1}, {"weight": True}, {"weight": "21"},
                     {"videoTiming": {}}, {"reps": -1}, {"rest": 10000}, {"phase": "warmup"}, {"notes": "备注"}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.accept(draft, edits={keys[1]: edit})
        with self.assertRaises(ValueError):
            self.accept(draft, items=[keys[1]], edits={keys[0]: {"sets": 1}})
        self.assertEqual(self.db.total_changes, total)
        original = self.store.write

        def simulated_error(db, uid, kind, method, ident, values):
            if ident == second:
                raise ValueError("第二项写入失败")
            return original(db, uid, kind, method, ident, values)

        with patch.object(self.store, "write", side_effect=simulated_error), self.assertRaisesRegex(ValueError, "第二项"):
            self.accept(draft, items=list(reversed(keys)))
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.accept(draft, items=list(reversed(keys)))["ids"], [first, second])

    def test_current_day_food_only_missing_macros_and_invalidation(self):
        self.plan(1)
        draft = self.draft(minutes=8)
        self.assertIsNone(draft["context"]["nutrition"]["kcal"])
        for d in (day(-1), day()):
            self.store.write(self.db, 2, "meals", "POST", None, {
                "date": d, "name": "午餐", "dishes": [{"name": "合成餐", "portionGrams": 100}],
                "labelSource": "标签", "labelValues": {"kcal": 330, "protein": 10}})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)
        newer = self.draft(selected=day(1), minutes=8)
        self.assertEqual(newer["context"]["nutrition"],
                         dict(date=day(), mealCount=1, kcal=330, protein=10, carbs=None, fat=None,
                              complete=False, partial=True))
        self.assertNotIn("合成餐", json.dumps(newer, ensure_ascii=False))

    def test_new_progress_schedule_or_recovery_rejects_stale_preview(self):
        ident = self.plan()
        draft = self.draft(minutes=9)
        self.update(ident, completedSets=2)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)
        self.update(ident, completedSets=0)
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)
        draft = self.draft(minutes=9)
        daily_tasks.update(self.db, 2, day(), {"task": "training", "clock": "14:00"})
        schedule.save(self.db, 2, {"duration": 6})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(draft)
        scheduled = self.draft(minutes=9)
        self.assertEqual(scheduled["context"]["schedule"]["clock"], "14:00")
        self.assertLessEqual(scheduled["estimatedMinutes"], 6)
        schedule.add_busy(self.db, 2, day(), {"start": "14:00", "end": "15:00"})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(scheduled)
        conflict = self.draft(minutes=9)
        self.assertTrue(conflict["context"]["schedule"]["conflict"])
        self.store.write(self.db, 2, "metrics", "POST", None, {"date": day(), "sleep": 5.5, "fatigue": 9})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(conflict)
        self.assertEqual(self.draft()["readiness"]["status"], "cautious")

    def test_strict_http_cannot_drop_calendar_context(self):
        self.plan()
        no_calendar = training.preview(self.store.state(self.db, 2, day()), day(), {"minutes": 7})
        total = self.db.total_changes
        with self.assertRaises(workout_sets.StaleWorkout):
            self.accept(no_calendar)
        self.assertEqual(self.db.total_changes, total)


if __name__ == "__main__":
    unittest.main()
