"""Offline reminder checks across diary imports, midnight and clock changes."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import daily_tasks, diary_records, local_agenda, reminders, schedule
from backend.store import Store
from desktop_reminders import DesktopReminders


OWNER = 2
DAY = "2023-09-10"
NOW = datetime.fromisoformat(DAY + "T15:15")
NEXT = (NOW.date() + timedelta(days=1)).isoformat()


class SimulatedDate(date):
    @classmethod
    def today(cls):
        return NOW.date()


class ReminderRecheck(TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = Store(Path(root) / "example.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.seed.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.enterContext(patch("backend.store.date", SimulatedDate))
        self.enterContext(patch("backend.local_agenda.date", SimulatedDate))
        self.save(training="15:30", notifyTraining=True)
        self.sync()
        self.db.commit()

    def save(self, **changes):
        return schedule.save(self.db, OWNER, changes)

    def sync(self, completed=0, *, name="杠铃深蹲", status=None):
        work = dict(name=name, measure="reps", phase="正式", sets=3, reps=6,
                    kg=30, completedSets=completed)
        operations = [dict(kind="work", id="a" * 32, value=work)]
        if status is not None:
            operations.append(dict(kind="slot", id="training", value=dict(status=status)))
        diary_records.apply_day(self.store, self.db, OWNER, DAY, operations, False)

    def claim(self, at=NOW, channel="web"):
        return reminders.claim(self.store, self.db, OWNER, at, channel)

    def result(self, event, outcome, at=NOW):
        return reminders.receipt(self.store, self.db, OWNER, dict(event, outcome=outcome), at)

    def check_inert(self, event, at):
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, OWNER, event, at)
        with self.assertRaises(ValueError):
            self.result(event, "accepted", at)
        with self.assertRaises(ValueError):
            reminders.change(self.store, self.db, OWNER, dict(event, action="skip"), at)

    def test_completed_import_is_not_a_pending_task_even_with_explicit_planned_slot(self):
        event = self.claim()
        self.sync(3, status="planned")
        self.check_inert(event, NOW)
        at = NOW + timedelta(minutes=14)
        state = {name: self.store.records(self.db, OWNER, name, DAY, DAY)
                 for name in ("workouts", "metrics", "meals")}
        agenda = daily_tasks.timeline(self.db, OWNER, dict(state, today=DAY), at)
        task = next(x for x in agenda["items"] if x["key"] == "training")
        self.assertEqual((agenda["completed"], agenda["total"], agenda["exercise"]), (3, 3, None))
        self.assertTrue(task["actual"])
        self.assertEqual(task["status"], "done")
        self.assertNotEqual(agenda["current"], "training")
        page = local_agenda.day_tasks(self.store, self.db, OWNER, DAY)
        self.assertEqual(next(r["status"] for r in page["items"] if r["key"] == "training"), "done")
        self.assertIsNone(self.claim(channel="tray"))

    def test_synced_alias_updates_current_work_and_retires_stale_banner(self):
        event = self.claim()
        self.sync(3, name="深蹲")
        self.sync(3, name="深蹲")
        self.check_inert(event, NOW)
        row, = self.store.records(self.db, OWNER, "workouts", DAY, DAY)
        self.assertEqual((row["name"], row["completedSets"]), ("杠铃深蹲", 3))
        self.assertFalse(self.db.execute("SELECT 1 FROM custom_exercises WHERE user_id=?", (OWNER,)).fetchone())
        self.assertIsNone(self.claim(channel="tray"))

    def test_same_import_during_dispatch_preserves_receipt_and_no_second_channel(self):
        event = self.claim(channel="tray")
        self.sync()
        self.assertEqual(self.result(event, "accepted")["status"], "accepted")
        self.assertIsNone(self.claim())

    def test_empty_slot_edit_preserves_unmodified_claim(self):
        event = self.claim()
        local_agenda.update_task(self.db, OWNER, DAY, dict(
            task="training", clock=None, status=None, revision=event["taskRevision"]))
        current = reminders.validate(self.store, self.db, OWNER, event, NOW)
        self.assertEqual(current["revision"], event["revision"])
        self.assertEqual(self.result(event, "accepted")["status"], "accepted")

    def test_failed_or_expired_claim_cannot_skip_but_current_schedule_still_can(self):
        for failure in ("failed", "unknown"):
            with self.subTest(outcome=failure):
                self.db.execute("SAVEPOINT attempt")
                try:
                    event = self.claim()
                    if failure == "failed":
                        self.result(event, "failed")
                        at = NOW
                    else:
                        at = NOW + reminders.ACK_WINDOW + timedelta(seconds=1)
                    with self.assertRaises(ValueError):
                        reminders.change(self.store, self.db, OWNER, dict(event, action="skip"), at)
                    fresh = next(r for r in reminders.events(self.store, self.db, OWNER, at)
                                 if r["date"] == DAY and r["task"] == "training")
                    self.assertEqual(fresh["status"], failure)
                    self.assertNotIn("claimId", fresh)
                    reminders.change(self.store, self.db, OWNER, dict(fresh, action="skip"), at)
                    self.assertEqual(self.db.execute(
                        "SELECT status FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",
                        (OWNER, DAY)).fetchone()[0], "skipped")
                finally:
                    self.db.execute("ROLLBACK TO attempt")
                    self.db.execute("RELEASE attempt")

    def test_completion_removes_advertised_retry_from_delivery_history(self):
        attempt = self.result(self.claim(), "failed")
        self.assertIsNotNone(attempt["retryAt"])
        self.sync(3)
        history, = reminders.history(self.db, OWNER, NOW)
        self.assertEqual(history["status"], "failed")
        self.assertIsNone(history["retryAt"])
        self.assertIsNone(self.claim(NOW + timedelta(seconds=35), "tray"))

    def test_disabled_channel_stops_advertising_a_retry(self):
        self.result(self.claim(), "failed")
        self.save(notifyTraining=False)
        history, = reminders.history(self.db, OWNER, NOW)
        self.assertEqual(history["status"], "failed")
        self.assertIsNone(history["retryAt"])
        self.assertIsNone(self.claim(NOW + timedelta(seconds=35), "tray"))

    def test_reenabling_notifications_does_not_revive_old_failed_retry(self):
        self.result(self.claim(), "failed")
        self.save(notifyTraining=False)
        self.save(notifyTraining=True)
        self.assertTrue(self.claim(NOW + timedelta(seconds=35), "tray") is None)

    def test_repeated_hour_does_not_extend_receipt_validity(self):
        east = NOW.replace(tzinfo=timezone(timedelta(hours=9)))
        west = (NOW + timedelta(seconds=40)).replace(tzinfo=timezone(timedelta(hours=8)))
        event = self.claim(east)
        self.assertGreater(west - east, reminders.ACK_WINDOW)
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, OWNER, event, west)
        with self.assertRaises(ValueError):
            self.result(event, "accepted", west)
        self.assertIsNone(self.claim(west, "tray"))

    def test_timeout_is_final_after_clock_correction(self):
        event = self.claim()
        late = NOW + reminders.ACK_WINDOW + timedelta(seconds=7)
        self.assertIsNone(self.claim(late, "tray"))
        history, = reminders.history(self.db, OWNER, late)
        self.assertEqual(history["status"], "unknown")
        corrected = NOW + timedelta(seconds=7)
        with self.assertRaises(ValueError):
            self.result(event, "accepted", corrected)
        self.assertIsNone(self.claim(corrected, "tray"))

    def midnight(self):
        daily_tasks.update(self.db, OWNER, DAY, dict(task="training", clock="00:14"))
        self.save(quietFrom="00:00", quietTo="00:00")
        return NOW.replace(hour=0, minute=0, second=2)

    def test_midnight_grace_claim_invalid_after_muting_current_day(self):
        at = self.midnight()
        event = self.claim(at)
        self.assertEqual(event["date"], DAY)
        self.assertNotEqual(event["at"][:10], DAY)
        reminders.mute(self.db, OWNER, dict(date=DAY, muted=True), at)
        self.check_inert(event, at)

    def test_midnight_grace_claim_is_not_restored_by_unmuting(self):
        at = self.midnight()
        event = self.claim(at)
        for flag in (True, False):
            reminders.mute(self.db, OWNER, dict(date=DAY, muted=flag), at)
        self.check_inert(event, at)

    def test_midnight_legitimate_confirmation_uses_next_service_day(self):
        at = self.midnight()
        event = self.claim(at - timedelta(seconds=6))
        self.assertEqual(event["date"], DAY)
        self.assertEqual(self.result(event, "accepted", at)["status"], "accepted")
        self.assertIsNone(self.claim(at, "tray"))

    def migrate(self, status, at):
        self.db.execute("INSERT INTO reminder_state VALUES(?,?,?,?,?)",
                        (OWNER, DAY, "training", DAY + "T" + at, status))
        for _ in range(2):
            self.db.executescript(reminders.SCHEMA)

    def test_legacy_snooze_cannot_fire_before_the_new_earliest_reminder(self):
        self.migrate("later", "12:26")
        self.assertTrue(self.claim(NOW.replace(hour=12, minute=26)) is None)
        self.assertEqual(self.claim()["at"], DAY + "T15:15")
        self.assertIsNone(self.claim(channel="tray"))

    def test_legacy_restored_slot_uses_the_current_plan_time(self):
        self.migrate("scheduled", "18:20")
        current = self.claim()
        self.assertIsNotNone(current)
        self.assertEqual(current["at"], DAY + "T15:15")
        self.assertIsNone(self.claim(NOW.replace(hour=18, minute=20)))

    def test_legacy_snooze_still_valid_after_upgrade(self):
        self.migrate("later", "15:25")
        self.assertIsNone(self.claim())
        at = NOW + timedelta(minutes=10)
        self.assertEqual(self.claim(at)["at"], DAY + "T15:25")
        self.assertIsNone(self.claim(at, "tray"))

    def test_legacy_cancel_remains_cancelled_after_clock_changes(self):
        self.migrate("cancel", "12:26")
        self.assertIsNone(self.claim())
        self.save(training="16:30")
        self.assertIsNone(self.claim(NOW + timedelta(hours=1)))

    def grant(self, user=OWNER):
        self.db.execute("INSERT INTO diary_consent VALUES(?,?,?,?)", (user, "local", "example", DAY))

    def test_grant_revocation_rejects_claim_and_pending_actions(self):
        self.grant()
        event = self.claim()
        self.db.execute("DELETE FROM diary_consent WHERE user_id=?", (OWNER,))
        self.grant()
        self.check_inert(event, NOW)
        with self.assertRaises(ValueError):
            daily_tasks.update(self.db, OWNER, DAY, dict(task="training", revision=event["taskRevision"],
                                                       status="skipped"))

    def test_another_profile_grant_change_does_not_affect_receipt(self):
        event = self.claim()
        self.grant(user=1)
        self.assertEqual(self.result(event, "accepted")["status"], "accepted")

    def choices(self):
        schedule.add_busy(self.db, OWNER, DAY, dict(start="15:00", end="16:00"))
        state = self.store.state(self.db, OWNER, DAY)
        state["agenda"] = daily_tasks.timeline(self.db, OWNER, state, NOW)
        summary = schedule.summary(self.db, OWNER, state, NOW)
        return {r["date"]: dict(choice=r, token=summary["token"]) for r in summary["choices"]}

    def move(self, proposal):
        return schedule.reschedule(self.store, self.db, OWNER, DAY, proposal, NOW)

    def make_local(self):
        self.db.execute("DELETE FROM diary_identity WHERE user_id=? AND kind='work'", (OWNER,))

    def test_linked_workout_keeps_its_identity_and_supports_same_day_changes(self):
        proposals = self.choices()
        if NEXT in proposals:
            with self.assertRaises(ValueError):
                self.move(proposals[NEXT])
        self.assertEqual(self.move(proposals[DAY])["date"], DAY)
        self.sync(3)
        row, = self.store.records(self.db, OWNER, "workouts")
        self.assertEqual((row["date"], row["completedSets"]), (DAY, 3))

    def test_pure_local_plan_can_change_date(self):
        self.make_local()
        self.assertEqual(self.move(self.choices()[NEXT])["date"], NEXT)
        row, = self.store.records(self.db, OWNER, "workouts")
        self.assertEqual(row["date"], NEXT)

    def test_new_queued_or_linked_workout_cannot_move_on_a_stale_choice(self):
        self.make_local()
        self.grant()
        self.db.execute("INSERT INTO diary_auto(user_id,device,first,scopes) VALUES(?,?,?,?)",
                        (OWNER, "test-device", DAY, '["schedule","training"]'))
        workout, = self.store.records(self.db, OWNER, "workouts")
        proposal = self.choices()[NEXT]
        for query, args in (
            ("INSERT INTO diary_identity VALUES(?,?,?,?)", (OWNER, "work", str(workout["id"]), "b" * 32)),
            ("INSERT INTO diary_outbox VALUES(?,?,?,?)", (OWNER, "batch", DAY, "{}")),
            ("INSERT INTO diary_outbox VALUES(?,?,?,?)", (OWNER, "batch", NEXT, "{}")),
            ("INSERT INTO diary_decision VALUES(?,?,?,?,?)", (OWNER, NEXT, "check", "{}", "queued")),
            ("INSERT INTO diary_policy VALUES(?,?,?)", (OWNER, DAY, '["training"]')),
        ):
            with self.subTest(query=query):
                self.db.execute("SAVEPOINT waiting")
                try:
                    self.db.execute(query, args)
                    with self.assertRaises(ValueError):
                        self.move(proposal)
                    self.assertEqual(self.store.records(self.db, OWNER, "workouts")[0]["date"], DAY)
                finally:
                    self.db.execute("ROLLBACK TO waiting")
                    self.db.execute("RELEASE waiting")

    def test_reschedule_approval_is_not_transferable_after_relinking(self):
        self.make_local()
        self.grant()
        proposal = self.choices()[DAY]
        self.db.execute("DELETE FROM diary_consent WHERE user_id=?", (OWNER,))
        self.grant()
        with self.assertRaises(ValueError):
            self.move(proposal)

    def route(self, method, key, body, uid=OWNER):
        self.db.commit()
        with self.db, patch("backend.reminders.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            return local_agenda.dispatch(self.store, self.db, uid, DAY, method, key, body)

    def overview(self, uid=OWNER):
        return self.route("GET", "schedule", {}, uid)

    def mute_form(self, page, value):
        return self.route("POST", "reminders/mute", dict(
            date=page["today"], muted=value, muteRevision=page["muteRevision"]))

    def test_settings_and_mute_require_their_own_current_version(self):
        page = self.overview()
        other = self.overview(1)
        for token in ({}, {"revision": None}, {"revision": page["muteRevision"]},
                      {"revision": other["revision"]}):
            with self.assertRaises(ValueError):
                self.route("PUT", "schedule", dict(token, notifyMeal=True))
        for token in ({}, {"muteRevision": None}, {"muteRevision": page["revision"]},
                      {"muteRevision": other["muteRevision"]}):
            with self.assertRaises(ValueError):
                self.route("POST", "reminders/mute", dict(token, date=DAY, muted=True))
        self.assertFalse(schedule.settings(self.db, OWNER)["notifyMeal"])
        self.assertFalse(reminders.muted(self.db, OWNER, DAY))

    def test_replaying_old_form_cannot_enable_notifications_after_they_were_disabled(self):
        first = self.overview()
        body = dict(revision=first["revision"], notifyMeal=True)
        self.route("PUT", "schedule", body)
        self.route("PUT", "schedule", dict(revision=self.overview()["revision"], notifyMeal=False))
        off = self.overview()
        self.route("PUT", "schedule", dict(revision=off["revision"], notifyMeal=True))
        self.route("PUT", "schedule", dict(revision=self.overview()["revision"], notifyMeal=False))
        self.assertNotEqual(off["revision"], self.overview()["revision"])
        with self.assertRaises(ValueError):
            self.route("PUT", "schedule", dict(revision=off["revision"], notifyMeal=True))
        self.assertFalse(schedule.settings(self.db, OWNER)["notifyMeal"])

    def test_noop_settings_preserve_living_claim_and_both_form_versions(self):
        event = self.claim()
        before = self.overview()
        self.route("PUT", "schedule", dict(revision=before["revision"], training="15:30"))
        self.mute_form(before, False)
        after = self.overview()
        self.assertEqual(before["revision"], after["revision"])
        self.assertEqual(before["muteRevision"], after["muteRevision"])
        self.assertEqual(self.result(event, "accepted")["status"], "accepted")
        self.assertIsNone(self.claim(channel="tray"))

    def test_replaying_old_unmute_cannot_reopen_a_silenced_day(self):
        self.mute_form(self.overview(), True)
        first = self.overview()
        self.mute_form(first, False)
        self.mute_form(self.overview(), True)
        with self.assertRaises(ValueError):
            self.mute_form(first, False)
        self.assertTrue(reminders.muted(self.db, OWNER, DAY))
        self.assertIsNone(self.claim())

    def test_grant_roundtrip_rejects_old_settings_mute_and_task_edit(self):
        self.grant()
        before = self.overview()
        event = next(r for r in before["events"] if r["date"] == DAY and r["task"] == "training")
        self.db.execute("DELETE FROM diary_consent WHERE user_id=?", (OWNER,))
        self.grant()
        with self.assertRaises(ValueError):
            self.route("PUT", "schedule", dict(revision=before["revision"], notifyMeal=True))
        with self.assertRaises(ValueError):
            self.mute_form(before, True)
        with self.assertRaises(ValueError):
            local_agenda.update_task(self.db, OWNER, DAY, dict(
                task="training", status="skipped", revision=event["taskRevision"]))
        after = self.overview()
        fresh = next(r for r in after["events"] if r["date"] == DAY and r["task"] == "training")
        self.mute_form(after, True)
        self.route("PUT", "schedule", dict(revision=after["revision"], notifyMeal=True))
        local_agenda.update_task(self.db, OWNER, DAY, dict(
            task="training", status="skipped", revision=fresh["taskRevision"]))
        self.assertTrue(reminders.muted(self.db, OWNER, DAY))
        self.assertTrue(schedule.settings(self.db, OWNER)["notifyMeal"])

    def test_legacy_task_edit_allowed_only_before_first_grant(self):
        edit = dict(task="training", clock="15:32")
        local_agenda.update_task(self.db, OWNER, DAY, edit)
        self.grant()
        with self.assertRaises(ValueError):
            local_agenda.update_task(self.db, OWNER, DAY, dict(edit, status="skipped"))
        self.db.execute("DELETE FROM diary_consent WHERE user_id=?", (OWNER,))
        with self.assertRaises(ValueError):
            local_agenda.update_task(self.db, OWNER, DAY, dict(edit, status="done"))
        self.assertEqual(tuple(self.db.execute(
            "SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task='training'",
            (OWNER, DAY)).fetchone()), ("15:32", None))


class TrayReentry(TestCase):
    """Only synthetic channel callbacks. No window, permissions or OS notifications."""

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        store = Store(Path(folder) / "tray.sqlite3")
        self.db = self.enterContext(closing(store.connect()))
        for uid in (1, OWNER):
            schedule.save(self.db, uid, dict(notifyMeal=True, lunch="15:15"))
        self.db.commit()
        self.scripts = []
        self.restores = []
        view = SimpleNamespace(Source=SimpleNamespace(GetLeftPart=lambda _: "local-window"),
                               CoreWebView2=SimpleNamespace(ExecuteScriptAsync=self.scripts.append))
        owner = SimpleNamespace(closed=False, host=SimpleNamespace(webview=view), url="local-window",
                                _path_part=lambda: None, _local=lambda callback: callback())
        with patch("desktop_reminders.os", environ={"BYTIME_NOTIFICATION_TEST": "isolated"}):
            self.bridge = DesktopReminders(store, owner)
        self.addCleanup(self.bridge.dispose)
        self.bridge.test_sink = True
        self.bridge.tray = SimpleNamespace(active=True, quitting=False, form=SimpleNamespace(Visible=False),
                                           restore=lambda: self.restores.append(True))
        self.bridge.reminder_profile("personal")
        self.enterContext(patch("backend.reminders.datetime", wraps=datetime)).now.return_value = NOW
        self.shown = self.enterContext(patch.object(self.bridge, "_show"))

    def test_switch_during_native_delivery_cannot_route_previous_click_to_new_profile(self):
        def switch(_tray, uid):
            if uid == OWNER:
                self.bridge.reminder_profile("demo")
        self.shown.side_effect = switch
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual(self.shown.call_count, 2)
        self.bridge.open_last()
        self.bridge.open_last()
        self.assertFalse(self.restores)
        self.assertFalse(self.scripts)

    def test_disposal_during_channel_call_does_not_recreate_a_pending_click(self):
        self.shown.side_effect = lambda *_: self.bridge.dispose()
        self.bridge.tick()
        self.shown.assert_called_once()
        self.assertIsNone(self.bridge.last_alert)
        self.assertEqual(self.bridge.pending_clicks, 0)
        self.bridge.open_last()
        self.assertFalse(self.restores)

    def test_nested_tray_tick_and_web_claim_cannot_surface_same_event_again(self):
        self.shown.side_effect = lambda *_: self.bridge.tick()
        self.bridge.tick()
        self.shown.assert_called_once()
        self.assertIsNone(reminders.claim(self.bridge.store, self.db, OWNER, NOW, "web"))
        history, = reminders.history(self.db, OWNER, NOW)
        self.assertEqual((history["status"], history["attempts"]), ("accepted", 1))
