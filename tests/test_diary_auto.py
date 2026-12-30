"""Windows auto-sync contract without sockets, browser cookies or a user database."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from backend import diary_auto as auto, diary_sync as sync
from backend.store import Store
from desktop_diary import AccountWindow, DesktopDiary, unpack_message, valid_navigation


ORIGIN = "https://sample.invalid.chatgpt.site"
SITE = dict(protocol=sync.PROTOCOL, origin=ORIGIN, autoVersion=auto.AUTO, account="1"*64)
TODAY = date.today().isoformat()
EARLIER = (date.today()-timedelta(days=2)).isoformat()
BEFORE = (date.today()-timedelta(days=3)).isoformat()


class Journal:
    """Versioned, synthetic second store. The private Site has a separate real-worker suite."""
    def __init__(self, config):
        self.policy = {**SITE, **config}
        self.features = dict(editableSyncRange=True,movementDescriptions=True,
                             reviewConfirmation=True,reviewMealRelease="per-meal-device")
        self.days = {}
        self.seen = {}
        self.calls = []

    def records(self, day=TODAY):
        return self.days.setdefault(day, {"version": 0, "records": {}})

    def change(self, kind, key, value, day=TODAY):
        self.apply(self.records(day), kind, key, value)
        self.records(day)["version"] += 1

    @staticmethod
    def apply(day, kind, key, value):
        if value is not None:
            day["records"][kind, key] = value
        else:
            day["records"].pop((kind, key), None)

    def __call__(self, q):
        self.calls.append(q)
        assert all(q[k] == self.policy[k] for k in ("device","account"))
        if q["action"] == "index":
            versions = [dict(day=d, version=r["version"]) for d,r in sorted(self.days.items())
                        if d >= self.policy["first"] and d > q.get("after","") and r["version"]]
            return {**self.policy, "features":self.features, "versions":versions[:512], "more":len(versions)>512}
        args = q["args"]
        if args.get("operation")=="policy":
            assert q["action"]=="upload" and args["confirm"] is True
            assert auto.scope_of(self.policy) in (args["previous"],auto.scope_of(args))
            self.policy.update(auto.scope_of(args))
            return {**self.policy, "operation":"policy"}
        day = args["first"]
        assert not args["analysis"] and day == args["last"] and self.policy["first"] <= day
        assert args["scopes"] == self.policy["scopes"]
        row = self.records(day)
        version = row["version"]
        if q["action"] == "download":
            values = [dict(kind=k,id=i,value=v) for (k,i),v in row["records"].items()]
            other = {"reviews":row.get("reviews", [])} if "reviews" in args["scopes"] else {}
            if "hidden" in row:
                other["hidden"]=row["hidden"]
            if "warnings" in row:
                other["warnings"]=row["warnings"]
            return {**self.policy, "result":{**args, **SITE, "days":[dict(date=day,version=version,records=values,**other)]}}
        packet, = args["days"]
        batch = args["batch"]
        if batch not in self.seen and packet["version"] == version:
            for op in packet["changes"]:
                self.apply(row, op["kind"], op["id"], op["value"])
            row["version"] += int(bool(packet["changes"]))
            self.seen[batch] = row["version"]
        status = "ok" if batch in self.seen else "stale"
        receipt = dict(date=day,status=status,version=row["version"],batch=batch)
        return {**self.policy, "result":{**SITE, "batch":batch, "receipts":[receipt]}}


class Automatic(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.folder/"test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.pc = DesktopDiary(self.store, self.folder, "http://127.0.0.1:1/")

    def bind(self, *scopes):
        self.config = auto.new_grant(ORIGIN, EARLIER, list(scopes or ["training", "recovery", "meals"]))
        self.server = Journal(self.config)
        with self.db:
            self.config = auto.bind(self.db, self.config, self.server.policy)
        self.pc.command("mode", {"mode":"personal"})

    def write(self, kind="metrics", day=TODAY, record=None, **data):
        with self.db:
            return self.store.write(self.db,2,kind,"PUT" if record else "POST",record,{"date":day,**data})["id"]

    def cycle(self, transport=None, **kwargs):
        return auto.Cycle(self.store,self.config,transport or self.server,**kwargs).run()

    def row(self):
        return self.db.execute("SELECT * FROM diary_auto").fetchone()

    def dirty(self):
        return [r[0] for r in self.db.execute("SELECT day FROM diary_dirty ORDER BY day")]

    def policy(self,first,**fields):
        return self.pc.command("policy",{**dict(first=first,scopes=self.config["scopes"],confirm=True,
            detail=True,device=self.config["device"][:8].upper(),previous=auto.scope_of(self.config)),**fields})

    def finish_policy(self,transport=None):
        auto.apply_policy(self.store,self.config,auto.pending_policy(self.db),transport or self.server)
        self.pc.reload_grant()
        self.config=self.pc.grant

    def training_slot(self):
        from backend import daily_tasks
        state=self.store.state(self.db,2,TODAY)
        agenda=daily_tasks.timeline(self.db,2,state)
        return next(t for t in agenda["items"] if t["key"]=="training")

    def test_legacy_summary_remains_unverified_on_unchanged_index_after_restart(self):
        from types import SimpleNamespace
        self.bind("meals","recovery")
        self.server.records(EARLIER).update(version=1,warnings=["legacy-meals"],
                                             hidden=[dict(kind="meal",id="old"),dict(kind="complete",id="all")])
        self.write("meals",day=EARLIER,name="午餐",items=[dict(foodId=1,grams=100)])
        self.write(day=EARLIER,weight=75)
        first=self.cycle()
        self.assertEqual(first["legacy"],[EARLIER])
        self.assertEqual(self.server.records(EARLIER)["records"],{("metric","weightKg"):75})
        self.store=Store(self.store.path)
        self.server.calls.clear()
        self.pc.report=self.cycle()
        self.pc.reload_grant()
        self.pc.link=SimpleNamespace(ready=True,close=lambda:None)
        self.pc.checked_epoch=self.pc.epoch
        self.assertEqual([q["action"] for q in self.server.calls],["index"])
        self.assertEqual(self.pc.snapshot(True)["legacy"],[EARLIER])
        self.assertEqual(self.pc.snapshot()["legacy"],1)
        self.assertFalse(self.pc.snapshot()["verified"])
        self.assertEqual(len(self.store.records(self.db,2,"meals",EARLIER,EARLIER)),1)
        # An ordinary remote edit on a different day does not lift the hold.
        self.server.change("metric","weightKg",76)
        self.assertEqual(self.cycle()["legacy"],[EARLIER])
        self.server.records(EARLIER).update(warnings=[],hidden=[])
        self.server.change("metric","weightKg",77,EARLIER)
        result=self.cycle()
        self.assertFalse(result["legacy"])
        self.assertEqual((result["incoming"],result["outgoing"]),(1,1))
        self.assertEqual(self.cycle()["outgoing"],0)

    def test_legacy_notice_obeys_new_grant_and_empty_days(self):
        self.bind("meals","recovery")
        self.server.records(EARLIER).update(version=1,warnings=["legacy-meals"])
        self.assertEqual(self.cycle()["legacy"],[EARLIER])
        self.assertEqual(self.cycle()["legacy"],[EARLIER])
        self.policy(TODAY)
        self.finish_policy()
        self.server.calls.clear()
        self.assertEqual(self.cycle()["legacy"],[])
        self.assertEqual([q["action"] for q in self.server.calls],["index"])
        self.policy(EARLIER,scopes=["recovery"])
        self.finish_policy()
        self.server.records(EARLIER).pop("warnings")
        self.assertEqual(self.cycle()["legacy"],[])
        with self.db:
            auto.disable(self.db)
        self.bind("meals")
        self.server.records(EARLIER).update(version=2)
        self.assertEqual(self.cycle()["legacy"],[])
        self.assertEqual(self.cycle()["legacy"],[])

    def test_legacy_notice_recovered_after_lost_receipt_and_no_data_today(self):
        self.bind("meals")
        self.server.records(EARLIER).update(version=1,warnings=["legacy-meals"])
        def drop_receipt(q):
            result=self.server(q)
            if q["action"]=="upload":
                self.assertFalse(q["args"]["days"][0]["changes"])
                self.assertNotIn("legacyMeals",str(q["args"]))
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.cycle(drop_receipt)
        self.assertIsNone(self.db.execute("SELECT 1 FROM diary_head").fetchone())
        self.store=Store(self.store.path)
        self.assertEqual(self.cycle()["legacy"],[EARLIER])
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(2,?)",(TODAY,))
        self.server.calls.clear()
        self.assertEqual(self.cycle()["legacy"],[EARLIER])
        self.assertEqual([q["action"] for q in self.server.calls],["index","download"])
        self.assertEqual(self.server.calls[-1]["args"]["first"],TODAY)
        self.assertIsNone(self.db.execute("SELECT 1 FROM diary_head WHERE day=?",(TODAY,)).fetchone())
        self.assertFalse(self.dirty())
        with self.db:
            sync.dispatch(self.store,self.db,2,"revoke",{"confirm":True})
        self.assertIsNone(self.db.execute("SELECT 1 FROM diary_head").fetchone())
        self.bind("meals")
        self.server.records(EARLIER).update(version=1)
        self.assertFalse(self.cycle()["legacy"])

    def test_ambiguous_clock_is_not_an_executable_schedule(self):
        from backend import reminders, schedule, local_agenda, activity_trends
        from datetime import datetime
        self.bind("schedule")
        self.write("workouts",exerciseId=1,sets=2,reps=4,weight=27,done=False)
        with self.db:
            schedule.save(self.db,2,dict(notifyTraining=True))
        self.server.change("slot","training",dict(clock="14:35",status="planned"))
        self.cycle()
        slot=self.training_slot()
        self.assertEqual(slot["time"],"14:35")
        now=datetime.fromisoformat(TODAY+"T14:20")
        # The browser relay is deliberately absent in this synthetic cycle.
        # A saved check time alone does not prove the current session is online.
        with self.db:
            self.assertIsNone(reminders.claim(self.store,self.db,2,now,"test"))
        self.store.reminder_sync_status = lambda: dict(code="on", enabled=True, verified=True,
                                                      checkedSince=now.astimezone().isoformat(),
                                                      checked=self.row()["checked"])
        with self.db:
            event=reminders.claim(self.store,self.db,2,now,"test")
            self.assertEqual(event["task"],"training")
            reminders.change(self.store,self.db,2,dict(event,action="later"),now)
        previous=self.row()["generation"]
        self.server.change("slot","training",None)
        self.server.records()["hidden"]=[dict(kind="slot",id="training")]
        self.assertFalse(self.cycle()["outgoing"])
        self.assertGreater(self.row()["generation"],previous)
        held=self.training_slot()
        self.assertTrue(held.get("timeHeld"))
        self.assertFalse(held["customTime"])
        self.assertFalse(held["manual"])
        self.assertNotEqual(held["revision"],slot["revision"])
        self.assertIsNone(activity_trends.report(self.store,self.db,2,TODAY,7)["rows"][-1]["task"]["clock"])
        self.assertFalse([e for e in reminders.events(self.store,self.db,2,now) if e["task"]=="training"])
        with self.assertRaisesRegex(ValueError,"核对"), self.db:
            local_agenda.update_task(self.db,2,TODAY,dict(task="training",revision=held["revision"],clock="14:45"))
        self.assertEqual(self.cycle()["outgoing"],0)
        self.assertEqual(self.training_slot()["revision"],held["revision"])
        del self.server.records()["hidden"]
        self.server.change("slot","training",dict(clock="14:35",status="planned"))
        self.cycle()
        restored=self.training_slot()
        self.assertFalse(restored.get("timeHeld"))
        self.assertEqual(restored["time"],"14:35")
        self.assertNotEqual(restored["revision"],slot["revision"])
        with self.db:
            with self.assertRaises(ValueError):
                reminders.change(self.store,self.db,2,dict(event,action="dismiss"),now)
            current=reminders.claim(self.store,self.db,2,now,"test")
            self.assertEqual(current["at"],TODAY+"T14:20")
            self.assertIsNone(reminders.claim(self.store,self.db,2,now,"web"))

    def test_unresolved_training_clock_pauses_both_candidates_and_releases_on_decision(self):
        from backend import daily_tasks
        self.bind("schedule")
        self.server.change("slot","training",dict(clock="13:25"))
        self.cycle()
        with self.db:
            daily_tasks.update(self.db,2,TODAY,dict(task="training",clock="14:30"))
        self.server.change("slot","training",dict(clock="15:30"))
        item,=self.cycle()["conflicts"]
        self.assertTrue(self.training_slot().get("timeHeld"))
        self.assertEqual(self.server.records()["records"]["slot","training"]["clock"],"15:30")
        self.assertFalse(self.cycle(choices={item["token"]:"cloud"})["conflicts"])
        self.assertFalse(self.training_slot().get("timeHeld"))
        self.assertEqual(self.training_slot()["time"],"15:30")

    def test_capability_upgrade_rereads_scheduled_day_even_without_a_version_change(self):
        self.bind("schedule")
        self.server.change("slot","breakfast",dict(clock="08:45"))
        self.cycle()
        self.server.apply(self.server.records(),"slot","training",dict(clock="17:07"))
        self.server.features.update(trainingClock=True)
        self.assertEqual(self.cycle()["incoming"],1)
        self.assertEqual(self.training_slot()["time"],"17:07")
        self.server.calls.clear()
        self.cycle()
        self.assertEqual([q["action"] for q in self.server.calls],["index"])

    def test_overlap_does_not_clear_completed_before_resolution(self):
        self.bind("meals")
        self.write("meals",name="午餐",items=[dict(foodId=1,grams=115)])
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO meal_days(user_id,date) VALUES(2,?)",(TODAY,))
        self.server.change("meal","other",dict(slot="午餐",
            dishes=[dict(name="米饭",items=[dict(foodId=1,grams=104)])]))
        self.server.change("complete","all",True)
        result=self.cycle()
        self.assertEqual(len(result["conflicts"]),1)
        self.assertTrue(self.db.execute("SELECT 1 FROM meal_days WHERE user_id=2 AND date=?",(TODAY,)).fetchone())
        self.assertIn(("complete","all"),self.server.records()["records"])
        self.assertEqual(result["outgoing"],0)
        self.assertEqual(result["incoming"],0)

    def test_photo_meal_aliases_never_allow_unverified_duplicate(self):
        self.bind("meals")
        self.write("meals",name="午饭",dishes=[dict(name="米饭",items=[dict(foodId=1,grams=115)],amountSource="photo")])
        self.server.change("meal","other",dict(slot="午餐",
            dishes=[dict(name="米饭",items=[dict(foodId=1,grams=104)])]))
        first=self.cycle()
        self.assertEqual(first["checkMeals"],[TODAY])
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)
        self.assertFalse(first["incoming"] or first["outgoing"])

    def test_policy_widen_narrow_reopen_rechecks_hidden_changes(self):
        self.bind("recovery")
        old=self.config.copy()
        self.write(day=BEFORE,weight=80)
        self.cycle()
        self.assertNotIn(BEFORE,self.server.days)
        state=self.policy(BEFORE,scopes=["reviews","recovery"])
        self.assertEqual(state["policy"]["first"],BEFORE)
        self.assertEqual(state["first"],EARLIER)
        with self.assertRaisesRegex(auto.LinkError,"editing"):
            self.cycle()
        self.finish_policy()
        self.assertEqual(self.config["device"],old["device"])
        self.assertEqual(self.config["scopes"],["recovery","reviews"])
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertEqual(self.server.records(BEFORE)["records"]["metric","weightKg"],80)
        self.policy(TODAY)
        self.finish_policy()
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_base WHERE day=?",(BEFORE,)).fetchone())
        self.write(day=BEFORE,weight=84)
        self.assertNotIn(BEFORE,self.dirty())
        self.assertEqual(self.cycle()["outgoing"],0)
        self.policy(BEFORE)
        self.finish_policy()
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertEqual(self.server.records(BEFORE)["records"]["metric","weightKg"],84)
        self.assertEqual(self.cycle()["outgoing"],0)

    def test_policy_durable_exact_receipt_and_keeps_browser(self):
        self.bind("training")
        self.cycle()
        with self.db:
            auto.bind_browser(self.db,self.config,("a"*64,"b"*64))
        for fields in [dict(confirm=False),dict(device="invalid"),dict(previous={}),dict(scopes=[]),
                       dict(scopes=["personal"]),dict(scopes=["meals"]*2)]:
            with self.assertRaises(ValueError):
                self.policy(BEFORE,**fields)
        for bad in ["2026-02-30","1899-01-01","2999-12-01",None]:
            with self.assertRaises(ValueError):
                self.policy(bad)
        self.policy(BEFORE)
        def lost(q):
            result=self.server(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaisesRegex(auto.LinkError,"offline"):
            self.finish_policy(lost)
        self.assertEqual(auto.grant(self.db),self.config)
        self.pc=DesktopDiary(self.store,self.folder,"http://127.0.0.1:1/")
        self.assertEqual(self.pc.policy["first"],BEFORE)
        with self.assertRaisesRegex(auto.LinkError,"account"):
            self.finish_policy(lambda q:dict(self.server(q),account="a"*64))
        self.finish_policy()
        self.assertIsNone(self.pc.policy)
        self.assertEqual(self.pc.browser_binding,("a"*64,"b"*64))
        self.assertEqual(self.config["first"],BEFORE)
        with self.db:
            auto.disable(self.db)
        self.assertIsNone(auto.pending_policy(self.db))

    def test_read_only_reviews_refresh_without_creating_ledger_rows(self):
        self.bind("reviews", "training")
        cloud = self.server.records()
        review = dict(id="check", kind="训练内容", state="待确认", recordIds=[], summary="测试卧推", limits="未核实",
                      status="已训练", moves=[dict(name="卧推", sets=2, reps=3, kg=85, rpe=8)])
        cloud.update(version=1, reviews=[review])
        self.cycle()
        def view():
            return [json.loads(r[0]) for r in self.db.execute("SELECT data FROM diary_reviews")]
        self.assertEqual(view(), [review])
        self.assertEqual(self.row()["generation"], 1)
        self.assertFalse(self.store.records(self.db, 2, "workouts"))
        self.cycle()
        self.assertEqual(self.row()["generation"], 1)
        cloud.update(version=2, reviews=[])
        self.cycle()
        self.assertFalse(view())
        self.assertEqual(self.row()["generation"], 2)
        self.assertNotIn("测试卧推", json.dumps(self.server.calls, ensure_ascii=False))

    def test_old_snapshot_gets_descriptions_once_without_mutating_ledger(self):
        self.bind("reviews", "training")
        record = dict(id="old", kind="训练内容", state="待确认", recordIds=[], summary="卧推", limits="训练记录",
                      status="已训练", moves=[dict(name="卧推", sets=2, reps=3)])
        cloud = self.server.records()
        cloud.update(version=7,reviews=[record])
        self.cycle()
        # Simulate the last installed version with legacy, read-only projections.
        old = sync.digest([self.config["scopes"],False])
        with self.db:
            self.db.execute("UPDATE diary_head SET scope=? WHERE user_id=2",(old,))
        record["moves"][0]["description"]="手腕保持稳定"
        self.server.calls.clear()
        self.cycle()
        self.cycle()
        calls=[r for r in self.server.calls if r["action"]=="download"]
        self.assertEqual([r["assistant"] for r in calls],[1])
        self.assertIn("手腕保持稳定",self.db.execute("SELECT data FROM diary_reviews").fetchone()[0])
        self.assertFalse(self.store.records(self.db,2,"workouts"))

    def test_original_site_accepts_only_the_original_read_only_request(self):
        self.bind("reviews","meals")
        self.server.features=None
        self.server.records().update(version=1,reviews=[])
        self.cycle()
        self.assertTrue(self.row()["checked"])
        self.assertNotIn("assistant",next(r for r in self.server.calls if r["action"]=="download"))
        self.assertFalse(self.pc.command("open",{})["editableRange"])
        with self.assertRaisesRegex(ValueError,"重新授权"):
            self.policy(BEFORE)
        self.assertIsNone(auto.pending_policy(self.db))

    def test_lost_ack_and_local_edit_never_retransmit_original_value(self):
        self.bind("training")
        rid=self.write("workouts",exerciseId=4,sets=1,reps=7,weight=67,done=True)
        def lost(q):
            r=self.server(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return r
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.write("workouts",record=rid,exerciseId=4,sets=1,reps=7,weight=69,done=True)
        self.server.calls.clear()
        self.cycle()
        self.assertEqual([w["kg"] for w in self.server.records()["records"].values()],[69])
        self.assertNotIn('"kg": 67',json.dumps(self.server.calls))
        self.assertEqual(self.server.calls[1]["action"],"download")

    def test_enroll_restricts_scope_origin_account_and_first(self):
        self.assertIsNone(self.row())
        self.assertIsNone(self.pc.command("open",{}))
        for scopes in [[], ["personal"], ["meals","meals"], ["album"], [True]]:
            with self.assertRaises(ValueError):
                auto.new_grant(ORIGIN, TODAY, scopes)
        for url in ["http://sample.chatgpt.site", ORIGIN+"/file", ORIGIN+"@x", "https://chatgpt.site.invalid"]:
            with self.assertRaises(ValueError):
                auto.new_grant(url, TODAY, ["training"])
        with self.assertRaises(ValueError):
            auto.new_grant(ORIGIN, (date.today()+timedelta(days=1)).isoformat(), ["meals"])
        proposal = dict(auto.new_grant(ORIGIN,TODAY,["training"]), account=SITE["account"])
        for patch_,code in [({"device":"2"*32},"scope"),({"account":"3"*64},"account"),
                            ({"scopes":["meals"]},"scope"),({"first":EARLIER},"scope")]:
            with self.assertRaisesRegex(auto.LinkError,code), self.db:
                auto.bind(self.db,proposal,{**SITE,**proposal,**patch_})
        self.assertIsNone(self.row())
        self.assertFalse(sync.status(self.db,2)["connection"])

    def test_no_bridge_for_wrong_origin_path_or_navigation(self):
        url = ORIGIN + "/sync/desktop"
        raw = json.dumps({"version":auto.AUTO,"kind":"ready"})
        self.assertEqual(unpack_message(url,url,url,raw)["kind"],"ready")
        for other in [url+"/",url+"#fake",url+"?q=1",ORIGIN,"https://chatgpt.com/","about:blank"]:
            self.assertIsNone(unpack_message(url,other,url,raw))
            self.assertIsNone(unpack_message(url,url,other,raw))
        self.assertTrue(valid_navigation("https://auth.openai.com/signin",ORIGIN))
        self.assertTrue(valid_navigation(ORIGIN+"/signin-with-chatgpt",ORIGIN))
        for other in ["file:///C:/","javascript:alert(1)","http://chatgpt.com","https://x.chatgpt.site/",
                      "https://auth.openai.com.invalid","https://"+"user"+":"+"pass"+"@chatgpt.com"]:
            self.assertFalse(valid_navigation(other,ORIGIN))
        self.assertIsNone(unpack_message(url,url,url,'[]'))
        self.assertIsNone(unpack_message(url,url,url,'{"version":"wrong"}'))

    def test_trigger_ignores_demo_unselected_rollback_and_noncommitted(self):
        self.write(weight=69)
        self.bind("training")
        self.write(weight=70)
        item=dict(exerciseId=4,sets=1,reps=5,weight=40,done=True)
        self.write("workouts",day=BEFORE,**item)
        with self.db:
            self.store.write(self.db,1,"workouts","POST",None,dict(item,date=TODAY))
        self.db.execute("BEGIN IMMEDIATE")
        self.store.write(self.db,2,"workouts","POST",None,dict(item,date=TODAY))
        self.db.rollback()
        self.assertEqual(self.row()["revision"],0)
        self.assertFalse(self.dirty())
        rid=self.write("workouts",**item)
        self.assertEqual(self.dirty(),[TODAY])
        self.write("workouts",record=rid,day=EARLIER,**item)
        self.assertEqual(self.dirty(),[EARLIER,TODAY])
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertFalse(self.dirty())
        self.server.calls.clear()
        self.cycle()
        self.assertEqual([q["action"] for q in self.server.calls],["index"])

    def test_independent_fields_sync_during_conflict_and_stale_choice_rejected(self):
        self.bind()
        self.write(sleep=7,weight=72)
        self.cycle()
        self.server.change("metric","weightKg",73)
        self.server.change("metric","pulse",64)
        self.write(sleep=8,weight=71)
        report=self.cycle()
        self.assertEqual((report["incoming"],report["outgoing"]),(1,1))
        conflict,=report["conflicts"]
        self.assertEqual((conflict["local"],conflict["cloud"]),(71,73))
        self.assertEqual(self.server.records()["records"]["metric","sleepHours"],8)
        self.server.change("metric","weightKg",74)
        new,=self.cycle(choices={conflict["token"]:"local"})["conflicts"]
        self.assertNotEqual(conflict["token"],new["token"])
        self.assertEqual(self.cycle(choices={new["token"]:"cloud"})["incoming"],1)
        self.assertEqual(self.store.records(self.db,2,"metrics")[0]["weight"],74)
        self.assertFalse(self.cycle()["conflicts"])

    def test_same_row_deleted_on_one_side_delete_against_edit(self):
        self.bind()
        self.write(sleep=7,weight=70)
        self.cycle()
        self.server.change("metric","weightKg",None)
        self.server.change("metric","sleepHours",None)
        self.write(sleep=8,weight=70)
        report=self.cycle()
        self.assertEqual(report["incoming"],1)
        conflict,=report["conflicts"]
        self.assertEqual(conflict["local"],8)
        self.assertIsNone(conflict["cloud"])
        self.assertEqual(self.cycle(choices={conflict["token"]:"local"})["outgoing"],1)
        self.assertEqual(self.server.records()["records"],{("metric","sleepHours"):8})

    def test_recognition_requires_manual_transfer_and_private_fields_are_absent(self):
        self.bind()
        self.write("workouts",exerciseId=1,sets=1,reps=1,completedSets=1,weight=40,notes="私密文字",
                   videoTiming={"source":"video","segments":[{"descent":1.3,"hold":0.2,"ascent":0.9}]})
        self.write("meals",name="早餐",dishes=[dict(name="照片",items=[dict(foodId=1,grams=120)],amountSource="photo")])
        self.write("workouts",exerciseId=4,sets=4,reps=6,completedSets=3,weight=45,notes="私密文字")
        self.assertEqual(self.cycle()["outgoing"],1)
        for marker in ["私密文字","timing","照片","apiKey","base64","filePath","sqlite3"]:
            self.assertNotIn(marker,json.dumps(self.server.calls,ensure_ascii=False))

    def test_review_workout_overlap_waits_without_blocking_notes_or_other_records(self):
        self.bind("reviews","training","recovery")
        self.write("workouts",exerciseId=4,sets=3,reps=5,weight=80,done=True)
        self.write(sleep=7)
        self.server.change("work","bench",dict(name="卧推",kg=85,sets=3,completedSets=3,reps=5,
                                              rpe=8,phase="正式",measure="reps"))
        self.server.records()["reviews"] = [dict(id="alpha",kind="训练内容",status="已训练",state="已记入",
            recordIds=["bench"],summary="卧推",limits="估计",moves=[dict(name="卧推",sets=3,reps=5,kg=85)])]
        report=self.cycle()
        [issue]=report["conflicts"]
        self.assertEqual((issue["action"],issue["kind"]),("overlap","work"))
        self.assertEqual(report["outgoing"],1)
        self.assertEqual(self.server.records()["records"]["metric","sleepHours"],7)
        self.assertEqual(self.db.execute("SELECT count(*) FROM diary_reviews").fetchone()[0],1)
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),1)
        self.cycle(choices={issue["token"]:"local"})
        self.assertFalse(self.cycle()["conflicts"])
        self.assertEqual(self.server.records()["records"]["work","bench"]["kg"],80)
        self.assertEqual(len(self.server.records()["records"]),2)

    def test_hidden_photo_does_not_duplicate_a_handwritten_meal(self):
        self.bind("reviews","meals")
        self.write("meals",name="午餐",items=[dict(foodId=1,grams=170)])
        self.server.records().update(version=1,hidden=[dict(kind="meal",id="photo")],
            reviews=[dict(id="p",state="已记入",recordIds=["photo"],kind="餐食照片",basis=["饭碗"],
                          summary="米饭",limits="估计",slot="午餐",items=[dict(foodId=1,name="米饭",grams=160)])])
        for _ in range(2):
            self.assertEqual(self.cycle()["checkMeals"],[TODAY])
            self.assertFalse(self.server.records()["records"])
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM diary_reviews").fetchone()[0],1)

    def test_repeated_training_groups_wait_and_can_be_resolved(self):
        self.bind()
        for _ in range(3):
            self.write("workouts",exerciseId=4,sets=1,reps=5,weight=50,done=True)
        grouped=dict(name="平板卧推",sets=3,completedSets=3,reps=5,kg=50,phase="正式",measure="reps")
        self.server.change("work","aggregate",grouped)
        conflict,=self.cycle()["conflicts"]
        self.assertEqual(conflict["action"],"overlap")
        self.assertEqual(len(self.server.records()["records"]),1)
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),3)
        self.cycle(choices={conflict["token"]:"cloud"})
        self.assertFalse(self.cycle()["conflicts"])
        self.assertEqual([r["completedSets"] for r in self.store.records(self.db,2,"workouts")],[3])

    def test_defer_only_unsupported_work_and_keep_meal_ack_independent(self):
        self.bind()
        self.write("workouts",exerciseId=4,sets=1,reps=4,failedReps=1,weight=60,done=True)
        self.write("meals",name="午餐",items=[dict(foodId=1,grams=150)])
        result=self.cycle()
        self.assertEqual((result["outgoing"],result["waitAttempts"]),(1,[TODAY]))
        self.assertEqual([k for k,_ in self.server.records()["records"]],["meal"])
        self.assertEqual(self.cycle()["waitAttempts"],[TODAY])
        self.server.features["attemptDetails"]="explicit/1"
        self.assertEqual(self.cycle()["outgoing"],1)
        self.assertEqual(self.cycle()["outgoing"],0)
        self.assertCountEqual([k for k,_ in self.server.records()["records"]],["meal","work"])

    def test_outbox_holds_old_service_after_capability_loss_even_for_erase(self):
        self.bind()
        self.server.features["attemptDetails"]="explicit/1"
        ident=self.write("workouts",exerciseId=4,sets=1,reps=4,failedReps=1,weight=60,done=True)
        self.cycle()
        self.write("workouts",record=ident,failedReps=None)
        def offline(q):
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return self.server(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        self.server.features.pop("attemptDetails")
        self.server.calls.clear()
        result=self.cycle()
        self.assertEqual(result["holds"],[TODAY])
        self.assertEqual(result["waitAttempts"],[TODAY])
        self.assertFalse(any(c["action"]=="upload" for c in self.server.calls))
        self.assertEqual(next(iter(self.server.records()["records"].values()))["failedReps"],1)
        self.server.features["attemptDetails"]="explicit/1"
        self.cycle()
        self.assertNotIn("failedReps",next(iter(self.server.records()["records"].values())))

    def test_ack_lost_and_restarted_replay_without_duplication(self):
        self.bind()
        rid=self.write("workouts",exerciseId=4,sets=1,reps=6,weight=50,done=True)

        def lost(q):
            r=self.server(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return r

        with self.assertRaisesRegex(auto.LinkError,"offline"):
            self.cycle(lost)
        self.assertFalse(sync.status(self.db,2)["pending"])
        batch=self.db.execute("SELECT batch FROM diary_outbox").fetchone()[0]
        for action in ("retry","discard"):
            with self.assertRaises(ValueError), self.db:
                sync.dispatch(self.store,self.db,2,action,dict(batch=batch,confirm=True))
        self.store=Store(self.store.path)
        self.assertEqual(auto.grant(self.db),self.config)
        self.write("workouts",record=rid,exerciseId=4,sets=1,reps=6,weight=60,done=True)
        self.cycle()
        self.cycle()
        row,=self.server.records()["records"].values()
        self.assertEqual(row["kg"],60)
        self.assertIsNone(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())

    def test_disable_during_download_prevents_stale_completion(self):
        self.bind()
        self.server.change("metric","weightKg",66)
        def stop(q):
            r=self.server(q)
            if q["action"]=="download":
                self.pc.command("disable",{"confirm":True})
            return r
        with self.assertRaisesRegex(auto.LinkError,"revoked"):
            self.cycle(stop)
        self.assertEqual([q["action"] for q in self.server.calls],["index","download"])
        self.assertFalse(self.store.records(self.db,2,"metrics"))
        self.assertFalse(self.row())
        self.assertIsNotNone(sync.status(self.db,2)["connection"])
        self.assertFalse(self.dirty())

    def test_invalid_day_is_separate_and_account_change_is_a_hard_stop(self):
        self.bind()
        self.server.change("metric","weightKg",42,EARLIER)
        self.server.change("metric","weightKg",-1)
        report=self.cycle()
        self.assertEqual(report["invalid"],[TODAY])
        self.assertEqual(report["incoming"],1)
        self.assertEqual(self.store.records(self.db,2,"metrics")[0]["date"],EARLIER)
        with self.assertRaisesRegex(auto.LinkError,"account"):
            self.cycle(lambda q:{**self.server(q),"account":"5"*64})
        self.assertEqual(self.server.calls[-1]["action"],"index")

    def test_last_checked_alone_never_proves_a_live_clean_sync(self):
        from types import SimpleNamespace
        self.bind("schedule","training")
        self.server.features.update(trainingClock=True,trainingSteps=True)
        self.pc.report=self.cycle()
        self.pc.reload_grant()
        self.assertFalse(self.pc.snapshot()["verified"])
        self.pc.link=SimpleNamespace(ready=True,close=lambda:None)
        self.assertFalse(self.pc.snapshot()["verified"])
        self.pc.checked_epoch=self.pc.epoch
        info=self.pc.snapshot(True)
        self.assertEqual(info["connectionCheck"],dict(verified=True,connected=True,steps=True,clock=True))
        self.assertNotIn("connectionCheck",self.pc.snapshot())
        self.assertTrue(self.pc.snapshot()["verified"])
        self.assertNotIn("dot",str(info).lower())
        for flag in ("busy","pending_changes","policy","choices"):
            with self.subTest(flag=flag),patch.object(self.pc,flag,True):
                self.assertFalse(self.pc.snapshot()["verified"])
        for key in ("invalid","conflicts","holds","legacy","checkMeals","again"):
            with self.subTest(key=key),patch.dict(self.pc.report,{key:True if key=="again" else [TODAY]}):
                self.assertFalse(self.pc.snapshot(True)["verified"])
        for invalid in ("2001-02-03T00:00:00+00:00","2200-02-03T00:00:00+00:00","",None):
            with patch.object(self.pc,"checked",invalid),patch.dict(self.pc.report,checked=invalid):
                self.assertFalse(self.pc.snapshot(True)["verified"])
        self.pc.terminate()
        self.pc.link=SimpleNamespace(ready=True,close=lambda:None)
        self.assertTrue(self.pc.snapshot(True)["connectionCheck"]["connected"])
        self.assertFalse(self.pc.snapshot()["verified"])
        self.pc.command("mode",{"mode":"demo"})
        self.assertEqual(self.pc.snapshot(True),{"enabled":False,"code":"paused"})
        self.assertEqual(self.pc.snapshot(),self.pc.snapshot(True))

    def test_no_auth_popup_after_login_expiry_and_local_pause(self):
        self.bind()
        self.pc.local=lambda: True
        # The private sign-in gateway serves HTML with a non-success HTTP status.
        # A visible interactive page must remain usable, a hidden one must stop.
        visible=AccountWindow(self.pc,ORIGIN,True)
        with patch.object(self.pc,"fail") as fail:
            for status in (401,403):
                visible.complete(None,type("Status",(),{"HttpStatusCode":status,"IsSuccess":False})())
            fail.assert_not_called()
        link=AccountWindow(self.pc,ORIGIN,False)
        self.pc.link=link
        link.complete(None,type("Status",(),{"HttpStatusCode":401,"IsSuccess":False})())
        self.assertEqual(self.pc.snapshot()["code"],"login")
        self.pc.next=0
        with patch.object(self.pc,"open_window") as open_window:
            self.pc.tick()
            open_window.assert_not_called()
            self.pc.command("login",{})
            open_window.assert_called_once_with(ORIGIN,True)
        self.pc.command("mode",{"mode":"demo"})
        self.assertIsNone(self.pc.command("open",{}))
        self.assertTrue(self.row())
        self.pc.command("mode",{"mode":"personal"})
        self.pc.fail("revoked")
        self.assertIsNone(self.row())

    def test_retries_settle_and_do_not_trigger_for_unselected_categories(self):
        self.bind("training")
        self.pc.local=lambda: True
        self.pc.next=monotonic()+60
        self.pc.tick()
        self.write(weight=73)
        self.pc.last_check=0
        self.pc.tick()
        self.assertGreater(self.pc.next,monotonic()+30)
        self.pc.report={"conflicts":[{"token":"a"}]}
        self.write("workouts",exerciseId=4,sets=1,reps=8,weight=40,done=True)
        self.pc.last_check=0
        self.pc.tick()
        self.assertLessEqual(self.pc.next,monotonic()+2)
        self.assertEqual(self.pc.snapshot()["code"],"queued")
        self.pc.command("editing",{"open":True})
        self.pc.next=0
        with patch.object(self.pc,"open_window") as open_window:
            self.pc.tick()
            open_window.assert_not_called()
            self.pc.command("editing",{"open":False})
            self.pc.tick()
            open_window.assert_called_once_with(ORIGIN,False)
        for wait in (10,20,40,80,160,320,640,900,900):
            self.pc.fail("offline")
            self.assertAlmostEqual(self.pc.next-monotonic(),wait,delta=.2)
        self.assertTrue(self.row())

    def test_wake_at_start_and_read_new_dates_with_no_desktop_records(self):
        self.bind("recovery")
        self.pc.local=lambda: True
        with patch.object(self.pc,"open_window") as opening:
            self.pc.tick()
            opening.assert_called_once_with(ORIGIN,False)
        self.server.change("metric","weightKg",61,EARLIER)
        self.assertEqual(self.cycle()["incoming"],1)
        self.assertEqual(self.row()["generation"],1)
        self.server.calls=[]
        self.cycle()
        self.assertEqual(len(self.server.calls),1)
        self.server.change("metric","weightKg",59,EARLIER)
        self.assertEqual(self.cycle()["incoming"],1)
        self.assertEqual(self.store.records(self.db,2,"metrics")[0]["weight"],59)

    def test_changed_server_snapshot_is_read_before_ack_retry(self):
        self.bind("training")
        self.write("workouts",exerciseId=4,sets=1,reps=3,weight=62,done=True)
        def lost(q):
            result=self.server(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.server.calls.clear()
        self.cycle()
        self.assertEqual(self.server.calls[1]["action"],"download")
        self.assertFalse(any(r["args"]["days"][0]["changes"] for r in self.server.calls if r["action"]=="upload"))
        self.assertEqual(len(self.server.records()["records"]),1)

    def test_stored_outbox_must_still_match_original_scope_and_schema(self):
        self.bind("training")
        self.write("workouts",exerciseId=4,sets=1,reps=3,weight=68,done=True)
        def offline(q):
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return self.server(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        batch,raw=self.db.execute("SELECT batch,state FROM diary_outbox").fetchone()
        for override in ({"addedField":7},{"kind":"metric","value":None},{"id":"bad id","value":None}):
            state=json.loads(raw)
            state["pushes"][0].update(override)
            with self.db:
                self.db.execute("UPDATE diary_outbox SET state=?",(sync.encode(state),))
            with self.assertRaises(ValueError):
                sync.outgoing(self.store,self.db,2,batch,True)

    def linked_execution(self, retry=False):
        from backend import workout_sets
        self.bind("training")
        self.server.features.update(trainingSteps=True,checkBatch=True)
        plan=dict(name="平板卧推",sets=3,reps=8,phase="正式",measure="reps",kg=42,completedSets=0)
        self.server.change("work","first",plan)
        self.cycle()
        rows=self.store.records(self.db,2,"workouts")
        request=dict(action="complete",id=rows[0]["id"],date=TODAY,weight=47,
                     revision=workout_sets.revision(self.db,2,rows),requestId="first-change")
        with self.db:
            workout_sets.step(self.store,self.db,2,request)
            if retry:
                self.assertTrue(workout_sets.step(self.store,self.db,2,request)["alreadySaved"])
        return plan

    def test_linked_execution_does_not_send_notes_clocks_or_local_group_ids(self):
        self.linked_execution(True)
        rows=self.store.records(self.db,2,"workouts")
        self.assertEqual([(w["sets"],w["weight"],w["completedSets"]) for w in rows],[(1,47,1),(2,42,0)])
        self.write("workouts",record=rows[0]["id"],notes="仅在本机查看的训练记录")
        self.server.calls.clear()
        self.assertEqual(self.cycle()["outgoing"],2)
        packet=next(q for q in self.server.calls if q["action"]=="upload")
        link,=packet["workSplits"]
        self.assertEqual(link["actual"],"first")
        self.assertRegex(link["remainder"],"^[0-9a-f]{32}$")
        self.assertNotRegex(json.dumps(packet,ensure_ascii=False),"仅在本机|setGroup|session_id|clock")
        self.assertEqual(self.cycle()["outgoing"],0)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_work_splits").fetchall())

    def test_linked_execution_defers_both_halves_on_concurrent_plan_edit(self):
        plan=self.linked_execution()
        self.server.change("work","first",dict(plan,kg=45))
        conflict,=self.cycle()["conflicts"]
        self.assertEqual(set(self.server.records()["records"]),{("work","first")})
        self.assertEqual(conflict["kind"],"work")
        self.assertEqual(sum(w["sets"] for w in self.store.records(self.db,2,"workouts")),3)
        self.assertFalse(self.cycle(choices={conflict["token"]:"cloud"})["conflicts"])
        self.assertFalse(self.cycle()["conflicts"])
        self.assertEqual([(w["sets"],w["weight"]) for w in self.store.records(self.db,2,"workouts")],[(3,45)])

    def test_atomic_split_keeps_actuals_and_remainder_when_local_wins(self):
        plan=self.linked_execution()
        self.server.change("work","first",dict(plan,kg=50))
        conflict,=self.cycle()["conflicts"]
        self.assertEqual(len(self.server.records()["records"]),1)
        self.assertFalse(self.cycle(choices={conflict["token"]:"local"})["conflicts"])
        self.assertFalse(self.cycle()["conflicts"])
        rows=self.server.records()["records"].values()
        self.assertCountEqual([(w["sets"],w["kg"]) for w in rows],[(1,47),(2,42)])

    def test_offline_step_undo_has_no_upload_even_if_actual_changed(self):
        from backend import workout_sets
        self.linked_execution()
        rows=self.store.records(self.db,2,"workouts")
        with self.db:
            workout_sets.step(self.store,self.db,2,dict(action="undo",id=rows[0]["id"],date=TODAY,
                requestId="offline-undo",revision=workout_sets.revision(self.db,2,rows)))
        restored,=self.store.records(self.db,2,"workouts")
        self.assertEqual((restored["sets"],restored["weight"],restored["completedSets"]),(3,42,0))
        self.assertFalse(self.cycle()["outgoing"])
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))

    def test_offline_undo_does_not_delete_an_edited_remainder(self):
        from backend import workout_sets
        self.linked_execution()
        pending=self.store.records(self.db,2,"workouts")[-1]
        self.write("workouts",record=pending["id"],notes="另行编辑")
        rows=self.store.records(self.db,2,"workouts")
        with self.assertRaisesRegex(workout_sets.StaleWorkout,"余组"),self.db:
            workout_sets.step(self.store,self.db,2,dict(action="undo",id=rows[0]["id"],date=TODAY,
                requestId="offline-undo",revision=workout_sets.revision(self.db,2,rows)))
        self.assertEqual(rows,self.store.records(self.db,2,"workouts"))

    def parallel_lift(self,first):
        plan=self.linked_execution()
        self.server.change("work","first",dict(plan,sets=1,completedSets=1,kg=first))
        link=sync.digest(["remaining/1",TODAY,"first"])[:32]
        self.server.change("work",link,dict(plan,sets=2))
        return link

    def test_two_devices_enter_the_same_set(self):
        self.parallel_lift(47)
        result=self.cycle()
        self.assertFalse(result["conflicts"] or result["outgoing"])
        rows=self.store.records(self.db,2,"workouts")
        self.assertEqual(sum(w["completedSets"] for w in rows),1)
        self.assertEqual(sum(w["sets"] for w in rows),3)
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))
        self.assertFalse(self.cycle()["conflicts"])

    def test_two_devices_disagree_on_the_same_set(self):
        link=self.parallel_lift(51)
        issue,=self.cycle()["conflicts"]
        self.assertEqual([w["sets"] for w in issue["cloud"]],[1,2])
        self.assertEqual([w["sets"] for w in issue["local"]],[1,2])
        self.server.calls.clear()
        self.assertEqual(self.cycle(choices={issue["token"]:"local"})["outgoing"],1)
        self.assertNotIn("workSplits",json.dumps(self.server.calls))
        self.assertEqual(self.server.records()["records"]["work","first"]["kg"],47)
        self.assertEqual(self.server.records()["records"]["work",link]["sets"],2)
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))
        self.assertFalse(self.cycle()["conflicts"])

    def test_pending_step_links_expire_on_revocation_and_scope_restriction(self):
        self.linked_execution()
        self.assertEqual(len(list(sync.step_links(self.db,2,TODAY))),1)
        self.policy(TODAY,scopes=["recovery"])
        self.finish_policy()
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))
        self.server.calls.clear()
        self.assertFalse(self.cycle()["outgoing"])
        self.assertNotIn("workSplits",json.dumps(self.server.calls))
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),2)

    def test_pending_steps_stay_local_when_disconnected(self):
        self.linked_execution()
        with self.db:
            auto.disable(self.db)
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),2)

    def test_split_is_forgotten_on_change_of_date(self):
        self.linked_execution()
        rows=self.store.records(self.db,2,"workouts")
        from backend import workout_sets
        with self.assertRaises(workout_sets.StaleWorkout):
            self.write("workouts",record=rows[-1]["id"],day=BEFORE)
        self.assertEqual(len(list(sync.step_links(self.db,2,TODAY))),1)
        # Legacy recovery/import may update a date outside the regular editor.
        with self.db:
            self.db.execute("UPDATE workouts SET date=? WHERE id=? AND user_id=2",(BEFORE,rows[-1]["id"]))
        self.assertFalse(list(sync.step_links(self.db,2,TODAY)))
        self.server.calls.clear()
        self.cycle()
        self.assertNotIn("workSplits",json.dumps(self.server.calls))
        self.assertNotIn(BEFORE,json.dumps(self.server.calls))

    def test_omitted_load_stays_unknown_until_entered(self):
        self.bind("training")
        w=dict(name="平板卧推",sets=2,reps=11,phase="正式",measure="reps",completedSets=2)
        self.server.change("work","empty-load",w)
        self.cycle()
        first,=self.store.records(self.db,2,"workouts")
        self.assertTrue(first["weightUnknown"])
        self.assertIsNone(first["e1rm"])
        self.assertEqual(first["volume"],0)
        self.write("workouts",record=first["id"],effort=7)
        self.cycle()
        self.assertNotIn("kg",self.server.records()["records"]["work","empty-load"])
        self.write("workouts",record=first["id"],weight=0)
        self.cycle()
        self.assertEqual(self.server.records()["records"]["work","empty-load"]["kg"],0)
        with self.assertRaises(ValueError):
            self.write("workouts",record=first["id"],weight=16,weightUnknown=True)
