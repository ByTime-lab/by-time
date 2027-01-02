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
        self.status = dict(enabled=True, code="on", verified=True, checked=CHECKED,
                           checkedSince=at("17:45").astimezone().isoformat())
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

    def toggle(self, clock, value):
        reminders.mute(self.db, 2, dict(date=DAY, muted=value), at(clock))

    def restart(self):
        # Reopen a real disposable database so an in-memory flag cannot mask a replay.
        self.db.commit()
        store = Store(Path(self.enterContext(TemporaryDirectory())) / "reboot.sqlite3")
        other = self.enterContext(closing(store.connect()))
        self.db.backup(other)
        other.close()
        self.db = self.enterContext(closing(Store(store.path).connect()))

    def test_explicit_unmute_skips_existing_due_alerts_after_restart_but_not_new_ones(self):
        schedule.save(self.db, 2, dict(lunch="17:46", dinner="17:51", notifyMeal=True))
        self.toggle("17:40", True)
        self.assertIsNone(self.claim("17:45"))
        self.restart()
        self.toggle("17:50", False)
        self.restart()
        self.assertIsNone(self.claim("17:50", "tray"))
        self.assertIsNone(self.claim("17:50:20", "web"))
        self.assertEqual(self.claim("17:51")["task"], "dinner")
        self.assertIsNone(self.claim("17:51:01"))
        daily_tasks.update(self.db, 2, DAY, dict(task="lunch", clock="17:52"))
        self.assertEqual(self.claim("17:52")["task"], "lunch")
        daily_tasks.update(self.db, 2, DAY, dict(task="training", clock="19:30"))
        self.assertEqual(self.claim("19:15", "tray")["task"], "training")
        self.assertIsNone(self.claim("19:15", "web"))

    def test_unmute_noop_does_not_suppress_new_task_in_same_minute(self):
        self.toggle("17:45", False)
        self.assertEqual(self.claim("17:45")["task"], "training")

    def test_silenced_occurrence_does_not_replay_on_revoke_or_reconnect(self):
        self.bind()
        self.toggle("17:40", True)
        self.toggle("17:46", False)
        self.restart()
        self.db.execute("DELETE FROM diary_auto WHERE user_id=2")
        self.assertIsNone(self.claim("17:47", "tray"))
        self.db.execute("DELETE FROM diary_consent WHERE user_id=2")
        self.bind('["training"]')
        self.assertIsNone(self.claim("17:48", "web"))
        self.store.write(self.db, 2, "workouts", "DELETE", self.work, {})
        self.store.write(self.db, 2, "workouts", "POST", None, dict(
            exerciseId=9, date=DAY, sets=3, reps=6, weight=45, completedSets=0))
        self.assertIsNone(self.claim("17:48:50", "tray"))
        # Simulate the new plan being acknowledged, leaving the grant intact.
        self.assertEqual(self.db.execute("DELETE FROM diary_dirty WHERE user_id=2 AND day=?", (DAY,)).rowcount, 1)
        self.assertEqual(self.claim("17:49", "tray")["task"], "training")
        self.assertIsNone(self.claim("17:49:01", "web"))

    def test_connecting_after_unmute_preserves_the_local_missed_alert(self):
        self.toggle("17:40", True)
        self.toggle("17:46", False)
        self.bind()
        self.assertIsNone(self.claim("17:47"))
        daily_tasks.update(self.db, 2, DAY, dict(task="training", clock="19:30"))
        self.assertIsNone(self.claim("19:15"))
        self.assertEqual(self.db.execute("DELETE FROM diary_dirty WHERE user_id=2 AND day=?", (DAY,)).rowcount, 1)
        self.status["checkedSince"] = at("19:15").astimezone().isoformat()
        self.assertEqual(self.claim("19:15:01")["task"], "training")

    def test_unmute_allows_new_plan_at_the_same_time_but_not_old_after_quiet_settings_change(self):
        self.toggle("17:40", True)
        self.toggle("17:46", False)
        schedule.save(self.db, 2, dict(quietFrom="22:15", quietTo="06:00"))
        self.assertIsNone(self.claim("17:47"))
        self.store.write(self.db, 2, "workouts", "DELETE", self.work, {})
        self.store.write(self.db, 2, "workouts", "POST", None, dict(
            exerciseId=9, date=DAY, sets=3, reps=6, weight=45, completedSets=0))
        self.assertEqual(self.claim("17:48")["task"], "training")
        self.assertIsNone(self.claim("17:48:01"))

    def test_unmute_missing_alert_with_a_tomorrow_service_day_is_not_replayed(self):
        schedule.save(self.db, 2, dict(notifyBed=True, bed="00:27", quietFrom="00:00", quietTo="00:00"))
        self.toggle("23:55", True)
        self.toggle("23:59", False)
        self.restart()
        after = datetime.fromisoformat("2025-03-13T00:01")
        self.assertIsNone(reminders.claim(self.store, self.db, 2, after, "test"))

    def test_unmute_cross_midnight_uses_alert_day_not_just_service_day(self):
        schedule.save(self.db, 2, dict(training="00:14", quietFrom="00:00", quietTo="00:00"))
        self.toggle("00:00", True)
        self.assertIsNone(self.claim("00:01"))
        self.toggle("00:02", False)
        self.restart()
        self.assertIsNone(self.claim("00:02:20"))
        daily_tasks.update(self.db,2,DAY,dict(task="training",clock="00:18"))
        self.assertEqual(self.claim("00:03")["startAt"], DAY+"T00:18")

    def test_unmute_preserves_new_snooze_only_if_it_is_still_upcoming(self):
        self.change(self.claim(),"later")
        self.toggle("17:46", True)
        self.toggle("17:53", False)
        self.assertEqual(self.claim("17:55")["task"], "training")
        self.assertIsNone(self.claim("17:55:01"))

    def test_unmute_skips_expired_snooze_even_if_the_app_did_not_poll(self):
        self.change(self.claim(),"later")
        self.toggle("17:46", True)
        self.toggle("17:57", False)
        self.assertIsNone(self.claim("17:57"))
        self.assertFalse(reminders.muted(self.db, 2, DAY))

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
                      {"checkedSince":None}, {"checkedSince":"invalid"}, {"checkedSince":at("17:45").isoformat()},
                      {"checkedSince":at("17:45:01").astimezone().isoformat()},
                      {"checkedSince":at("17:44:59").astimezone().isoformat()},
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
        self.bind('["reviews","meals","recovery"]')
        self.store.reminder_sync_status = lambda: self.fail("应仅查询相关联的同步授权")
        self.assertEqual(self.claim()["task"], "training")

    def test_training_scope_does_not_delay_local_lunch_due_at_the_same_time(self):
        schedule.save(self.db, 2, dict(notifyMeal=True, lunch="17:45"))
        self.bind('["training"]')
        self.status.update(checkedSince=at("17:44:10").astimezone().isoformat())
        self.assertEqual(self.claim()["task"], "lunch")
        self.assertIsNone(self.claim())
        self.status.update(checkedSince=at("17:46:10").astimezone().isoformat())
        self.assertEqual(self.claim("17:46:10")["task"], "training")
        self.assertIsNone(self.claim("17:46:11"))

    def test_check_must_be_on_the_local_alert_day_even_for_an_earlier_due_time(self):
        schedule.save(self.db, 2, dict(quietFrom="00:00", quietTo="00:00"))
        daily_tasks.update(self.db, 2, DAY, dict(task="training", clock="00:12"))
        self.bind()
        self.status["checkedSince"] = datetime.fromisoformat("2025-03-11T23:59:59").astimezone().isoformat()
        self.assertIsNone(self.claim("00:01"))
        self.status["checkedSince"] = at("00:01:30").astimezone().isoformat()
        self.assertEqual(self.claim("00:01:30")["task"], "training")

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
