"""Per-day training time is schedule data. All profiles and transport here are synthetic."""
from datetime import datetime
from unittest import TestCase

import test_day_agent as planner
import test_diary_auto as fixture
from backend import daily_tasks, diary_auto as auto, diary_records, diary_sync, reminders, week_agent


class Journal(fixture.Journal):
    def __call__(self, q):
        response=super().__call__(q)
        if q.get("trainingMinutes")==1:
            assert self.features.get("trainingMinutes")=="explicit/1" and "schedule" in self.policy["scopes"]
            response["trainingMinutes"]="explicit/1"
        return response


class TrainingMinutes(TestCase):
    def setUp(self):
        self.plan = planner.DayAgent()
        self.addCleanup(self.plan.doCleanups)
        self.plan.setUp()
        self.store, self.db, self.day = self.plan.store, self.plan.db, self.plan.d

    def bind(self, *scopes, supported=True):
        grant = auto.new_grant(fixture.ORIGIN, self.day, list(scopes or ("schedule",)))
        self.server = Journal(grant)
        self.server.features["trainingClock"] = True
        if supported:
            self.server.features["trainingMinutes"] = "explicit/1"
        with self.db:
            self.config = auto.bind(self.db, grant, self.server.policy)

    def cycle(self, transport=None, **kwargs):
        return auto.Cycle(self.store, self.config, transport or self.server, **kwargs).run()

    def shorten(self):
        with self.db:
            self.plan.call("apply", **self.plan.choose(self.plan.preview()))
        t = self.plan.flash()["training"]
        self.assertEqual(("19:30", 35), (t["clock"], t["minutes"]))

    def remote(self):
        return self.server.records()["records"].get(("slot", "training"))

    def window(self):
        row=self.db.execute("SELECT minutes FROM training_windows WHERE user_id=2 AND date=?",(self.day,)).fetchone()
        return row[0] if row else None

    def edit(self, minutes, clock="19:30"):
        with self.db:
            daily_tasks.update(self.db,2,self.day,dict(task="training",clock=clock))
            week_agent._window(self.db,2,self.day,minutes)

    def test_90_to_35_minutes_after_same_day_reschedule(self):
        self.assertEqual(90, self.plan.flash()["training"]["minutes"])
        self.bind()
        self.shorten()
        self.cycle()
        self.assertEqual("19:30", self.remote()["clock"])
        self.assertEqual(35, self.remote().get("minutes"))
        self.assertTrue(all(q.get("trainingMinutes")==1 for q in self.server.calls if q["action"]!="index"))
        self.assertFalse(self.cycle()["again"])
        self.server.calls.clear()
        self.assertFalse(self.cycle()["outgoing"])
        self.assertEqual(["index"],[q["action"] for q in self.server.calls])

    def test_inbound_change_clear_and_delete_restore_only_explicit_override(self):
        self.bind()
        for duration in (37, 25, None, 24):
            value=dict(clock="18:30",status="planned")
            if duration is not None:
                value["minutes"]=duration
            self.server.change("slot","training",value)
            self.assertEqual(self.cycle()["incoming"],1)
            self.assertEqual(self.window(),duration)
            self.assertEqual(self.plan.flash()["training"]["minutes"],duration or 90)
        self.server.change("slot","training",None)
        self.assertEqual(self.cycle()["incoming"],1)
        self.assertIsNone(self.window())
        self.assertEqual(self.plan.flash()["training"]["minutes"],90)

    def test_minutes_only_is_dirty_without_clock_or_status(self):
        self.bind()
        self.cycle()
        for value in (35, 28, None, 60):
            with self.db:
                week_agent._window(self.db,2,self.day,value)
            self.assertEqual(1,self.cycle()["outgoing"])
            self.assertEqual(self.remote(),{"minutes":value,"status":"planned"} if value else None)
            self.cycle()

    def test_never_projects_a_window_when_training_alone_is_authorized(self):
        self.bind("training")
        self.shorten()
        self.cycle()
        for req in self.server.calls:
            self.assertNotIn("trainingMinutes",req)
            for day in req.get("args",{}).get("days",[]):
                self.assertTrue(all(op["kind"]=="work" for op in day["changes"]))
        self.assertIsNone(self.remote())
        self.assertEqual(35,self.window())

    def test_old_end_preserves_minutes_but_allows_an_independent_clock(self):
        self.bind(supported=False)
        self.server.change("slot","lunch",dict(clock="13:00"))
        self.edit(35)
        self.server.change("slot","training",dict(clock="20:00",status="planned"))
        result=self.cycle()
        self.assertEqual([self.day],result["waitMinutes"])
        self.assertEqual([self.day],result["holds"])
        self.assertFalse(result["conflicts"])
        self.assertFalse(result["outgoing"])
        self.assertEqual(result["incoming"],1)
        self.assertEqual(self.window(),35)
        self.assertEqual(self.remote()["clock"],"20:00")
        self.assertTrue(all("trainingMinutes" not in q for q in self.server.calls))
        self.assertTrue(daily_tasks.training_time_held(self.db,2,self.day))
        self.server.features["trainingMinutes"]="explicit/1"
        item,=self.cycle()["conflicts"]
        self.assertEqual(35,item["local"]["minutes"])
        self.assertEqual(self.cycle(choices={item["token"]:"local"})["outgoing"],1)
        self.assertEqual(35,self.remote()["minutes"])
        self.assertFalse(daily_tasks.training_time_held(self.db,2,self.day))

    def test_downgrade_cannot_erase_known_window_or_approve_a_clear(self):
        self.bind()
        self.edit(35)
        self.cycle()
        self.cycle()
        self.server.features["trainingMinutes"]=True
        self.server.apply(self.server.records(),"slot","training",dict(clock="19:30"))
        self.assertEqual(self.cycle()["waitMinutes"],[self.day])
        self.assertEqual(self.window(),35)
        self.edit(None)
        self.assertEqual(self.cycle()["waitMinutes"],[self.day])
        self.server.features["trainingMinutes"]="explicit/1"
        self.server.apply(self.server.records(),"slot","training",dict(clock="19:30",minutes=35,status="planned"))
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertNotIn("minutes",self.remote())

    def test_conflicting_minutes_need_an_exact_choice(self):
        self.bind()
        self.edit(35)
        self.cycle()
        self.edit(28)
        self.server.change("slot","training",dict(clock="19:30",minutes=32))
        old,=self.cycle()["conflicts"]
        self.server.change("slot","training",dict(clock="19:30",minutes=33))
        latest,=self.cycle(choices={old["token"]:"cloud"})["conflicts"]
        self.assertEqual(28,self.window())
        self.assertNotEqual(latest["token"],old["token"])
        self.assertEqual(self.cycle(choices={latest["token"]:"cloud"})["incoming"],1)
        self.assertEqual(33,self.window())

    def test_loss_of_capability_while_outbox_pending_retries_once(self):
        self.bind()
        self.edit(35)
        def lost(req):
            if req["action"]=="upload":
                raise auto.LinkError("offline")
            return self.server(req)
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.server.features.pop("trainingMinutes")
        self.assertEqual(self.cycle()["waitMinutes"],[self.day])
        self.assertIsNone(self.remote())
        self.server.features["trainingMinutes"]="explicit/1"
        self.cycle()
        self.cycle()
        self.assertEqual(1,self.server.records()["version"])
        self.assertEqual(35,self.remote()["minutes"])

    def test_incomplete_echo_is_not_a_receipt(self):
        self.bind()
        self.edit(35)
        def dropped(req):
            response=self.server(req)
            if req["action"]=="upload":
                response.pop("trainingMinutes")
            return response
        result=self.cycle(dropped)
        self.assertEqual(result["invalid"],[self.day])
        self.assertFalse(result["outgoing"])
        self.assertEqual(self.server.records()["version"],1)
        self.edit(25)
        self.cycle()
        self.cycle()
        self.assertEqual(self.server.records()["version"],2)
        self.assertEqual(25,self.remote()["minutes"])

    def test_malformed_time_does_not_mutate_local_agenda(self):
        self.bind()
        for value in (0,361,-1,False,34.5,None,"35"):
            self.server.change("slot","training",dict(clock="17:00",minutes=value))
            self.assertEqual([self.day],self.cycle()["invalid"])
        self.server.change("slot","training",dict(clock="23:25",minutes=35))
        self.assertEqual([self.day],self.cycle()["invalid"])
        self.assertIsNone(self.window())
        with self.assertRaises(ValueError):
            diary_records.check_value("slot","dinner",dict(clock="12:00",minutes=35),self.day,False)

    def test_revocation_keeps_local_window_and_discards_pending_state(self):
        self.bind()
        self.edit(35)
        self.cycle()
        self.edit(25)
        def revoke(req):
            if req["action"]=="download":
                with self.db:
                    diary_sync.dispatch(self.store,self.db,2,"revoke",{"confirm":True})
            return self.server(req)
        with self.assertRaises(auto.LinkError):
            self.cycle(revoke)
        self.assertEqual(self.window(),25)
        self.assertEqual(35,self.remote()["minutes"])
        for table in ("diary_window_baseline","diary_base","diary_outbox","diary_consent"):
            self.assertEqual(0,self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])

    def test_schedule_consent_narrowed_after_a_held_window(self):
        self.bind("schedule","training",supported=False)
        self.edit(35)
        self.assertEqual(self.cycle()["waitMinutes"],[self.day])
        self.assertTrue(daily_tasks.training_time_held(self.db,2,self.day))
        with self.db:
            auto.queue_policy(self.db,self.config,dict(first=self.day,scopes=["training"],confirm=True,
                previous=auto.scope_of(self.config),device=self.config["device"][:8].upper()))
        auto.apply_policy(self.store,self.config,auto.pending_policy(self.db),self.server)
        self.config=auto.grant(self.db)
        self.assertFalse(daily_tasks.training_time_held(self.db,2,self.day))
        self.assertEqual(self.window(),35)
        self.server.calls.clear()
        self.cycle()
        self.assertIsNone(self.remote())
        self.assertFalse(any("trainingMinutes" in req for req in self.server.calls))

    def test_disabled_legacy_sync_releases_only_its_own_wait_not_an_ambiguous_slot(self):
        self.bind(supported=False)
        self.edit(35)
        self.cycle()
        self.cycle()
        with self.db:
            auto.disable(self.db)
        self.assertFalse(daily_tasks.training_time_held(self.db,2,self.day))
        self.assertEqual(35,self.window())
        now=datetime.fromisoformat(self.day+"T19:15")
        with self.db:
            event=reminders.claim(self.store,self.db,2,now,"test")
            self.assertEqual(self.day+"T19:30",event["startAt"])
            self.assertIsNone(reminders.claim(self.store,self.db,2,now,"web"))

    def test_disabled_legacy_sync_cannot_release_a_hidden_slot(self):
        self.bind(supported=False)
        self.edit(35)
        self.cycle()
        self.server.records().update(hidden=[dict(kind="slot",id="training")],version=1)
        self.cycle()
        with self.db:
            auto.disable(self.db)
        self.assertTrue(daily_tasks.training_time_held(self.db,2,self.day))
        self.assertEqual(35,self.window())

    def test_manual_hold_predating_unsupported_automatic_sync_survives_disconnect(self):
        self.bind(supported=False)
        with self.db:
            diary_sync.hold_training(self.db,2,self.day,True)
        self.edit(35)
        self.cycle()
        with self.db:
            auto.disable(self.db)
        self.assertTrue(daily_tasks.training_time_held(self.db,2,self.day))
