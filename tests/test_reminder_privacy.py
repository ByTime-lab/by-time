"""In-memory agenda checks. All notification surfaces are inert test doubles."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from backend import daily_tasks, device_data, diary_records, local_agenda, meal_plans, reminders, schedule
from backend.store import Store
from desktop_reminders import DesktopReminders


DAY = "2023-05-08"
NEXT = "2023-05-09"
NOW = datetime.fromisoformat(DAY + "T15:15")
UID = 2


class ReminderPrivacy(TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = Store(Path(root) / "synthetic.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.seed.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.save(training="15:30", notifyTraining=True)
        self.rid = self.training()

    def training(self, selected=DAY):
        return self.store.write(self.db, UID, "workouts", "POST", None, dict(
            date=selected, exerciseId=2, sets=2, reps=3, weight=38, completedSets=0))["id"]

    def save(self, **args):
        schedule.save(self.db, UID, args)

    def update(self, **args):
        daily_tasks.update(self.db, UID, DAY, dict(task="training", **args))

    def sync(self, value):
        diary_records.apply_day(self.store, self.db, UID, DAY,
                                [dict(kind="slot", id="training", value=value)], False)

    def event(self, task="training"):
        return next(r for r in reminders.events(self.store, self.db, UID, NOW)
                    if r["date"] == DAY and r["task"] == task)

    def claim(self):
        return reminders.claim(self.store, self.db, UID, NOW)

    def assert_old_inert(self, old):
        for operation, params in [(reminders.validate, {}), (reminders.change, {"action":"skip"}),
                                  (reminders.receipt, {"outcome":"accepted"})]:
            with self.assertRaises(ValueError):
                operation(self.store, self.db, UID, {**old, **params}, NOW)
        if "claimId" in old:
            fresh = self.event(old["task"])
            mixed = dict(fresh, claimId=old["claimId"])
            with self.assertRaises(ValueError):
                reminders.validate(self.store, self.db, UID, mixed, NOW)
            with self.assertRaises(ValueError):
                reminders.receipt(self.store, self.db, UID, dict(mixed, outcome="accepted"), NOW)

    def test_recycled_workout_id_does_not_inherit_claim_or_snooze(self):
        old = self.claim()
        self.store.write(self.db, UID, "workouts", "DELETE", self.rid, {})
        self.assertEqual(self.training(), self.rid)
        self.assert_old_inert(old)
        new = self.claim()
        self.assertNotEqual(new["claimId"], old["claimId"])
        self.assert_old_inert(old)
        reminders.change(self.store, self.db, UID, dict(new, action="later"), NOW)
        self.store.write(self.db, UID, "workouts", "DELETE", self.rid, {})
        self.training()
        self.assertEqual(self.claim()["at"], DAY + "T15:15")
        self.assertIsNone(reminders.claim(self.store, self.db, UID, NOW + timedelta(minutes=10)))

    def test_moving_away_and_back_rejects_old_click_and_preserves_manual_cancellation(self):
        old = self.claim()
        reminders.change(self.store, self.db, UID, dict(old, action="cancel"), NOW)
        cancel = self.event()
        for day in (NEXT, DAY):
            self.store.write(self.db, UID, "workouts", "PUT", self.rid, {"date": day})
        with self.assertRaises(ValueError):
            reminders.change(self.store, self.db, UID, dict(cancel, action="restore"), NOW)
        self.assertEqual(self.event()["status"], "cancel")
        self.assertIsNone(self.claim())

    def test_same_slot_replay_preserves_claim_and_resolved_alert(self):
        self.sync({"clock":"15:30"})
        old = self.claim()
        self.sync({"clock":"15:30"})
        self.save(training="15:30", notifyMeal=True)
        self.save(training="16:00")
        self.store.write(self.db, UID, "workouts", "PUT", self.rid, {"weight":38})
        reminders.validate(self.store, self.db, UID, old, NOW)
        reminders.receipt(self.store, self.db, UID, dict(old, outcome="accepted"), NOW)
        self.sync({"clock":"15:30"})
        self.assertIsNone(self.claim())
        self.assertEqual(self.event()["status"], "accepted")

    def test_same_clock_and_status_after_sync_do_not_revive_old_command(self):
        self.sync({"clock":"15:30"})
        old = self.claim()
        self.sync({"clock":"15:30", "status":"skipped"})
        self.sync({"clock":"15:30"})
        self.assert_old_inert(old)
        with self.assertRaises(ValueError):
            self.update(revision=old["taskRevision"], status="done")
        self.assertIsNone(self.claim())

    def test_default_clock_away_and_back_invalidates_even_preclaim_dialog(self):
        old = self.event()
        self.save(training="16:00")
        self.save(training="15:30")
        self.assert_old_inert(old)
        self.assertIsNotNone(self.claim())

    def test_reenable_does_not_offer_stale_claim_or_reuse_id(self):
        old = self.claim()
        self.save(notifyTraining=False)
        self.save(notifyTraining=True)
        self.assert_old_inert(old)
        self.assertIsNone(self.claim())
        saved = self.db.execute("SELECT claim_id FROM reminder_delivery WHERE user_id=?", (UID,)).fetchone()
        self.assertNotEqual(saved[0], old["claimId"])

    def test_quiet_or_mute_changes_invalidate_same_event(self):
        old = self.claim()
        self.save(quietFrom="15:14", quietTo="15:20")
        self.save(quietFrom="23:00", quietTo="06:30")
        self.assert_old_inert(old)
        pre_mute = self.event()
        for muted in (True, False):
            reminders.mute(self.db, UID, dict(date=DAY, muted=muted), NOW)
        self.assert_old_inert(pre_mute)
        self.assertIsNone(self.claim())

    def test_receipts_fail_closed_after_clock_reversal_and_expose_only_live_retry(self):
        old = reminders.claim(self.store, self.db, UID, NOW + timedelta(seconds=25))
        with self.assertRaises(ValueError):
            reminders.validate(self.store, self.db, UID, old, NOW)
        with self.assertRaises(ValueError):
            reminders.receipt(self.store, self.db, UID, dict(old, outcome="accepted"), NOW)
        later = NOW + timedelta(seconds=30)
        failed = reminders.receipt(self.store, self.db, UID, dict(old, outcome="failed"), later)
        history, = reminders.history(self.db, UID, later)
        self.assertIsNotNone(failed["retryAt"])
        self.assertEqual(history["retryAt"], failed["retryAt"])
        self.assertNotIn("claimId", history)
        self.update(clock="16:30")
        history, = reminders.history(self.db, UID, later)
        self.assertTrue(history["superseded"])
        self.assertIsNone(history["retryAt"])

    def test_device_import_and_delete_break_old_recovery_revision_only(self):
        self.save(notifyRecovery=True, recovery="15:15")
        training = self.event()
        old = self.event("recovery")
        stamp = NOW.astimezone().isoformat()
        sample = dict(source="本地样例", records=[dict(at=stamp, values=dict(sleep=[387,"min"]))])
        preview = device_data.preview(self.store, self.db, UID, sample)
        device_data.apply(self.store, self.db, UID, dict(file=sample, confirm=True, token=preview["token"]))
        self.assertFalse(any(r["task"]=="recovery" and r["date"]==DAY for r in
                             reminders.events(self.store, self.db, UID, NOW)))
        rec, = self.store.records(self.db, UID, "metrics")
        self.store.write(self.db, UID, "metrics", "DELETE", rec["id"], {})
        self.assert_old_inert(old)
        self.assertEqual(self.event(), training)

    def test_meal_revisions_do_not_affect_unrelated_slots(self):
        self.save(notifyMeal=True, lunch="15:15")
        training = self.event()
        initial = self.event("lunch")
        plan = dict(items=[dict(foodId=1,grams=68)], start="15:15", status="planned")
        meal_plans.set_plan(self.db, UID, DAY, "lunch", plan)
        with_plan = self.event("lunch")
        meal_plans.set_plan(self.db, UID, DAY, "lunch", plan)
        self.assertEqual(with_plan, self.event("lunch"))
        meal_plans.set_plan(self.db, UID, DAY, "lunch", None)
        self.assert_old_inert(initial)
        self.assertEqual(self.event(), training)

    def test_busy_remove_requires_owner_and_current_record_even_if_values_are_reused(self):
        def add():
            schedule.add_busy(self.db, UID, DAY, dict(start="10:00", end="11:00"))
            self.db.commit()
            view = local_agenda.dispatch(self.store, self.db, UID, DAY, "GET", "schedule", {})
            return next(row for row in view["busy"] + view["otherBusy"] if row["start"].startswith(DAY))
        old = add()
        self.assertTrue(local_agenda.remove(self.db, UID, old)["ok"])
        new = add()
        self.assertEqual(new["id"], old["id"])
        self.assertNotEqual(new["revision"], old["revision"])
        for owner, payload in [(UID, old), (1, new), (UID, {"id":new["id"]}), (UID, dict(new, id=True))]:
            with self.assertRaises(ValueError):
                local_agenda.remove(self.db, owner, payload)
        self.assertTrue(schedule.busy(self.db,UID,DAY))
        self.assertTrue(local_agenda.remove(self.db, UID, dict(id=new["id"], revision=new["revision"]))["ok"])

    def test_busy_edit_and_synced_deletion_do_not_unlock_stale_window(self):
        schedule.add_busy(self.db, UID, DAY, dict(start="09:00", end="10:00"))
        self.db.commit()
        view = local_agenda.overview(self.store, self.db, UID)
        old, = view["busy"] + view["otherBusy"]
        self.db.execute("UPDATE busy_spans SET start=? WHERE user_id=?", (DAY+"T08:45:00", UID))
        self.db.execute("UPDATE busy_spans SET start=? WHERE user_id=?", (old["start"], UID))
        with self.assertRaises(ValueError):
            local_agenda.remove(self.db, UID, old)
        exported, _ = diary_records.collect(self.store,self.db,UID,DAY,DAY,["schedule"],False)
        key, = exported[DAY]
        self.assertEqual(set(exported[DAY][key]), {"start", "end"})
        old = local_agenda.overview(self.store, self.db, UID)["otherBusy"][0]
        diary_records.apply_day(self.store, self.db, UID, DAY,
            [dict(kind="busy", id=key[1], value={"start":"12:35","end":"13:45"})],False)
        with self.assertRaises(ValueError):
            local_agenda.remove(self.db, UID, old)
        self.assertEqual(schedule.busy(self.db,UID,DAY)[0]["start"], DAY+"T12:35:00")


class TrayPrivacy(TestCase):
    def setUp(self):
        self.scripts = []
        self.restores = []
        self.owner = "local-window"
        self.source = self.owner
        view = SimpleNamespace(Source=SimpleNamespace(GetLeftPart=lambda _:self.source),
                               CoreWebView2=SimpleNamespace(ExecuteScriptAsync=self.scripts.append))
        companion = SimpleNamespace(closed=False, host=SimpleNamespace(webview=view), url=self.owner,
                                    _path_part=lambda:None, _local=lambda callback:callback())
        self.tray = SimpleNamespace(active=True, quitting=False, form=SimpleNamespace(Visible=False),
                                    restore=lambda:self.restores.append(True))
        self.bridge = DesktopReminders(None, companion)
        self.bridge.tray = self.tray
        self.bridge.test_sink = True
        self.bridge.reminder_profile("personal")

    def pending(self, mode="personal"):
        self.bridge.pending_clicks += 1
        self.bridge.last_alert = {"mode":mode, "review":True}

    def test_reading_personal_channel_is_not_enrollment_or_delivery(self):
        inspect=lambda:self.bridge.reminder_profile("personal-status")
        self.assertEqual(inspect(),"foreground")
        self.bridge.timer=object()
        self.assertEqual(inspect(),"isolated")
        self.bridge.test_sink=False
        self.assertEqual(inspect(),"native")
        self.tray.quitting=True
        self.assertEqual(inspect(),"foreground")
        self.bridge.reminder_profile("demo")
        self.assertEqual(inspect(),"inactive")
        self.assertEqual(self.bridge.uid,1)
        self.assertFalse(self.scripts or self.restores or self.bridge.pending_clicks)

    def test_restore_only_after_owner_and_window_validation(self):
        self.pending()
        self.source = "private-sign-in"
        self.bridge.open_last()
        self.source = self.owner
        self.pending()
        self.bridge.reminder_profile("demo")
        self.bridge.open_last()
        self.assertFalse(self.restores)
        self.assertFalse(self.scripts)
        self.pending("demo")
        self.bridge.open_last()
        self.assertEqual(len(self.restores), 1)
        self.assertEqual(len(self.scripts), 1)
        self.assertNotIn("personal", self.scripts[0])

    def test_ambiguous_cross_profile_clicks_never_restore_another_account(self):
        self.pending()
        self.bridge.reminder_profile("demo")
        self.pending("demo")
        self.bridge.open_last()
        self.bridge.open_last()
        self.assertFalse(self.restores)
        self.assertFalse(self.scripts)
        self.pending("demo")
        self.bridge.open_last()
        self.assertEqual(len(self.restores), 1)
        self.assertEqual(len(self.scripts), 1)

    def test_restore_can_navigate_or_switch_profile_before_script_dispatch(self):
        for change in (lambda: setattr(self, "source", "private-sign-in"),
                       lambda: self.bridge.reminder_profile("demo")):
            self.source = self.owner
            self.pending()
            self.tray.restore = change
            self.bridge.open_last()
            self.assertFalse(self.scripts)

    def test_lock_screen_has_only_fixed_generic_text(self):
        calls = []
        self.tray.icon = SimpleNamespace(ShowBalloonTip=lambda *args:calls.append(args))
        self.tray.forms = SimpleNamespace(ToolTipIcon=SimpleNamespace(Info=1))
        self.bridge.test_sink = False
        self.bridge._show(self.tray, UID)
        self.assertEqual(calls, [(8000, "步时", "一项日程待查看，点击打开步时。", 1)])
        self.bridge.test_sink = True
        self.bridge._show(self.tray, UID)
        self.assertEqual(len(calls), 1)
