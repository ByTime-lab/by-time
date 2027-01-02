"""In-memory day changes and local reminder leases. No OS notification or transport."""
from contextlib import closing
from datetime import date, datetime, time
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import daily_tasks, day_agent, reminders, schedule
from backend.store import Store


class DayReminderUndo(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        root.mkdir(parents=True, exist_ok=True)
        folder = cls.enterClassContext(TemporaryDirectory(dir=root))
        cls.store = Store(Path(folder) / "empty.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))
        cls.day = date.today().isoformat()
        schedule.save(cls.seed, 2, dict(training="18:00", dinner="20:30", duration=90,
                                        notifyTraining=True, notifyMeal=True))
        for exercise, sets in [(4, 6), (9, 5), (30, 4)]:
            cls.store.write(cls.seed, 2, "workouts", "POST", None, dict(
                date=cls.day, exerciseId=exercise, sets=sets, reps=5, weight=75, rest=180))
        cls.seed.commit()

    def reset(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.seed.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")

    def at(self, clock):
        return datetime.combine(date.fromisoformat(self.day), time.fromisoformat(clock))

    def claim(self, clock, channel="test"):
        return reminders.claim(self.store, self.db, 2, self.at(clock), channel)

    def event(self, clock, key="training"):
        return next((e for e in reminders.events(self.store, self.db, 2, self.at(clock))
                     if e["task"]==key and e["date"]==self.day), None)

    def change(self, event, action, clock="17:45"):
        reminders.change(self.store, self.db, 2, dict(event, action=action), self.at(clock))

    def move(self, at="17:46", clock="19:30"):
        args = dict(date=self.day, constraints=dict(clock=clock, minutes=35, keep=4))
        view = day_agent.dispatch(self.store, self.db, 2, "preview", args, now=self.at(at))
        self.assertTrue(view["options"])
        args.update(token=view["token"], choice=view["options"][0]["id"], confirm=True, requestId="move-00001")
        saved = day_agent.dispatch(self.store, self.db, 2, "apply", args, now=self.at(at))
        self.assertTrue(saved["applied"])
        return saved["undoToken"]

    def undo(self, token, clock="17:47"):
        return day_agent.dispatch(self.store, self.db, 2, "undo",
                                  dict(date=self.day, undoToken=token, confirm=True), now=self.at(clock))

    def test_return_to_already_claimed_slot_never_creates_a_second_claim(self):
        for status in ("claimed", "accepted", "failed", "dismiss", "cancel"):
            with self.subTest(status=status):
                self.reset()
                first = self.claim("17:45", "tray")
                if status in ("accepted", "failed"):
                    reminders.receipt(self.store, self.db, 2, dict(first, outcome=status), self.at("17:45"))
                elif status != "claimed":
                    self.change(first, status)
                token = self.move()
                self.assertTrue(self.undo(token)["undone"])
                self.assertTrue(self.undo(token)["repeated"])
                self.assertIsNone(self.claim("17:47", "web"))
                with self.assertRaises(ValueError):
                    reminders.validate(self.store, self.db, 2, first, self.at("17:47"))
                if status in ("accepted", "failed"):
                    proof = reminders.history(self.db, 2, self.at("17:47"))[0]["receipt"]
                    self.assertEqual(proof["status"], status)
                    self.assertEqual(proof["delivery"], "unknown")

    def test_undo_keeps_only_the_existing_unexpired_snooze(self):
        self.reset()
        self.change(self.claim("17:45", "web"), "later")
        token = self.move()
        self.assertTrue(self.event("17:46")["at"].endswith("19:15"))
        self.undo(token)
        self.assertIsNone(self.claim("17:47"))
        self.assertIsNone(self.claim("17:54:59"))
        self.assertEqual(self.claim("17:55", "tray")["task"], "training")
        self.assertIsNone(self.claim("17:55", "web"))
        self.assertIsNone(self.claim("19:15"))

    def test_deadline_passed_during_move_does_not_release_a_backlog(self):
        for mode in ("missed", "muted", "snoozed"):
            with self.subTest(mode=mode):
                self.reset()
                if mode=="muted":
                    for muted in (True, False):
                        reminders.mute(self.db, 2, dict(date=self.day, muted=muted), self.at("17:45"))
                if mode=="snoozed":
                    self.change(self.claim("17:45"), "later")
                token = self.move("17:42" if mode=="missed" else "17:46")
                end = "17:55:01" if mode=="snoozed" else "17:47"
                self.undo(token, end)
                self.assertIsNone(self.claim(end))
                daily_tasks.update(self.db, 2, self.day, dict(task="training", clock="19:30"))
                self.assertEqual(self.claim("19:15")["task"], "training")

    def test_shortening_without_a_new_clock_keeps_upcoming_and_snoozed_reminders(self):
        for mode in ("upcoming", "snoozed", "muted"):
            with self.subTest(mode=mode):
                self.reset()
                if mode=="snoozed":
                    self.change(self.claim("17:45"), "later")
                elif mode=="muted":
                    for muted in (True, False):
                        reminders.mute(self.db, 2, dict(date=self.day, muted=muted), self.at("17:45"))
                clock = "17:42" if mode=="upcoming" else "17:46"
                token = self.move(clock, "18:00")
                if mode!="upcoming":
                    self.assertIsNone(self.claim(clock))
                self.undo(token, "17:43" if mode=="upcoming" else "17:47")
                if mode=="upcoming":
                    self.assertEqual(self.claim("17:45")["task"], "training")
                else:
                    self.assertIsNone(self.claim("17:47"))
                    if mode=="snoozed":
                        self.assertEqual(self.claim("17:55")["task"], "training")

    def test_dinner_snooze_is_not_lost_when_training_changes(self):
        self.reset()
        daily_tasks.update(self.db, 2, self.day, dict(task="dinner", clock="19:30"))
        meal = self.claim("19:30")
        self.assertEqual(meal["task"], "dinner")
        self.change(meal, "later", "19:30")
        token = self.move("19:30", "19:35")
        self.assertNotEqual(self.event("19:31","dinner")["startAt"], self.day+"T19:30")
        self.undo(token, "19:32")
        self.assertIsNone(self.claim("19:32"))
        self.assertEqual(self.claim("19:40")["task"], "dinner")
        self.assertIsNone(self.claim("19:40"))

    def test_shortening_must_keep_an_explicit_snooze_chosen_after_apply(self):
        self.reset()
        token = self.move("17:42", "18:00")
        self.change(self.claim("17:45"), "later")
        self.undo(token)
        self.assertIsNone(self.claim("17:54"))
        self.assertEqual(self.claim("17:55")["task"], "training")

    def test_immediate_undo_cannot_repeat_a_claim_in_the_same_second(self):
        self.reset()
        self.claim("17:45")
        self.undo(self.move("17:45"), "17:45")
        self.assertIsNone(self.claim("17:45"))

    def test_upcoming_original_alert_is_still_delivered_once_at_the_due_minute(self):
        self.reset()
        self.undo(self.move("17:40"), "17:45")
        self.assertEqual(self.claim("17:45")["task"], "training")
        self.assertIsNone(self.claim("17:45"))

    def test_snooze_eligible_on_restart_never_revives_the_old_lease(self):
        self.reset()
        old=self.claim("17:45", "tray")
        self.change(old, "later")
        token = self.move()
        self.db.commit()
        fresh = self.enterContext(closing(sqlite3.connect(":memory:")))
        fresh.row_factory = sqlite3.Row
        self.db.backup(fresh)
        self.db = fresh
        self.undo(token)
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, 2, old, self.at("17:47"))
        self.assertIsNone(self.claim("17:47"))
        self.assertEqual(self.claim("17:55")["task"], "training")

    def test_foreign_edit_to_notifications_prevents_restoring_the_old_snooze(self):
        self.reset()
        self.change(self.claim("17:45"), "later")
        token = self.move()
        for muted in (True, False):
            reminders.mute(self.db, 2, dict(date=self.day, muted=muted), self.at("17:46"))
        self.undo(token)
        self.assertIsNone(self.claim("17:47"))
        self.assertIsNone(self.claim("17:55"))

    def test_replacing_grant_cannot_restore_or_replay_a_snooze(self):
        self.reset()
        self.change(self.claim("17:45"), "later")
        token = self.move()
        self.db.execute("INSERT INTO diary_consent VALUES(2,'fixture','synthetic','stub')")
        with self.assertRaises(ValueError):
            self.undo(token)
        self.assertIsNone(self.claim("17:55"))

    def test_newer_user_cancellation_survives_plan_undo(self):
        self.reset()
        self.change(self.claim("17:45"),"later")
        token = self.move()
        self.change(self.event("17:46"),"cancel","17:46")
        self.undo(token)
        self.assertIsNone(self.claim("17:47"))
        self.assertIsNone(self.claim("17:55"))
        self.assertEqual(self.event("17:55")["status"],"cancel")

    def test_user_can_still_restore_an_explicitly_cancelled_future_alert(self):
        self.reset()
        self.change(self.event("17:40"), "cancel", "17:40")
        token = self.move("17:41")
        self.undo(token, "17:42")
        self.change(self.event("17:43"), "restore", "17:43")
        self.assertEqual(self.claim("17:45")["task"], "training")

    def test_pre_upgrade_receipt_has_no_authority_to_replay_an_elapsed_reminder(self):
        self.reset()
        self.claim("17:45")
        token = self.move()
        self.db.execute("UPDATE day_adjustments SET snapshot=json_remove(snapshot,'$.alerts') "
                        "WHERE user_id=2 AND handle=?", (token,))
        self.assertTrue(self.undo(token)["undone"])
        self.assertIsNone(self.claim("17:47"))

    def test_snapshot_does_not_contain_a_reusable_notification_claim(self):
        self.reset()
        first = self.claim("17:45")
        self.change(first, "later")
        token = self.move()
        raw = self.db.execute("SELECT snapshot FROM day_adjustments WHERE handle=?", (token,)).fetchone()[0]
        for forbidden in (first["claimId"], "claimId", "channel", "claim_id", "claimed_at", "attempts"):
            self.assertNotIn(forbidden, raw)
