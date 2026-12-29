"""Synthetic checks only. No network, OS alerts, diary credentials or system clock changes."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from backend import daily_tasks, diary_records, reminders, schedule
from backend.store import Store


DAY = "2025-03-12"
CHECKED = datetime.now(timezone.utc).isoformat(timespec="seconds")


def at(clock):
    return datetime.fromisoformat(DAY+"T"+clock)


class ReminderSyncGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        root.mkdir(parents=True, exist_ok=True)
        folder = cls.enterClassContext(TemporaryDirectory(dir=root))
        cls.store = Store(Path(folder) / "synthetic.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.seed.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")
        schedule.save(self.db, 2, dict(training="18:00", notifyTraining=True))
        self.work = self.store.write(self.db, 2, "workouts", "POST", None, dict(
            exerciseId=4, date=DAY, sets=3, reps=6, weight=60, completedSets=0))["id"]
        self.status = dict(enabled=True, code="on", verified=True, checked=CHECKED)
        self.store.reminder_sync_status = lambda: self.status
        self.addCleanup(delattr, self.store, "reminder_sync_status")

    def bind(self, scopes='["schedule","training"]'):
        self.db.execute("INSERT INTO diary_consent VALUES(2,'fixture','synthetic','stub')")
        self.db.execute("INSERT INTO diary_auto(user_id,device,first,scopes,checked) VALUES(2,'sample',?,?,?)",
                        (DAY, scopes, CHECKED))

    def claim(self, clock="17:45", channel="test"):
        return reminders.claim(self.store, self.db, 2, at(clock), channel)

    def change(self, event, action, clock="17:45"):
        return reminders.change(self.store, self.db, 2, dict(event, action=action), at(clock))

    def test_reschedule_after_snooze_then_only_one_channel_may_claim(self):
        original = self.claim()
        self.assertEqual(original["startAt"], DAY+"T18:00")
        self.change(original, "later")
        delayed = reminders.events(self.store, self.db, 2, at("17:45"))[0]
        self.assertEqual((delayed["at"], delayed["taskRevision"]), (DAY+"T17:55", original["taskRevision"]))
        daily_tasks.update(self.db, 2, DAY, dict(task="training", clock="19:30", revision=original["taskRevision"]))
        self.assertIsNone(self.claim("17:55", "tray"))
        with self.assertRaises(ValueError):
            self.change(delayed, "skip", "17:55")
        self.assertIsNone(self.claim("19:14:59"))
        event = self.claim("19:15", "tray")
        self.assertEqual((event["task"],event["at"],event["startAt"]), ("training", DAY+"T19:15", DAY+"T19:30"))
        self.assertNotEqual(event["taskRevision"], original["taskRevision"])
        self.assertIsNone(self.claim("19:15", "web"))
        reminders.validate(self.store, self.db, 2, event, at("19:15"))
        reminders.receipt(self.store, self.db, 2, dict(event, outcome="accepted"), at("19:15"))
        self.assertIsNone(self.claim("19:15:01", "web"))

    def test_disconnected_or_uncertain_snapshot_never_claims_a_synced_task(self):
        self.bind()
        for patch in ({"code":"offline"}, {"code":"syncing"}, {"verified":False}, {"verified":1},
                      {"enabled":False}, {"checked":None}, {"checked":"other"}):
            with self.subTest(flag=tuple(patch)):
                self.store.reminder_sync_status = lambda: {**self.status, **patch}
                self.assertIsNone(self.claim())
        self.store.reminder_sync_status = lambda: (_ for _ in ()).throw(RuntimeError("stub"))
        self.assertIsNone(self.claim())
        self.assertEqual(self.db.execute("SELECT count(*) FROM reminder_state").fetchone()[0], 0)
        self.store.reminder_sync_status = lambda: self.status
        self.assertEqual(self.claim()["task"], "training")

    def test_unrelated_scopes_do_not_disable_local_workouts(self):
        self.bind('["reviews"]')
        self.store.reminder_sync_status = lambda: self.fail("应仅查询相关联的同步授权")
        self.assertEqual(self.claim()["task"], "training")

    def test_recent_completion_after_offline_prevents_stale_prompt(self):
        self.bind()
        self.status.update(code="offline",verified=False)
        self.assertIsNone(self.claim())
        self.store.write(self.db, 2, "workouts", "PUT", self.work, dict(completedSets=3))
        self.status.update(code="on",verified=True)
        self.assertIsNone(self.claim("17:46"))
        self.assertEqual(reminders.history(self.db, 2, at("17:46")), [])

    def test_scope_change_after_snooze_does_not_transfer_alert(self):
        self.bind()
        old = self.claim()
        self.change(old, "later")
        self.db.execute("DELETE FROM diary_auto WHERE user_id=2")
        self.assertIsNone(self.claim("17:55"))
        daily_tasks.update(self.db, 2, DAY, dict(task="training",clock="19:30"))
        self.assertIsNotNone(self.claim("19:15"))

    def test_progress_while_claimed_prevents_presentation_receipt_and_skip(self):
        self.bind()
        event = self.claim()
        self.status.update(code="offline", verified=False)
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, 2, event, at("17:45"))
        with self.assertRaises(ValueError):
            reminders.receipt(self.store, self.db, 2, dict(event,outcome="accepted"), at("17:45"))
        with self.assertRaises(ValueError):
            self.change(event, "skip")
        self.assertIsNone(self.claim("17:46", "tray"))

    def test_pending_or_ambiguous_day_is_held_even_if_desktop_reports_a_recent_success(self):
        self.bind()
        for table, query in (("diary_dirty","INSERT INTO diary_dirty VALUES(2,?)"),
                ("diary_outbox","INSERT INTO diary_outbox VALUES(2,'pending',?,'{}')"),
                ("diary_decision","INSERT INTO diary_decision VALUES(2,?,'test','{}','queued')"),
                ("diary_policy", """INSERT INTO diary_policy VALUES(2,?,'["training"]')""")):
            with self.subTest(table=table):
                self.db.execute(query,(DAY,))
                self.assertIsNone(self.claim())
                self.db.execute("DELETE FROM "+table+" WHERE user_id=2")
        self.assertIsNotNone(self.claim())

    def test_meal_import_suppresses_pending_reminder_without_using_title_or_notes(self):
        schedule.save(self.db, 2,dict(lunch="12:00",notifyMeal=True))
        self.bind('["meals"]')
        self.status.update(code="offline",verified=False)
        self.assertIsNone(self.claim("12:00"))
        lunch = dict(slot="午餐", dishes=[dict(name="样例",items=[dict(foodId=1,grams=90)])])
        operation = dict(kind="meal", id="example-meal", value=lunch)
        for _ in range(2):
            diary_records.apply_day(self.store, self.db, 2, DAY, [operation], False)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM meals WHERE user_id=2 AND date=?", (DAY,)).fetchone()[0], 1)
        self.db.execute("DELETE FROM diary_dirty")
        self.status.update(code="on",verified=True)
        self.assertIsNone(self.claim("12:01"))
        self.assertIsNone(self.claim("12:06"))

    def test_acceptance_times_are_distinct_from_the_plan_and_completion(self):
        event = self.claim(channel="tray")
        row, = reminders.history(self.db, 2, at("17:45"))
        self.assertIsNone(row["receipt"])
        for when in ("17:45:07","17:45:08"):
            reminders.receipt(self.store, self.db, 2, dict(event,outcome="accepted"), at(when))
        self.change(event, "later", "17:45:09")
        row, = reminders.history(self.db, 2, at("17:46"))
        self.assertTrue(row["superseded"])
        self.assertEqual(row["receipt"], dict(startAt=DAY+"T18:00", at=DAY+"T17:45",
            receivedAt=DAY+"T17:45:07",channel="tray",status="accepted",delivery="unknown"))
        self.assertNotIn(event["claimId"], str(row))
        self.store.write(self.db, 2, "workouts", "PUT", self.work, dict(completedSets=3))
        self.assertIsNone(self.claim("17:55:10"))
        self.assertEqual(reminders.history(self.db, 2, at("17:56"))[0]["receipt"], row["receipt"])
        self.assertEqual(reminders.history(self.db, 1, at("17:56")), [])

    def test_retry_history_never_turns_a_failed_receipt_into_delivery(self):
        event = self.claim(channel="tray")
        reminders.receipt(self.store, self.db, 2, dict(event,outcome="failed"), at("17:45:01"))
        self.assertIsNone(self.claim("17:45:30"))
        second = self.claim("17:45:31","web")
        row, = reminders.history(self.db, 2, at("17:45:31"))
        self.assertEqual(row["status"], "claimed")
        self.assertEqual(row["receipt"]["status"], "failed")
        self.assertEqual(row["receipt"]["channel"], "tray")
        reminders.receipt(self.store, self.db, 2, dict(second,outcome="accepted"), at("17:45:32"))
        self.change(second, "dismiss", "17:45:33")
        row, = reminders.history(self.db, 2, at("17:46"))
        self.assertEqual(row["status"], "dismissed")
        self.assertEqual(row["receipt"]["status"], "accepted")
        self.assertEqual(row["receipt"]["delivery"], "unknown")
        self.assertEqual(row["receipt"]["channel"], "web")
        self.assertEqual(row["receipt"]["receivedAt"], DAY+"T17:45:32")
