"""Meal confirmation tests use only disposable local profiles and in-process projection."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from uuid import uuid4

from backend import diary_records, diary_sync, meal_changes, meal_plans
from backend.store import Store


DAY = (date.today()-timedelta(days=45)).isoformat()
OTHER = (date.today()-timedelta(days=46)).isoformat()
RICE = [{"foodId":1,"grams":200}]


class MealPlanSafety(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder/"sample.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def change(self, action, uid=2, **fields):
        data = {"date":DAY,"key":"lunch","confirm":True,"action":action,**fields}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return meal_plans.change(self.store,self.db,uid,data)

    def plan(self, uid=2, day=DAY, key="lunch"):
        return next(row for row in meal_plans.display(self.db,uid)
                    if (row["date"],row["key"])==(day,key))

    def write(self, existing=None, uid=2, **fields):
        with self.db:
            data = {"name":"午餐","date":DAY,"dishes":[
                {"name":"米饭","items":RICE,"portionGrams":200}],**fields}
            return self.store.write(self.db,uid,"meals","PUT" if existing else "POST",existing,data)["id"]

    def delete(self, mid):
        with self.db:
            self.store.write(self.db,2,"meals","DELETE",mid,{})

    def meals(self, day=DAY):
        return self.store.records(self.db,2,"meals",day,day)

    def test_many_plans_share_one_revision_read_and_keep_the_original_guards(self):
        with self.db:
            for i in range(28):
                d=(date.today()-timedelta(days=45+i)).isoformat()
                for key in ("dinner","lunch","breakfast"):
                    meal_plans.set_plan(self.db,2,d,key,dict(status="planned",items=RICE))
        self.write()
        self.write(uid=1)
        self.write(date=OTHER)
        for granted in (False,True):
            if granted:
                with self.db:
                    self.db.execute("INSERT INTO diary_grant_stamps VALUES (2,?)",(uuid4().hex,))
            count=[]
            meals=self.store.records(self.db,2,"meals")
            self.db.set_trace_callback(lambda statement:count.append(1) if statement.lstrip().upper().startswith("SELECT") else None)
            try:
                rows=meal_plans.display(self.db,2,meals)
            finally:
                self.db.set_trace_callback(None)
            self.assertLessEqual(len(count),6)
            self.assertEqual(len(rows),84)
            self.assertEqual([p["key"] for p in rows[:3]],["breakfast","lunch","dinner"])
            for row in rows:
                identity=self.db.execute("SELECT identity FROM meal_plan_links WHERE user_id=2 AND date=? AND slot=?",
                                         (row["date"],row["key"])).fetchone()[0]
                self.assertEqual(row["token"],meal_plans._token(self.db,2,row["date"],row["key"],identity))

    def test_link_or_explicit_second_serving(self):
        self.change("add",items=RICE)
        old = self.plan()
        mid = self.write(name="午饭")
        self.write(name="早餐")
        other = self.write(dishes=[{"name":"测试菜","items":[{"foodId":2,"grams":140}]}])
        self.write(uid=1)
        self.write(date=OTHER)
        plan = self.plan()
        self.assertEqual(plan["matchedMealIds"], [mid])
        for action, args in (("eat",{"extra":True,"token":old["token"]}),("eat",{}),
                             ("link",{"mealId":other}),("link",{"mealId":True}),
                             ("link",{"mealId":mid,"items":RICE}),("eat",{"extra":1})):
            with self.assertRaises(ValueError):
                self.change(action,**{"token":plan["token"],**args})
        before = self.meals()
        linked = dict(token=plan["token"],mealId=mid)
        saved=self.change("link",**linked)
        self.assertTrue(saved["linked"])
        self.assertEqual(saved["revision"],next(m["revision"] for m in before if m["id"]==mid))
        replay=self.change("link",**linked)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["revision"],saved["revision"])
        self.assertEqual(before,self.meals())
        self.assertFalse(meal_plans.display(self.db,2))
        self.change("add",items=RICE)
        data = dict(token=self.plan()["token"],extra=True)
        self.assertNotEqual(self.change("eat",**data)["id"],mid)
        self.assertTrue(self.change("eat",**data)["replayed"])
        self.assertEqual(len(self.meals()),len(before)+1)

    def test_previous_completion_returns_changed_after_portion_edit(self):
        self.change("add",items=RICE)
        eating=dict(token=self.plan()["token"],items=[{"foodId":1,"grams":116}])
        result=self.change("eat",**eating)
        self.assertEqual(result["revision"],self.meals()[0]["revision"])
        replay=self.change("eat",**eating)
        self.assertFalse(replay.get("changed"))
        self.assertEqual(result["revision"],replay["revision"])
        self.write(result["id"],dishes=[{"name":"米饭","items":[{"foodId":1,"grams":91}]}])
        replay=self.change("eat",**eating)
        self.assertTrue(replay["replayed"])
        self.assertTrue(replay["changed"])
        self.assertNotIn("id",replay)
        self.assertNotIn("revision",replay)
        meal,=self.meals()
        self.assertEqual(meal["items"][0]["grams"],91)
        self.assertFalse(meal_plans.display(self.db,2))

    def test_add_retry_across_restart_and_recycled_plan(self):
        request = str(uuid4())
        self.change("add",items=RICE,requestId=request)
        plan = self.plan()
        self.assertTrue(self.change("add",items=RICE,requestId=request)["replayed"])
        eat = dict(token=plan["token"],items=[{"foodId":1,"grams":150}])
        mid = self.change("eat",**eat)["id"]
        self.store = Store(self.store.path)
        self.assertTrue(self.change("eat",**eat)["replayed"])
        self.assertTrue(self.change("add",items=RICE,requestId=request)["replayed"])
        self.assertEqual(self.meals()[0]["items"][0]["grams"],150)
        self.assertFalse(meal_plans.display(self.db,2))
        with self.assertRaises(ValueError):
            self.change("eat",token=plan["token"],items=RICE)
        with self.assertRaises(ValueError):
            self.change("add",items=RICE,requestId=request,date=OTHER)
        self.assertIsNotNone(meal_plans.undo_anchor(self.db,2,mid))
        self.change("add",items=RICE,requestId=str(uuid4()))
        self.assertNotEqual(plan["token"],self.plan()["token"])
        with self.assertRaises(ValueError):
            self.change("eat",**eat)
        with self.assertRaises(ValueError):
            self.change("add",items=RICE,requestId=request)
        self.assertEqual(len(self.meals()),1)

    def test_concurrent_confirmations_and_response_loss(self):
        self.change("add",items=RICE)
        request=dict(date=DAY,key="lunch",action="eat",token=self.plan()["token"],confirm=True)
        barrier=Barrier(3)
        def confirm():
            with closing(self.store.connect()) as db,db:
                barrier.wait(timeout=10)
                db.execute("BEGIN IMMEDIATE")
                return meal_plans.change(self.store,db,2,request)
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies=[job.result() for job in [pool.submit(confirm) for _ in range(3)]]
        self.assertEqual(len({r["id"] for r in replies}),1)
        self.assertEqual(sum(bool(r.get("replayed")) for r in replies),2)
        self.assertEqual(len(self.meals()),1)
        self.assertEqual(self.meals()[0]["items"][0]["grams"],200)

    def test_photo_source_never_releases_plan_state(self):
        self.change("add",items=RICE)
        first=self.write(dishes=[{"name":"米饭","amountSource":"photo","weightBasis":"weighed",
                                 "items":RICE,"portionGrams":200}])
        second=self.write(dishes=[{"name":"米饭","portionGrams":200}],
                          labelValues={"kcal":232},labelSource="照片估算")
        plan=self.plan()
        self.assertEqual(plan["blockedMealIds"],[first,second])
        for mid in plan["blockedMealIds"]:
            with self.assertRaises(ValueError):
                self.change("link",token=plan["token"],mealId=mid)
        with self.assertRaises(ValueError):
            self.change("eat",token=plan["token"])
        rows,_=diary_records.collect(self.store,self.db,2,DAY,DAY,["meals"],False)
        self.assertEqual(rows[DAY],{("menu","lunch"):{"items":RICE,"status":"planned"}})

    def test_cross_profile_date_slot_stale_record_and_future(self):
        future=(date.today()+timedelta(days=1)).isoformat()
        rows=({},{"uid":1},{"date":OTHER},{"key":"dinner"},{"date":future})
        for fields in rows:
            self.change("add",items=RICE,**fields)
        for fields in rows[1:]:
            with self.assertRaises(ValueError):
                self.change("skip",token=self.plan()["token"],**fields)
        with self.assertRaises(ValueError):
            self.change("eat",token=self.plan(day=future)["token"],date=future)
        mid = self.write()
        plan = self.plan()
        self.delete(mid)
        new = self.write()
        self.assertNotEqual(plan["token"],self.plan()["token"])
        with self.assertRaises(ValueError):
            self.change("link",token=plan["token"],mealId=new)
        self.assertFalse(meal_plans.undo_anchor(self.db,2,new))

    def test_undo_delete_and_retime_preserve_the_original_plan(self):
        self.change("add",items=RICE)
        prior=self.plan()
        mid=self.change("eat",token=prior["token"])["id"]
        anchor=meal_plans.undo_anchor(self.db,2,mid)
        self.write(mid,dishes=[{"name":"米饭","items":[{"foodId":1,"grams":155}]}])
        self.assertEqual(meal_plans.undo_anchor(self.db,2,mid),anchor)
        self.write(mid,date=OTHER)
        self.assertNotEqual(self.plan()["token"],prior["token"])
        with self.assertRaises(ValueError):
            meal_plans.restore_anchor(self.db,2,anchor,mid)
        self.write(mid,date=DAY)
        with self.db:
            meal_plans.restore_anchor(self.db,2,anchor,mid)
            meal_plans.restore_anchor(self.db,2,anchor,mid)
        self.assertFalse(meal_plans.display(self.db,2))
        self.delete(mid)
        self.assertEqual(self.plan()["matchedMealIds"],[])
        self.write(name="早餐")
        replacement=self.write()
        with self.db:
            meal_plans.restore_anchor(self.db,2,anchor,replacement)
        self.assertEqual(meal_plans.undo_anchor(self.db,2,replacement),anchor)
        self.delete(replacement)
        self.change("skip",token=self.plan()["token"])
        self.change("add",items=RICE)
        with self.assertRaises(ValueError):
            meal_plans.restore_anchor(self.db,2,anchor,self.write())

    def test_legacy_schema_backfill_and_wire_projection(self):
        self.change("add",items=RICE)
        with self.db:
            self.db.execute("DELETE FROM meal_plan_links WHERE user_id=2")
        self.store=Store(self.store.path)
        current=self.plan()
        self.change("eat",token=current["token"])
        rows,_=diary_records.collect(self.store,self.db,2,DAY,DAY,["meals"],False)
        self.assertEqual(rows[DAY]["menu","lunch"],{"items":RICE,"status":"done"})
        self.assertNotIn(current["token"],str(rows))
        self.assertNotIn("matchedMealIds",str(rows))
        self.assertNotIn("identity",str(rows))
        # A synchronizer reapplying the same plan must not detach its local anchor.
        mid=self.meals()[0]["id"]
        with self.db:
            meal_plans.set_plan(self.db,2,DAY,"lunch",rows[DAY]["menu","lunch"])
        self.assertIsNotNone(meal_plans.undo_anchor(self.db,2,mid))
        self.delete(mid)
        self.assertEqual(self.plan()["items"][0]["grams"],200)

    def test_actual_undo_receipt_restores_deleted_link_once(self):
        self.change("add",items=RICE)
        mid=self.change("eat",token=self.plan()["token"])["id"]
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(?,?)",(2,DAY))
            deleted=meal_changes.change(self.store,self.db,2,"DELETE",mid,
                dict(requestId=uuid4().hex,revision=self.meals()[0]["revision"]))
        self.assertTrue(self.plan())
        self.assertFalse(self.meals())
        request=dict(requestId=uuid4().hex,confirm=True,undo=deleted["undo"])
        with self.db:
            result=meal_changes.change(self.store,self.db,2,"UNDO",None,request)
            replay=meal_changes.change(self.store,self.db,2,"UNDO",None,request)
        self.assertTrue(replay["replayed"])
        self.assertEqual(len(self.meals()),1)
        self.assertEqual(meal_plans.undo_anchor(self.db,2,result["id"]),deleted["undo"]["plan"])
        self.assertFalse(meal_plans.display(self.db,2))
        self.assertTrue(self.store.state(self.db,2,DAY)["energyDay"]["completed"])

    def test_edit_substitution_or_photo_reopens_plan_and_undo_links_original(self):
        self.change("add",items=RICE)
        mid=self.change("eat",token=self.plan()["token"])["id"]
        anchor=meal_plans.undo_anchor(self.db,2,mid)
        for dish in ({"name":"另一餐食","items":[{"foodId":2,"grams":200}]},
                     {"name":"米饭","amountSource":"photo","portionGrams":200,"items":RICE}):
            with self.db:
                edited=meal_changes.change(self.store,self.db,2,"PUT",mid,
                    dict(requestId=uuid4().hex,revision=self.meals()[0]["revision"],
                         date=DAY,name="午餐",dishes=[dish]))
            self.assertIsNone(meal_plans.undo_anchor(self.db,2,mid))
            self.assertEqual(self.plan()["blockedMealIds"],[mid] if "amountSource" in dish else [])
            with self.db:
                meal_changes.change(self.store,self.db,2,"UNDO",None,
                    dict(requestId=uuid4().hex,confirm=True,undo=edited["undo"]))
            self.assertEqual(meal_plans.undo_anchor(self.db,2,mid),anchor)
            self.assertFalse(meal_plans.display(self.db,2))
            self.assertEqual(self.meals()[0]["items"][0]["foodId"],1)

    def test_confirmed_remote_deletion_reopens_local_plan_and_next_delta(self):
        self.change("add",items=RICE)
        self.change("eat",token=self.plan()["token"])
        info={"protocol":diary_sync.PROTOCOL,"origin":"https://synthetic.example.chatgpt.site","account":"1"*64}
        cfg={"scopes":["meals"],"analysis":False,"first":DAY,"last":DAY}
        def call(action,data):
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                return diary_sync.dispatch(self.store,self.db,2,action,data)
        def view(records,version):
            data=dict(cfg,bundle={**info,**cfg,"days":[dict(date=DAY,version=version,records=records)]})
            return data,call("preview",data)
        def send(data,preview,choices):
            packet=call("confirm",dict(data,confirm=True,token=preview["token"],choices=choices))
            [day]=packet["days"]
            receipt=dict(batch=packet["batch"],status="ok",date=DAY,version=day["version"]+int(bool(day["changes"])))
            reply=call("receipt",dict(info,batch=packet["batch"],receipts=[receipt]))
            self.assertEqual(reply["done"],[DAY])
            return day["changes"]
        call("authorize",dict(info,confirm=True))
        posted=send(*view([],0),{})
        self.assertEqual(len(posted),2)
        remote=[item for item in posted if item["kind"]=="menu"]
        data,preview=view(remote,2)
        [deletion]=preview["changes"]
        self.assertEqual(deletion["action"],"delete")
        self.assertEqual(send(data,preview,{deletion["key"]:"cloud"}),[])
        self.assertFalse(self.meals())
        self.assertTrue(self.plan())
        next_data,next_preview=view(remote,2)
        [change]=send(next_data,next_preview,{})
        self.assertEqual((change["kind"],change["value"]["status"]),("menu","planned"))

    def test_independent_same_dish_requires_choice_even_at_equal_weights(self):
        self.change("add",items=RICE)
        self.change("eat",token=self.plan()["token"])
        rows,hidden=diary_records.collect(self.store,self.db,2,DAY,DAY,["meals"],False)
        local=rows[DAY]
        lid=next(i for k,i in local if k=="meal")
        cfg={"scopes":["meals"],"analysis":False,"first":DAY,"last":DAY}
        def compare(remote_id, grams):
            remote={"date":DAY,"version":2,"records":[
                {"kind":"menu","id":"lunch","value":local["menu","lunch"]},
                {"kind":"meal","id":remote_id,"value":{"slot":"午餐","dishes":[
                    {"name":"米饭","items":[{"foodId":1,"grams":grams}],"portionGrams":grams}]}}]}
            pairs,_=diary_sync.merge_day(self.db,2,DAY,cfg,local,hidden,remote)
            return {"date":DAY,"pairs":pairs}
        self.assertTrue(all(p["action"]=="same" for p in compare(lid,200)["pairs"]))
        for grams in (150,200):
            plan=compare("other-serving",grams)
            groups={p.get("group") for p in plan["pairs"] if p["kind"]=="meal"}
            self.assertEqual(len(groups),1)
            [key]=groups
            self.assertTrue(key)
            with self.assertRaises(ValueError):
                diary_sync.select_ops(plan,{})
            for choice,counts in (("local",(0,1)),("cloud",(1,0)),("both",(1,1))):
                pulls,pushes,_=diary_sync.select_ops(plan,{key:choice})
                self.assertEqual((len(pulls),len(pushes)),counts)
        self.assertEqual(len(self.meals()),1)


if __name__=="__main__":
    unittest.main()
