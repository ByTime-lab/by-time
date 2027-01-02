"""The agent can propose draft fields. Only confirmed, allowed fields may leave SQLite."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json

from backend import diary_auto as auto, diary_sync as sync
from backend.store import Store, FOOD_MAP
from backend.formulas import meal_totals
from test_diary_auto import EARLIER, Journal, ORIGIN, TODAY


class ReviewFlow(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(folder) / "diary.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        grant = auto.new_grant(ORIGIN, EARLIER, ["meals", "training", "reviews"])
        self.server = Journal(grant)
        with self.db:
            self.config = auto.bind(self.db, grant, self.server.policy)
        common = dict(summary="合成记录", limits="虚构样本", state="待确认", recordIds=[])
        self.meal = dict(common, id="snack", kind="餐食照片", slot="加餐", description="香蕉牛奶",
                         basis=["纸杯容量"], items=[], totals={"kcal":215, "protein":9, "fat":5})
        self.work = dict(common, id="bar", kind="训练内容",status="已训练",
                         moves=[dict(name="卧推",sets=1,reps=10,kg=20,phase="热身"),
                                dict(name="卧推",sets=3,reps=5,kg=60,description="杠铃平稳下放")])
        self.server.records().update(version=1,reviews=[self.meal,self.work])
        self.sync()
        self.edits = dict(kind="餐食照片",slot="加餐",description="香蕉牛奶",
                          nutrients={"kcal":225.5,"protein":10.5,"carbs":30})
        self.draft = dict(date=TODAY,id="snack",decision="确认记入",edits=self.edits)
        self.strength = dict(date=TODAY,id="bar",decision="确认记入",edits=dict(kind="训练内容",moves=[
            dict(name="平板卧推",sets=1,completedSets=1,kg=20,reps=10,phase="热身"),
            dict(name="平板卧推",sets=3,completedSets=2,kg=75,reps=5,phase="正式",rpe=7.5)]))

    def call(self,action,data,uid=2):
        with self.db:
            return sync.dispatch(self.store,self.db,uid,action,data)

    def sync(self, transport=None):
        return auto.Cycle(self.store,self.config,transport or self.server).run()

    def queue(self,draft):
        view=self.call("review-preview",draft)
        return self.call("review-confirm",dict(draft,confirm=True,token=view["token"]))

    def current(self):
        return self.call("reviews",dict(date=TODAY))

    def test_old_slot_alias_cannot_silently_create_a_second_meal(self):
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(date=TODAY,name="午饭",
                items=[{"foodId":1,"grams":120}]))
        with self.assertRaisesRegex(ValueError,"同一餐次"):
            self.queue(dict(self.draft,edits={**self.edits,"slot":"午餐"}))
        self.assertIsNone(self.current()["decision"])

    def test_preview_is_read_only_unknowns_not_zero(self):
        before=self.db.total_changes
        preview=self.call("review-preview",self.draft)
        self.assertEqual(preview["totals"],self.edits["nutrients"])
        self.assertEqual(self.db.total_changes,before)
        self.assertIsNone(preview["dayTotals"]["fat"])
        self.assertEqual(preview["dayTotals"]["protein"],10.5)
        self.assertEqual(self.store.state(self.db,2,TODAY)["pendingReviews"],{"meal":1,"work":1})
        self.assertIsNone(self.store.state(self.db,1,TODAY)["pendingReviews"])
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.assertFalse(self.store.records(self.db,2,"workouts"))
        self.assertIsNone(self.current()["decision"])

    def test_token_binds_edits_day_confirmation_and_version(self):
        args={**self.draft,"token":self.call("review-preview",self.draft)["token"],"confirm":True}
        for extra in [dict(confirm=1),dict(date=EARLIER),dict(token="not-a-token"),dict(edits=dict(self.edits,slot="午餐")),
                      dict(decision="仅留分析"),dict(id="bar"),dict(image="photo.jpg")]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.call("review-confirm",{**args,**extra})
        with self.assertRaises(ValueError):
            self.call("review-confirm",args,uid=1)
        self.server.records()["version"]=2
        self.sync()
        with self.assertRaises(ValueError):
            self.call("review-confirm",args)
        self.assertIsNone(self.current()["decision"])

    def test_bounded_inputs_and_no_attachment_fields(self):
        for update in [dict(grams=[120]),dict(description="https://example.invalid/file"),
                       dict(description="x"*60),dict(path="local"),dict(slot="早饭"),dict(nutrients={"fat":9}),
                       dict(nutrients={"kcal":True}),dict(nutrients={"kcal":-1}),dict(nutrients={"kcal":1.003}),
                       dict(nutrients={"kcal":80,"secret":"omit"}),dict(nutrients={"kcal":float("inf")})]:
            with self.subTest(update=update),self.assertRaises(ValueError):
                self.queue(dict(self.draft,edits={**self.edits,**update}))
        self.assertIsNone(self.current()["decision"])

    def test_reviewed_ingredients_use_local_recipe_and_exclude_second_total(self):
        self.meal.update(items=[dict(name=FOOD_MAP[1]["name"],foodId=1,grams=320)],
                         cookedGrams=300,portionGrams=150)
        self.server.records()["version"]+=1
        self.sync()
        edits=dict(kind="餐食照片",slot="午餐",grams=[240],portionGrams=100)
        change=dict(self.draft,edits=edits)
        preview=self.call("review-preview",change)
        self.assertEqual(preview["totals"],meal_totals([dict(foodId=1,grams=80)],FOOD_MAP))
        for update in [dict(nutrients={"kcal":10}),dict(grams=[200,200]),dict(portionGrams=301)]:
            with self.assertRaises(ValueError):
                self.queue(dict(change,edits={**edits,**update}))

    def test_only_working_completed_sets_count_and_no_private_note_in_queue(self):
        preview=self.call("review-preview",self.strength)
        self.assertEqual((preview["warm"],preview["completed"],preview["volume"]),(1,3,750))
        second=self.strength["edits"]["moves"][-1]
        for update in [dict(note="私有内容"),dict(pain="私有内容"),dict(description="动作讲解"),
                       dict(completedSets=4),dict(kg=True),dict(kg=-1),dict(rpe=11),
                       dict(restSeconds=1.25),dict(failed=True),dict(completedSets=0)]:
            updated=dict(kind="训练内容",moves=[self.strength["edits"]["moves"][0],dict(second,**update)])
            with self.subTest(update=update),self.assertRaises(ValueError):
                self.queue(dict(self.strength,edits=updated))
        self.assertTrue(self.queue(self.strength)["queued"])
        self.assertTrue(self.queue(self.strength)["queued"])
        self.assertFalse(self.store.records(self.db,2,"workouts"))
        rows=self.db.execute("SELECT payload FROM diary_decision").fetchall()
        self.assertEqual(len(rows),1)
        self.assertNotIn("杠铃平稳下放",rows[0][0])
        self.assertEqual(json.loads(rows[0][0])["edits"],self.strength["edits"])
        with self.assertRaises(ValueError):
            self.queue(self.draft)

    def test_queued_draft_stops_when_a_local_entry_arrives(self):
        self.queue(self.draft)
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(date=TODAY,name="加餐",items=[{"foodId":1,"grams":120}]))
        self.sync()
        self.assertEqual(self.current()["decision"]["state"],"stale")
        self.assertFalse(any(r.get("args",{}).get("operation")=="review" for r in self.server.calls))
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)
        with self.assertRaisesRegex(ValueError,"同一餐次"):
            self.queue(self.draft)
        self.assertTrue(self.queue(dict(date=TODAY,id="snack",decision="仅留分析"))["queued"])

    def test_alias_overlap_and_plan_do_not_create_actual_rows(self):
        with self.db:
            self.store.write(self.db,2,"workouts","POST",None,dict(date=TODAY,exerciseId=4,sets=2,weight=60,reps=6,done=True))
        self.strength["edits"]["moves"][0]["name"]="卧推"
        self.strength["edits"]["moves"][1]["name"]="卧推"
        with self.assertRaisesRegex(ValueError,"同一动作"):
            self.queue(self.strength)
        self.work.update(status="计划",state="仅分析")
        self.server.records()["version"]+=1
        self.sync()
        with self.assertRaises(ValueError):
            self.queue(self.strength)
        self.assertEqual(len(self.store.records(self.db,2,"workouts")),1)

    def test_analysis_menu_consent_requires_an_identical_granted_menu_and_receipt(self):
        self.server.change("menu","snack",dict(status="planned",start="14:30",items=[dict(foodId=1,grams=100)]))
        self.sync()
        with self.assertRaisesRegex(ValueError,"计划"):
            self.call("review-preview", self.draft)
        self.server.features["reviewMealTask"]="explicit/1"
        self.sync()
        original = self.call("review-preview", self.draft)
        self.assertEqual(original["plan"]["key"], "snack")
        self.assertEqual(original["plan"]["start"], "14:30")
        with self.assertRaises(ValueError):
            self.call("review-confirm", dict(self.draft, token=original["token"], confirm=True))
        self.assertTrue(self.call("review-confirm",dict(self.draft,token=original["token"],
                                                        confirm=True,completeMenu=True))["queued"])
        self.assertFalse(self.store.records(self.db,2,"meals"))
        def downgrade(request):
            self.assertNotEqual(request.get("args",{}).get("operation"),"review")
            return self.server(request)
        self.server.features.pop("reviewMealTask")
        self.sync(downgrade)
        self.assertEqual(self.current()["decision"]["state"],"stale")

    def test_authorized_analysis_menu_download_is_exact_and_remains_protected(self):
        self.server.features["reviewMealTask"]="explicit/1"
        approved=self.approved()
        approved["menu"]="snack"
        self.server.change("menu","snack",dict(status="done",start="14:30",items=[dict(foodId=1,grams=100)]))
        report=self.sync(self.attach([approved]))
        self.assertFalse(report["invalid"])
        meal,=self.store.records(self.db,2,"meals")
        link=self.db.execute("SELECT slot FROM meal_plan_links WHERE meal_id=?",(meal["id"],)).fetchone()
        self.assertEqual(link[0],"snack")
        self.assertEqual(self.db.execute("SELECT protected FROM diary_base WHERE kind='menu'").fetchone()[0],1)
        self.assertEqual(self.sync(self.attach([approved]))["outgoing"],0)
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)

    def test_unnegotiated_or_wrong_slot_menu_cannot_attach_a_protected_meal(self):
        release=self.approved()
        for enabled,menu in [(False,"snack"),(True,"breakfast"),(True,"snack")]:
            if enabled:
                self.server.features["reviewMealTask"]="explicit/1"
            self.server.records()["version"]+=1
            result=self.sync(self.attach([dict(release,menu=menu)]))
            self.assertTrue(result["invalid"])
            self.assertFalse(self.store.records(self.db,2,"meals"))

    def test_day_totals_include_confirmed_rows_only_and_bind_to_preview(self):
        preview=self.call("review-preview",self.draft)
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(date=TODAY,name="早餐",items=[{"foodId":1,"grams":80}]))
        with self.assertRaises(ValueError):
            self.call("review-confirm",dict(self.draft,confirm=True,token=preview["token"]))
        updated=self.call("review-preview",self.draft)
        expected=meal_totals([dict(foodId=1,grams=80)],FOOD_MAP)
        self.assertAlmostEqual(updated["dayTotals"]["kcal"],225.5+expected["kcal"])
        self.assertIsNone(updated["dayTotals"]["fat"])
        self.assertEqual(len(self.store.records(self.db,2,"meals")),1)

    def test_narrowing_scope_disables_access_to_review_ids_and_full_snapshots_immediately(self):
        from backend import diary_assistant
        self.queue(self.draft)
        self.assertIsNotNone(self.current()["decision"])
        with self.db:
            auto.queue_policy(self.db,self.config,dict(device=self.config["device"][:8].upper(),
                confirm=True,first=TODAY,previous=auto.scope_of(self.config),scopes=["training"]))
        summary=self.current()
        self.assertEqual(summary["items"],[])
        self.assertIsNone(summary["decision"])
        self.assertNotIn("reviews",summary["scopes"])
        self.assertFalse(summary["auto"])
        self.assertFalse(summary["canConfirm"])
        with self.assertRaises(ValueError):
            diary_assistant.snapshot(self.db,TODAY,"snack")
        self.assertEqual(self.store.records(self.db,2,"meals"),[])

    def test_pending_scope_or_revocation_prevents_delivery(self):
        self.queue(self.draft)
        with self.db:
            auto.queue_policy(self.db,self.config,dict(device=self.config["device"][:8].upper(),
                confirm=True,first=TODAY,previous=auto.scope_of(self.config),scopes=["training"]))
        with self.assertRaises(auto.LinkError):
            self.sync()
        with self.assertRaises(ValueError):
            self.queue(self.draft)
        auto.apply_policy(self.store,self.config,auto.pending_policy(self.db),self.server)
        self.assertIsNone(self.current()["decision"])
        with self.assertRaises(ValueError):
            self.queue(self.draft)
        with self.db:
            auto.disable(self.db)
        self.assertFalse(self.current()["auto"])
        self.assertFalse(self.store.records(self.db,2,"meals"))

    def test_before_sending_any_draft_recheck_access_and_scope(self):
        self.queue(self.draft)
        for reason in ("revoked","account","scope"):
            requests=[]
            def rejected(req):
                requests.append(req)
                if reason=="revoked":
                    raise auto.LinkError("revoked")
                return {**self.server.policy,**({"account":"e"*64} if reason=="account" else {"scopes":["reviews"]})}
            with self.assertRaisesRegex(auto.LinkError,reason):
                self.sync(rejected)
            self.assertEqual([r["action"] for r in requests],["index"])
            self.assertNotIn("args",requests[0])

    def test_obsolete_payload_is_scrubbed_before_confirmed_or_deleted_refresh(self):
        from backend import diary_reviews, meal_changes
        self.queue(self.draft)
        self.server.records()["version"]+=1
        self.sync()
        self.assertEqual(self.current()["decision"]["state"],"stale")
        self.assertEqual(self.db.execute("SELECT payload FROM diary_decision").fetchone()[0],"{}")
        self.assertFalse(meal_changes._pending(self.db,2,TODAY))
        with self.db:
            diary_reviews.save(self.db,2,TODAY,[self.meal,self.work])
            self.assertEqual(self.current()["decision"]["state"],"stale")
            diary_reviews.save(self.db,2,TODAY,[dict(self.meal,state="已记入",recordIds=["food3"]),self.work])
        self.assertIsNone(self.current()["decision"])
        with self.db:
            self.db.execute("INSERT INTO diary_decision VALUES(2,?,?,?,?)", (TODAY,"bar","{}","stale"))
            diary_reviews.save(self.db,2,TODAY,[])
        self.assertIsNone(self.current()["decision"])

    def test_never_reconfirm_a_new_day_total_while_offline(self):
        self.queue(self.draft)
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(date=TODAY,name="早餐",items=[{"foodId":1,"grams":66}]))
        self.sync()
        self.assertEqual(self.current()["decision"]["state"],"stale")
        self.assertFalse(any(r.get("args",{}).get("operation")=="review" for r in self.server.calls))

    def test_no_review_mutation_when_remote_downgrades_or_version_changed(self):
        self.queue(self.draft)
        self.server.features=None
        self.sync()
        self.assertFalse(self.current()["canConfirm"])
        self.assertFalse(any(r.get("args",{}).get("operation")=="review" for r in self.server.calls))
        self.assertEqual(self.current()["decision"]["state"],"stale")
        self.assertIn("dayTotals",self.call("review-preview",self.draft))
        with self.assertRaisesRegex(ValueError,"对话"):
            self.queue(self.draft)
        self.server.features=dict(movementDescriptions=True,reviewConfirmation=True,reviewMealRelease="per-meal-device")
        self.sync()
        self.queue(self.draft)
        self.server.records()["version"]+=1
        self.sync()
        self.assertFalse(any(r.get("args",{}).get("operation")=="review" for r in self.server.calls))
        self.assertFalse(self.store.records(self.db,2,"meals"))

    def approved(self):
        self.meal.update(state="已记入",recordIds=["meal7"])
        self.server.records().update(version=2,hidden=[dict(kind="meal",id="meal7"),dict(kind="complete",id="all")])
        return dict(id="meal7",reviewId=self.meal["id"],value=dict(slot=self.meal["slot"],
            source="照片估算",nutrients=self.meal["totals"],
            dishes=[dict(name=self.meal["description"],amountSource="photo",items=[])]))

    def attach(self,releases):
        def link(q):
            r=self.server(q)
            if q["action"]=="download":
                r["result"]["days"][0]["releasedMeals"]=releases
            return r
        return link

    def test_confirmed_photo_needs_device_authorization_replays_and_stays_protected(self):
        item=self.approved()
        self.assertEqual(self.sync()["incoming"],0)
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.server.records()["version"]+=1
        deliver=self.attach([item])
        report=self.sync(deliver)
        self.assertFalse(report["invalid"])
        self.assertEqual((report["incoming"],report["outgoing"]),(1,0))
        row,=self.store.records(self.db,2,"meals")
        self.assertEqual(row["labelSource"],"照片估算")
        self.assertEqual(row["labelValues"],self.meal["totals"])
        self.assertEqual(row["dishes"][0]["amountSource"],"photo")
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_days WHERE user_id=2").fetchall())
        self.assertEqual(self.db.execute("SELECT protected FROM diary_base WHERE remote_id='meal7'").fetchone()[0],1)
        with self.db:
            self.store.write(self.db,2,"meals","PUT",row["id"],{
                "name":"加餐","date":TODAY,"dishes":item["value"]["dishes"],
                "labelValues":{"kcal":121},"labelSource":"照片估算"})
        for i in range(3):
            self.server.records()["version"]+=1
            report=self.sync(deliver)
            self.assertEqual((report["incoming"],report["outgoing"]),(0,0))
            self.assertFalse(report["invalid"])
            meal,=self.store.records(self.db,2,"meals")
            self.assertEqual(meal["labelValues"]["kcal"],121)
        self.assertTrue(all(not d["changes"] for q in self.server.calls if q["action"]=="upload" for d in q["args"]["days"]))

    def test_ingredient_totals_are_independently_verified_and_cached_versions_upgrade(self):
        item=self.approved()
        grain=dict(foodId=1,grams=93)
        dish=dict(name=FOOD_MAP[1]["name"],amountSource="photo",items=[grain])
        item["value"]=dict(dishes=[dish],slot=self.meal["slot"])
        self.meal.update(items=[dict(grain,name=dish["name"])],totals=dict(kcal=419))
        self.assertEqual(self.sync(self.attach([item]))["invalid"],[TODAY])
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.meal["totals"]=meal_totals([grain],FOOD_MAP)
        self.server.features["reviewMealRelease"]="per-meal"
        self.assertFalse(self.sync()["invalid"])
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.server.features["reviewMealRelease"]="per-meal-device"
        self.assertEqual(self.sync(self.attach([item]))["incoming"],1)
        self.server.calls.clear()
        self.assertEqual(self.sync(self.attach([item]))["incoming"],0)
        self.assertFalse(any(q["action"]=="download" for q in self.server.calls))
        meal,=self.store.records(self.db,2,"meals")
        self.assertEqual(meal["totals"],self.meal["totals"])

    def test_unapproved_or_inconsistent_single_photo_cannot_enter_the_ledger(self):
        row=self.approved()
        for invalid in [[],[row,row],[dict(row,id="unrelated")],[dict(row,reviewId="bar")],
                [dict(row,value=dict(row["value"],source="估算"))],
                [dict(row,value=dict(row["value"],nutrients={"kcal":300}))],
                [dict(row,value=dict(row["value"],slot="午餐"))],
                [dict(row,value=dict(row["value"],attachment="unused"))]]:
            with self.subTest(case=len(invalid)):
                self.assertEqual(self.sync(self.attach(invalid))["invalid"],[TODAY])
                self.assertFalse(self.store.records(self.db,2,"meals"))
                self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        self.server.features["reviewMealRelease"]="per-meal"
        self.assertEqual(self.sync(self.attach([row]))["invalid"],[TODAY])
        self.assertFalse(self.store.records(self.db,2,"meals"))
        self.assertNotIn("reviewMeals",next(q for q in reversed(self.server.calls) if q["action"]=="download"))

    def test_approved_pull_does_not_overwrite_local_meal_or_silently_recreate(self):
        approved=self.approved()
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(date=TODAY,name="加餐",items=[{"foodId":1,"grams":120}]))
        report=self.sync(self.attach([approved]))
        self.assertFalse(report["invalid"])
        self.assertEqual(report["checkMeals"],[TODAY])
        self.assertEqual((report["incoming"],report["outgoing"]),(0,0))
        row,=self.store.records(self.db,2,"meals")
        self.assertEqual(row["items"][0]["grams"],120)

    def test_approved_pull_waits_for_receipt_and_lost_reply_is_not_a_second_meal(self):
        approved=self.approved()
        def interrupted(q):
            result=self.attach([approved])(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.sync(interrupted)
        self.assertFalse(self.store.records(self.db,2,"meals"))
        state=self.db.execute("SELECT state FROM diary_outbox").fetchone()[0]
        self.assertNotIn("releasedMeals",state)
        for _ in range(2):
            self.assertFalse(self.sync(self.attach([approved]))["invalid"])
        row,=self.store.records(self.db,2,"meals")
        self.assertEqual(row["labelSource"],"照片估算")
        with self.db:
            self.store.write(self.db,2,"meals","DELETE",row["id"],{})
        self.server.records()["version"]+=1
        self.assertFalse(self.sync(self.attach([approved]))["invalid"])
        self.assertFalse(self.store.records(self.db,2,"meals"))
