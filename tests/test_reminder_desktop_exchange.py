"""Local browser handoff, temporary notebook, simulated clock and claim channel only."""
from concurrent.futures import Future
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import diary_auto as auto, reminders, schedule
import test_diary_auto as fixture
import test_diary_browser as browser


class ReminderDesktopExchange(TestCase):
    def setUp(self):
        b = self.browser = browser.BrowserTest()
        self.addCleanup(b.doCleanups)
        b.setUp()
        b.args.update(scopes=["training", "schedule", "meals"])
        b.start()
        grant = b.send("claim", ticket=b.token, identity=browser.ACCESS)
        self.assertEqual(grant["code"], "propose")
        self.db, self.pc, self.day = b.db, b.pc, browser.TODAY
        reply = dict(browser.ACCESS, first=self.day, scopes=grant["scopes"], device=grant["device"])
        self.assertEqual(b.send("approve", result=reply)["code"], "connected")
        self.journal = fixture.Journal(auto.grant(self.db))
        self.journal.features["trainingClock"] = True
        b.store.reminder_sync_status = self.pc.snapshot
        with self.db:
            schedule.save(self.db, 2, dict(training="18:00", notifyTraining=True, lunch="12:00", notifyMeal=True))
            b.store.write(self.db, 2, "workouts", "POST", None, dict(
                date=self.day, exerciseId=4, sets=2, reps=5, weight=55, completedSets=0))
        self.assertIsNone(self.claim())
        self.sync("11:59")
        self.assertTrue(self.sync("12:00")["verified"])

    def sync(self, clock="17:45", *, scheduled=False):
        """Drive a complete desktop cycle inline using the isolated loopback route."""
        post = self.pc.link.post

        def bridge(kind, packet, future):
            post(kind, packet, future)
            transfer = self.browser.send("poll")
            self.assertEqual(transfer["code"], "request")
            reply = self.journal(transfer["request"])
            if "result" in reply:
                reply["result"].update(browser.ACCESS)
            self.assertEqual(self.browser.send("reply", id=transfer["id"], value=reply)["code"], "ok")

        self.pc.reload_grant()
        with patch("desktop_diary.datetime", wraps=datetime) as service_clock, patch.object(
                self.pc.link, "post", side_effect=bridge), patch(
                "desktop_diary.Thread", side_effect=lambda target, **_: SimpleNamespace(start=target)):
            service_clock.now.side_effect = lambda tz=None: self.at(clock).astimezone(tz)
            if scheduled:
                self.pc.tick()
            else:
                self.pc.run()
        result = self.pc.snapshot()
        self.assertEqual(result["code"], "on")
        self.assertFalse(result["invalid"])
        return result

    def at(self, clock):
        return datetime.fromisoformat(self.day+"T"+clock)

    def claim(self, clock="17:45"):
        with self.db:
            return reminders.claim(self.browser.store, self.db, 2, self.at(clock), "test")

    def gap(self):
        self.pc.link.last_seen -= 65
        self.assertEqual(self.pc.snapshot()["code"], "offline")
        self.assertFalse(self.pc.snapshot()["verified"])
        self.assertIsNone(self.claim())

    def test_a_check_started_just_before_due_is_not_a_fresh_completion_check(self):
        self.assertTrue(self.sync("17:44:59")["verified"])
        (kind, key), = self.journal.records()["records"]
        value = self.journal.records()["records"][kind, key]
        self.journal.change(kind, key, {**value, "completedSets": 2})
        count = len(self.journal.calls)
        self.assertIsNone(self.claim())
        self.assertIsNone(self.claim("17:46"))
        self.assertEqual(len(self.journal.calls), count)
        self.assertTrue(self.sync("17:46:29")["verified"])
        self.assertIsNone(self.claim("17:46:29"))

    def test_due_time_and_snooze_need_their_own_confirmation(self):
        self.assertIsNone(self.claim())
        self.assertTrue(self.sync()["verified"])
        event = self.claim()
        self.assertEqual(event["task"], "training")
        with self.db:
            reminders.change(self.browser.store, self.db, 2, dict(event, action="later"), self.at("17:45"))
        self.assertTrue(self.sync("17:54:50")["verified"])
        self.assertIsNone(self.claim("17:55"))
        self.assertTrue(self.sync("17:56:20")["verified"])
        self.assertEqual(self.claim("17:56:20")["task"], "training")
        self.assertIsNone(self.claim("17:56:21"))

    def resume(self):
        with patch("desktop_browser.WAIT", 0):
            self.assertEqual(self.browser.send("poll")["code"], "idle")
        snapshot = self.pc.snapshot()
        self.assertFalse(snapshot["verified"])
        self.assertEqual(snapshot["code"], "offline")
        self.assertEqual(self.pc.next, 0)

    def test_empty_poll_after_sleep_is_not_a_new_check_of_completed_work(self):
        self.gap()
        (kind, key), = self.journal.records()["records"]
        value = self.journal.records()["records"][kind, key]
        self.journal.change(kind, key, {**value, "completedSets": 2})
        self.resume()
        self.assertIsNone(self.claim())
        self.assertTrue(self.sync()["verified"])
        self.assertIsNone(self.claim())
        saved, = self.browser.store.records(self.db, 2, "workouts")
        self.assertEqual(saved["completedSets"], 2)

    def test_unchanged_task_recovers_once_after_a_new_check(self):
        self.gap()
        self.resume()
        self.assertIsNone(self.claim())
        self.assertTrue(self.sync(scheduled=True)["verified"])
        self.assertEqual(self.claim("17:46")["task"], "training")
        self.assertIsNone(self.claim("17:46:01"))

    def test_failed_retry_requires_another_read_and_no_replay_after_completion(self):
        self.sync()
        event = self.claim()
        with self.db:
            reminders.receipt(self.browser.store, self.db, 2, dict(event, outcome="failed"),
                              self.at("17:45:01"))
        self.assertIsNone(self.claim("17:45:31"))
        (kind, key), = self.journal.records()["records"]
        value = self.journal.records()["records"][kind, key]
        self.journal.change(kind, key, {**value, "completedSets": 2})
        self.assertTrue(self.sync("17:46:30")["verified"])
        self.assertIsNone(self.claim("17:46:30"))
        self.assertEqual(self.db.execute("SELECT status FROM reminder_state").fetchone()[0], "failed")
        self.assertEqual(self.db.execute("SELECT attempts FROM reminder_delivery").fetchone()[0], 1)

    def test_retry_can_be_claimed_once_when_progress_is_still_unchanged(self):
        self.sync()
        event = self.claim()
        with self.db:
            reminders.receipt(self.browser.store, self.db, 2, dict(event, outcome="failed"),
                              self.at("17:45:01"))
        self.assertIsNone(self.claim("17:45:31"))
        self.assertTrue(self.sync("17:46:30")["verified"])
        second = self.claim("17:46:30")
        self.assertEqual((second["task"], second["attempts"]), ("training", 2))
        self.assertIsNone(self.claim("17:46:31"))

    def test_late_reply_does_not_revive_a_request_from_before_sleep(self):
        tab = self.pc.link
        future = Future()
        tab.post("request", dict(action="index"), future)
        first = self.browser.send("poll")
        self.assertEqual(first["code"], "request")
        self.gap()
        self.assertEqual(self.browser.send("reply", id=first["id"], value={})["code"], "stale")
        self.assertIsInstance(future.exception(timeout=1), auto.LinkError)
        self.assertIsNone(self.claim())
        self.assertTrue(self.sync()["verified"])
        self.assertEqual(self.claim("17:46")["task"], "training")

    def test_suspended_poll_cannot_release_a_queued_packet_after_sleep(self):
        tab = self.pc.link
        future = Future()
        self.assertIsNone(tab.accept(dict(kind="poll", tab=self.browser.key)))
        tab.post("request", dict(action="index"), future)
        self.gap()
        self.assertEqual(tab.take(), {"code":"idle"})
        self.assertIsInstance(future.exception(timeout=1), auto.LinkError)
        self.assertFalse(self.pc.snapshot()["verified"])
        self.assertIsNone(self.claim())
        self.assertTrue(self.sync()["verified"])

    def test_completed_lunch_retires_unshown_claim_and_leaves_training_intact(self):
        lunch = self.claim("12:00")
        self.assertEqual(lunch["task"], "lunch")
        self.gap()
        self.journal.change("meal", "served", dict(slot="午餐",
            dishes=[dict(name="米饭",items=[dict(foodId=1,grams=104)])]))
        self.resume()
        with self.assertRaises(ValueError):
            reminders.validate(self.browser.store, self.db, 2, lunch, self.at("12:00:10"))
        self.assertTrue(self.sync("12:01")["verified"])
        self.assertIsNone(self.claim("12:01"))
        with self.assertRaises(ValueError):
            reminders.receipt(self.browser.store, self.db, 2, dict(lunch, outcome="accepted"), self.at("12:01"))
        self.assertEqual(len(self.browser.store.records(self.db, 2, "meals")), 1)
        self.assertTrue(self.sync()["verified"])
        self.assertEqual(self.claim()["task"], "training")

    def test_profile_switch_retires_a_pending_claim(self):
        self.sync()
        event = self.claim()
        self.pc.command("mode", dict(mode="demo"))
        self.assertFalse(self.pc.snapshot()["enabled"])
        with self.assertRaises(ValueError):
            reminders.validate(self.browser.store, self.db, 2, event, self.at("17:45:03"))
        self.pc.command("mode", dict(mode="personal"))
        self.assertFalse(self.pc.snapshot()["verified"])
        with self.assertRaises(ValueError):
            reminders.validate(self.browser.store, self.db, 2, event, self.at("17:45:05"))

    def test_remote_move_after_snooze_suppresses_the_old_prompt(self):
        self.sync()
        event = self.claim()
        with self.db:
            reminders.change(self.browser.store, self.db, 2, dict(event, action="later"), self.at("17:45"))
        self.gap()
        self.journal.change("slot", "training", {"clock":"19:30"})
        self.resume()
        self.assertIsNone(self.claim("17:55"))
        self.assertTrue(self.sync()["verified"])
        self.assertIsNone(self.claim("17:55"))
        self.assertIsNone(self.claim("19:15"))
        self.assertTrue(self.sync("19:15")["verified"])
        self.assertEqual(self.claim("19:15")["task"], "training")
        self.assertIsNone(self.claim("19:15:01"))
