"""Independent local-only authorization and replay checks for training drafts."""
from contextlib import closing
from copy import deepcopy
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import daily_tasks, diary_records, next_training as training, store, workout_sets


class Clock(date):
    @classmethod
    def today(cls):
        return cls(2025, 3, 4)


DAY = Clock.today().isoformat()
NEXT = "2025-03-05"
UID = 2


class DraftGuard(TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = store.Store(Path(root) / "plans.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        for module in (store, training, workout_sets):
            self.enterContext(patch.object(module, "date", Clock))
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.seed.backup(self.db)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.store.write(self.db, UID, "profile", "PUT", None, dict(
            trainingDays=3, experience="进阶", equipment="杠铃、固定器械", goals=["提升力量"]))
        self.original = dict(date=DAY, exerciseId=1, sets=5, completedSets=0, reps=8, rest=100, weight=45)
        self.rid = self.store.write(self.db, UID, "workouts", "POST", None, self.original)["id"]

    def rows(self):
        return self.store.records(self.db, UID, "workouts")

    def grant(self):
        self.db.execute("INSERT INTO diary_consent VALUES(?,?,?,?)", (UID,"local","example-a",DAY))
        self.db.execute("INSERT INTO diary_auto(user_id,device,first,scopes) VALUES(?,?,?,?)",
                        (UID,"test-device",DAY,'["training"]'))

    def draft(self):
        first = training.preview_for_db(self.db, UID, self.store, DAY, {"fatigue":9})
        item, = first["items"]
        return dict(confirm=True, token=first["token"], requestId="draft-accept",
                    preferences=first["preferences"], items=[item["key"]])

    def apply(self, data, uid=UID, day=DAY):
        return training.apply(self.db, uid, self.store, day, data, require_context=True)

    def undo(self, result, uid=UID):
        return training.undo(self.db, uid, self.store, dict(confirm=True, undoToken=result["undoToken"]))

    def step(self, action="complete", **extra):
        return dict(id=self.rid, date=DAY, action=action, requestId="local-step",
                    revision=workout_sets.revision(self.db, UID, self.rows()), **extra)

    def perform(self, request, uid=UID):
        return workout_sets.step(self.store, self.db, uid, request)

    def group(self):
        view = workout_sets.preview(self.store, self.db, UID, DAY, 1, "plan", self.rid)
        data = {key:view[key] for key in ("date","exerciseId","revision","rows")}
        data.update(kind="plan", requestId="make-group", editId=self.rid)
        saved = workout_sets.save(self.store, self.db, UID, data)
        self.assertTrue(workout_sets.save(self.store, self.db, UID, data)["alreadySaved"])
        return saved["ids"]

    def test_adoption_and_undo_are_bound_to_the_caller_and_selected_day(self):
        draft = self.draft()
        before = self.rows()
        with self.assertRaises(ValueError):
            self.apply(draft, uid=1)
        with self.assertRaises(ValueError):
            self.apply(draft, day=NEXT)
        with self.assertRaises(ValueError):
            self.apply(dict(draft, confirm=1))
        self.assertEqual(self.rows(), before)
        result = self.apply(draft)
        self.assertTrue(self.apply(draft)["repeated"])
        accepted = self.rows()
        tampered = deepcopy(result)
        tampered["undoToken"]["date"] = NEXT
        with self.assertRaises(ValueError):
            self.undo(tampered)
        with self.assertRaises(ValueError):
            self.undo(result, uid=1)
        self.assertEqual(self.rows(), accepted)
        self.assertEqual(self.undo(result)["restored"], 1)
        self.assertTrue(self.undo(result)["repeated"])
        with self.assertRaises(ValueError):
            self.apply(draft)
        self.assertEqual(self.rows(), before)

    def test_draft_cannot_be_adopted_after_switching_shared_diary_account(self):
        self.grant()
        draft = self.draft()
        before = self.rows()
        self.db.execute("UPDATE diary_consent SET account='example-b' WHERE user_id=?", (UID,))
        with self.assertRaises(ValueError):
            self.apply(draft)
        self.assertEqual(self.rows(), before)

    def test_scope_change_invalidates_adoption_receipt_and_undo(self):
        self.grant()
        draft = self.draft()
        saved = self.apply(draft)
        before = self.rows()
        self.db.execute("UPDATE diary_auto SET scopes='[]' WHERE user_id=?", (UID,))
        with self.assertRaises(ValueError):
            self.undo(saved)
        with self.assertRaises(ValueError):
            self.apply(draft)
        self.assertEqual(self.rows(), before)

    def test_pending_scope_change_invalidates_old_draft(self):
        self.grant()
        draft = self.draft()
        before = self.rows()
        self.db.execute("INSERT INTO diary_policy VALUES(?,?,?)", (UID, NEXT,'["meals"]'))
        with self.assertRaises(ValueError):
            self.apply(draft)
        self.assertEqual(self.rows(), before)

    def test_queued_analysis_decision_prevents_overwriting_the_same_day(self):
        self.grant()
        draft = self.draft()
        before = self.rows()
        self.db.execute("INSERT INTO diary_decision VALUES(?,?,?,?,?)", (UID, DAY,"sample","{}","queued"))
        with self.assertRaises(ValueError):
            self.apply(draft)
        self.assertEqual(self.rows(), before)
        self.db.execute("DELETE FROM diary_decision")
        result = self.apply(self.draft())
        self.db.execute("INSERT INTO diary_decision VALUES(?,?,?,?,?)", (UID, DAY,"sample","{}","queued"))
        with self.assertRaises(ValueError):
            self.undo(result)
        self.assertNotEqual(before, self.rows())

    def test_unchanged_replay_does_not_falsely_block_undo(self):
        draft = self.draft()
        original = self.rows()
        saved = self.apply(draft)
        self.store.write(self.db, UID, "workouts", "PUT", self.rid, {"weight":self.rows()[0]["weight"]})
        self.assertEqual(self.undo(saved)["restored"], 1)
        self.assertEqual(self.rows(), original)

    def test_move_away_and_back_is_a_real_edit_undo_must_not_overwrite(self):
        saved = self.apply(self.draft())
        for day in (NEXT, DAY):
            self.store.write(self.db, UID, "workouts", "PUT", self.rid, {"date":day})
        current = self.rows()
        self.assertEqual(self.undo(saved)["skipped"], 1)
        self.assertEqual(self.rows(), current)

    def test_replacing_all_remaining_sets_must_verify_every_affected_row_on_retry(self):
        ids = self.group()
        request = self.step("replace", exerciseId=2)
        self.perform(request)
        self.assertTrue(self.perform(request)["alreadySaved"])
        self.store.write(self.db, UID, "workouts", "PUT", ids[-1], {"weight":31})
        after = self.rows()
        with self.assertRaises(ValueError):
            self.perform(request)
        self.assertEqual(self.rows(), after)

    def test_manual_skip_during_open_set_editor_must_not_be_silently_reverted(self):
        request = self.step()
        diary_records.apply_day(self.store, self.db, UID, DAY,
            [dict(kind="slot",id="training",value={"status":"skipped"})], False)
        before = self.rows()
        with self.assertRaises(ValueError):
            self.perform(request)
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.db.execute("SELECT status FROM daily_tasks WHERE user_id=? AND date=? "
                                        "AND task='training'", (UID, DAY)).fetchone()[0], "skipped")

    def test_another_task_does_not_block_a_current_completion(self):
        request = self.step()
        daily_tasks.update(self.db, UID, DAY, dict(task="lunch",status="done"))
        self.assertFalse(self.perform(request)["alreadySaved"])
        self.assertTrue(self.perform(request)["alreadySaved"])
        self.assertEqual(self.rows()[0]["completedSets"], 1)

    def test_steps_cannot_be_retargeted_to_another_profile_date_or_recreated_record(self):
        request = self.step()
        with self.assertRaises(ValueError):
            self.perform(request, uid=1)
        with self.assertRaises(ValueError):
            self.perform(dict(request, date=NEXT))
        self.perform(request)
        # This plan has a prescribed rest. The first actual is now split
        # from the four pending sets so the plan isn't reported as real rest.
        # Retire the whole exercise to force SQLite to reuse its first id.
        rows = sorted(self.rows(), key=lambda r: r["setIndex"])
        self.assertEqual([r["completedSets"] for r in rows], [1, 0, 0, 0, 0])
        self.assertEqual(len({r["setGroup"] for r in rows}), 1)
        self.assertEqual(rows[0]["id"], self.rid)
        self.assertIsNone(rows[0].get("rest"))
        self.assertEqual([r.get("rest") for r in rows[1:]], [100] * 4)
        for row in reversed(rows):
            self.store.write(self.db, UID, "workouts", "DELETE", row["id"], {})
        replacement = self.store.write(self.db, UID, "workouts", "POST", None, self.original)
        self.assertEqual(replacement["id"], self.rid)
        with self.assertRaises(ValueError):
            self.perform(request)
        self.assertEqual(self.rows()[0]["completedSets"], 0)

    def test_single_set_replay_also_rejects_reused_row_id_without_group_members(self):
        single = dict(self.original, sets=1)
        self.store.write(self.db, UID, "workouts", "PUT", self.rid, single)
        request = self.step()
        self.perform(request)
        self.assertTrue(self.perform(request)["alreadySaved"])
        self.store.write(self.db, UID, "workouts", "DELETE", self.rid, {})
        replacement = self.store.write(self.db, UID, "workouts", "POST", None, single)
        self.assertEqual(replacement["id"], self.rid)
        with self.assertRaises(ValueError):
            self.perform(request)
        self.assertEqual(self.rows()[0]["completedSets"], 0)
