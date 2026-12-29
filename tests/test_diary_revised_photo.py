"""Explicitly released portion corrections on two disposable journal stores."""
from copy import deepcopy
from unittest import TestCase
import json

from backend import diary_auto as auto
from backend.formulas import meal_totals
from backend.store import FOOD_MAP
from test_diary_auto import TODAY
import test_diary_assistant as fixtures


class RevisedPhoto(TestCase):
    def setUp(self):
        flow = self.flow = fixtures.ReviewFlow()
        self.addCleanup(flow.doCleanups)
        flow.setUp()
        self.store, self.db, self.server = flow.store, flow.db, flow.server
        self.server.features.update(reviewMealTask="explicit/1", revisedPhotoMeal="reviewed/1")
        self.item = flow.approved()
        self.revise(100, first=True)

    def revise(self, grams, *, first=False, food=1, name="米饭"):
        if not first:
            self.item["revision"] = "confirmed"
            self.server.records()["version"] += 1
        ingredients = [dict(foodId=food, grams=grams)]
        self.item["value"] = dict(slot="加餐", dishes=[dict(name=name, amountSource="photo",items=ingredients)])
        self.flow.meal.update(items=[dict(ingredients[0],name=FOOD_MAP[food]["name"])],
                              totals=meal_totals(ingredients, FOOD_MAP))

    def transport(self, q):
        response = self.flow.attach([deepcopy(self.item)])(q)
        if q.get("revisedPhotoMeal")==1:
            self.assertEqual(q["action"], "download")
            self.assertEqual((q["assistant"], q["reviewMeals"], q["menuLinks"]), (1,1,1))
            response["revisedPhotoMeal"]="reviewed/1"
        return response

    def sync(self, custom=None):
        return self.flow.sync(custom or self.transport)

    def row(self):
        meal, = self.store.records(self.db,2,"meals")
        return meal

    def add(self, *, menu=False):
        if menu:
            self.item["menu"]="snack"
            self.server.change("menu","snack",dict(status="done",start="14:30",items=[dict(foodId=1,grams=100)]))
        report=self.sync()
        self.assertFalse(report["invalid"])
        self.assertEqual(report["incoming"],2 if menu else 1)
        self.server.calls.clear()
        return self.row()

    def test_correct_one_serving_in_place_and_keep_the_hidden_record_out_of_uploads(self):
        old=self.add()
        before=self.store.state(self.db,2,TODAY)["energyDay"]["known"]
        self.revise(165)
        report=self.sync()
        self.assertFalse(report["invalid"])
        self.assertEqual((report["incoming"],report["outgoing"]),(1,0))
        self.assertTrue(any(q.get("revisedPhotoMeal")==1 for q in self.server.calls))
        revised=self.row()
        self.assertEqual(old["id"],revised["id"])
        self.assertNotEqual(old["revision"],revised["revision"])
        self.assertEqual(revised["totals"],self.flow.meal["totals"])
        current=self.store.state(self.db,2,TODAY)["energyDay"]["known"]
        self.assertNotEqual(before,current)
        for k in ("kcal","protein","carbs","fat"):
            self.assertAlmostEqual(current[k],self.flow.meal["totals"][k],places=2)
        self.server.records()["version"]+=1
        self.assertEqual(self.sync()["incoming"],0)
        self.assertEqual(self.row()["revision"],revised["revision"])
        self.revise(130)
        self.assertEqual(self.sync()["incoming"],1)
        self.assertEqual(self.row()["totals"],self.flow.meal["totals"])
        self.assertEqual(self.db.execute("SELECT protected FROM diary_base WHERE kind='meal'").fetchone()[0],1)
        for q in self.server.calls:
            self.assertNotIn("releasedMeals",json.dumps(q))
            if q["action"]=="upload":
                self.assertTrue(all(not day["changes"] for day in q["args"]["days"]))
                self.assertNotIn("revisedPhotoMeal",q)

    def test_new_device_can_receive_a_freshly_authorized_revision_once(self):
        self.revise(160)
        self.assertEqual(self.sync()["incoming"],1)
        old=self.row()
        self.assertEqual(old["totals"],self.flow.meal["totals"])
        self.assertFalse(self.sync()["incoming"])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_revision_keeps_the_exact_done_plan_and_receipt(self):
        old=self.add(menu=True)
        def link():
            return self.db.execute("SELECT identity,meal_id,receipt FROM meal_plan_links WHERE user_id=2 AND date=?",
                                   (TODAY,)).fetchone()
        identity=link()["identity"]
        self.revise(180)
        report=self.sync()
        self.assertFalse(report["invalid"])
        self.assertEqual(report["incoming"],1)
        meal=self.row()
        self.assertEqual((old["id"],identity,link()["meal_id"],link()["receipt"]),
                         (meal["id"],link()["identity"],meal["id"],"photo:"+meal["revision"]))
        self.assertEqual(self.db.execute("SELECT protected FROM diary_base WHERE kind='menu'").fetchone()[0],1)
        self.assertFalse(self.sync()["outgoing"])
        self.item.pop("menu")
        self.revise(210)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],meal["revision"])

    def test_ordinary_release_cannot_count_as_renewed_consent(self):
        old=self.add()
        self.revise(140)
        self.item.pop("revision")
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_old_or_incomplete_capability_and_unacknowledged_protocol_cannot_replace(self):
        old=self.add()
        self.revise(140)
        for flag in ("movementDescriptions","reviewMealRelease","reviewMealTask","revisedPhotoMeal"):
            with self.subTest(flag=flag):
                prior=self.server.features.pop(flag)
                self.server.calls.clear()
                self.assertEqual(self.sync()["invalid"],[TODAY])
                self.assertFalse(any("revisedPhotoMeal" in q for q in self.server.calls))
                self.assertEqual(self.row()["revision"],old["revision"])
                self.server.features[flag]=prior
        self.assertEqual(self.sync(self.flow.attach([self.item]))["invalid"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_edit_then_restore_original_grams_is_still_a_local_edit(self):
        old=self.add()
        for n in (150,100):
            dishes=deepcopy(self.item["value"]["dishes"])
            dishes[0]["items"][0]["grams"]=n
            with self.db:
                self.store.write(self.db,2,"meals","PUT",old["id"],dict(name="加餐",date=TODAY,dishes=dishes))
        own=self.row()
        self.assertNotEqual(own["revision"],old["revision"])
        self.assertEqual(own["totals"],old["totals"])
        self.revise(180)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],own["revision"])

    def test_revision_after_delete_is_held_not_recreated(self):
        old=self.add()
        with self.db:
            self.store.write(self.db,2,"meals","DELETE",old["id"],{})
        self.revise(180)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertFalse(self.store.records(self.db,2,"meals"))

    def test_changed_identity_and_unprovable_meals_wait_for_review(self):
        old=self.add()
        for mode in ("food","dish","review","slot"):
            with self.subTest(mode=mode):
                self.revise(170,food=2 if mode=="food" else 1,name="另一个菜名" if mode=="dish" else "米饭")
                self.flow.meal["id"]=self.item["reviewId"]="fresh" if mode=="review" else "snack"
                self.flow.meal["slot"]=self.item["value"]["slot"]="午餐" if mode=="slot" else "加餐"
                self.assertEqual(self.sync()["checkMeals"],[TODAY])
                self.assertEqual(self.row()["revision"],old["revision"])

    def test_inconsistent_totals_or_unrecognized_confirmation_are_rejected(self):
        old=self.add()
        for case in ("missing-fat","energy","notice","duplicate"):
            with self.subTest(case=case):
                self.revise(170)
                if case=="missing-fat":
                    del self.flow.meal["totals"]["fat"]
                elif case=="energy":
                    self.flow.meal["totals"]["kcal"]+=1
                elif case=="notice":
                    self.item["revision"]=True
                else:
                    self.server.records()["reviews"].append(dict(self.flow.meal,id="second-analysis"))
                self.assertEqual(self.sync()["invalid"],[TODAY])
                self.assertEqual(self.row()["revision"],old["revision"])

    def test_another_meal_same_day_can_coexist_but_ambiguous_slot_cannot(self):
        old=self.add()
        with self.db:
            other=self.store.write(self.db,2,"meals","POST",None,dict(
                name="午餐",date=TODAY,items=[dict(foodId=2,grams=90)]))["id"]
        self.revise(130)
        report=self.sync()
        self.assertEqual((report["incoming"],report["outgoing"]),(1,1))
        rows={m["id"]:m for m in self.store.records(self.db,2,"meals")}
        self.assertEqual(rows[old["id"]]["totals"],self.flow.meal["totals"])
        self.assertEqual(rows[other]["items"][0]["grams"],90)
        pushes=[op for q in self.server.calls if q["action"]=="upload"
                for packet in q["args"]["days"] for op in packet["changes"]]
        self.assertEqual([(op["kind"],op["value"]["slot"]) for op in pushes],[("meal","午餐")])
        self.assertNotIn("meal7",json.dumps(pushes))
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,dict(
                name="加餐",date=TODAY,items=[dict(foodId=2,grams=55)]))
        self.revise(165)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        meals=self.store.records(self.db,2,"meals")
        self.assertEqual(len(meals),3)
        self.assertEqual(next(m for m in meals if m["id"]==old["id"])["revision"],rows[old["id"]]["revision"])

    def test_two_releases_in_same_slot_cannot_silently_replace_either_one(self):
        old=self.add()
        self.revise(165)
        other=dict(self.item,id="meal8",reviewId="second-review")
        cloud=self.server.records()
        cloud["hidden"].append(dict(kind="meal", id="meal8"))
        cloud["reviews"].append(dict(self.flow.meal,id="second-review",recordIds=["meal8"]))
        def both(q):
            r=self.transport(q)
            if q["action"]=="download":
                r["result"]["days"][0]["releasedMeals"].append(other)
            return r
        report=self.sync(both)
        self.assertEqual(report["checkMeals"],[TODAY])
        self.assertEqual(report["incoming"],0)
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_an_unacknowledged_second_version_is_not_persisted_or_applied(self):
        old=self.add()
        self.revise(185)
        def lose(q):
            result=self.transport(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.sync(lose)
        self.assertEqual(self.row()["revision"],old["revision"])
        outbox=self.db.execute("SELECT state FROM diary_outbox").fetchone()[0]
        for name in ("releasedMeals","diary_meal_receipts","serving","confirmed","menuDigest"):
            self.assertNotIn(name,outbox)
        for _ in range(2):
            self.assertFalse(self.sync()["invalid"])
        self.assertEqual(self.row()["id"],old["id"])
        self.assertEqual(self.row()["totals"],self.flow.meal["totals"])

    def test_pre_upgrade_record_cannot_be_rebound_by_replay_after_an_upgrade(self):
        del self.server.features["revisedPhotoMeal"]
        old=self.add()
        self.server.features["revisedPhotoMeal"]="reviewed/1"
        self.assertFalse(self.sync()["incoming"])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())
        self.revise(170)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_disable_and_register_another_device_cannot_reuse_the_old_grant(self):
        old=self.add()
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())
        with self.db:
            auto.disable(self.db)
            self.assertFalse(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())
            cfg=self.flow.config
            grant=auto.new_grant(cfg["origin"],cfg["first"],cfg["scopes"])
            self.server.policy.update(grant)
            self.flow.config=auto.bind(self.db,grant,self.server.policy)
        self.revise(170)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_scope_change_and_restore_while_waiting_invalidates_the_earlier_read(self):
        old=self.add()
        self.revise(155)
        def alter(q):
            result=self.transport(q)
            if q["action"]=="upload":
                with self.db:
                    scopes=self.db.execute("SELECT scopes FROM diary_auto WHERE user_id=2").fetchone()[0]
                    self.db.execute("""UPDATE diary_auto SET scopes='["training"]' WHERE user_id=2""")
                    self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2",(scopes,))
            return result
        self.assertEqual(self.sync(alter)["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])
        self.assertFalse(self.sync()["incoming"])

    def test_missing_meal_or_review_permission_omits_the_capability(self):
        for scope in ("reviews","meals","training"):
            with self.subTest(scope=scope):
                cfg=self.flow.config
                grant=auto.new_grant(cfg["origin"],cfg["first"],[scope])
                self.server.policy.update(grant)
                with self.db:
                    auto.disable(self.db)
                    self.flow.config=auto.bind(self.db,grant,self.server.policy)
                self.server.calls.clear()
                self.server.records().update(hidden=[],reviews=[],records={})
                self.server.records()["version"]+=1
                self.assertFalse(self.flow.sync()["invalid"])
                self.assertTrue(any(q["action"]=="download" for q in self.server.calls))
                self.assertFalse(any("revisedPhotoMeal" in q for q in self.server.calls))

    def test_mismatched_account_rejects_release_before_any_ledger_operation(self):
        old=self.add()
        self.revise(140)
        def other(q):
            reply=self.transport(q)
            if q["action"]=="download":
                reply["account"]="0"*64
            return reply
        with self.assertRaisesRegex(auto.LinkError,"account"):
            self.sync(other)
        self.assertEqual(self.row()["revision"],old["revision"])
        self.assertFalse(any(q["action"]=="upload" for q in self.server.calls))

    def test_unprotected_or_unlinked_plan_and_changed_identity_cannot_be_replaced(self):
        old=self.add(menu=True)
        with self.db:
            self.db.execute("UPDATE meal_plan_links SET identity='fresh' WHERE user_id=2")
        self.revise(150)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])
        with self.db:
            self.db.execute("UPDATE diary_base SET protected=0 WHERE user_id=2 AND kind='meal'")
        self.revise(180)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_unverified_label_revision_cannot_replace_a_weighed_meal(self):
        old=self.add()
        self.revise(125)
        self.flow.meal.update(items=[],totals={"kcal":125,"protein":20,"carbs":10,"fat":1})
        self.item["value"].update(dishes=[dict(name="米饭",amountSource="photo",items=[])],
                                  source="照片估算",nutrients=self.flow.meal["totals"])
        self.assertEqual(self.sync()["invalid"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_newer_release_must_not_change_the_same_day_version(self):
        old=self.add()
        self.revise(140)
        self.server.records()["version"]-=1
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(2,?)",(TODAY,))
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_a_review_without_a_per_device_release_is_only_a_review(self):
        old=self.add()
        self.revise(120)
        def review_only(q):
            result=self.transport(q)
            if q["action"]=="download":
                result["result"]["days"][0].pop("releasedMeals",None)
            return result
        self.assertFalse(self.sync(review_only)["invalid"])
        self.assertEqual(self.row()["revision"],old["revision"])
        self.server.records()["version"]+=1
        self.assertEqual(self.sync()["incoming"],1)
        self.assertEqual(self.row()["totals"],self.flow.meal["totals"])

    def test_recipe_yield_is_fixed_but_a_corrected_serving_is_recomputed(self):
        def scale(portion):
            self.item["value"]["dishes"][0].update(yieldGrams=200,portionGrams=portion)
            self.flow.meal.update(cookedGrams=200,portionGrams=portion,
                totals=meal_totals([dict(foodId=1,grams=portion/2)], FOOD_MAP))
        scale(80)
        old=self.add()
        self.revise(100)
        scale(140)
        self.assertEqual(self.sync()["incoming"],1)
        meal=self.row()
        self.assertEqual(meal["id"],old["id"])
        self.assertEqual(meal["totals"],self.flow.meal["totals"])
        self.assertAlmostEqual(meal["items"][0]["grams"],70)
        self.revise(100)
        scale(180)
        self.item["value"]["dishes"][0]["yieldGrams"]=300
        self.flow.meal.update(cookedGrams=300,totals=meal_totals([dict(foodId=1,grams=60)], FOOD_MAP))
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],meal["revision"])

    def test_ingredient_order_and_dish_boundaries_are_part_of_proof(self):
        def plated(reverse=False,split=False):
            items=[dict(foodId=1,grams=120),dict(foodId=2,grams=60)]
            if reverse:
                items.reverse()
            parts=[items[:1],items[1:]] if split else [items]
            self.item["value"]["dishes"]=[dict(name="双拼",amountSource="photo",items=x) for x in parts]
            self.flow.meal.update(items=[dict(i,name=FOOD_MAP[i["foodId"]]["name"]) for i in items],
                                  totals=meal_totals(items, FOOD_MAP))
        plated()
        old=self.add()
        self.revise(120)
        plated(reverse=True)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.revise(120)
        plated(split=True)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def test_a_local_edit_after_read_and_before_ack_is_not_overwritten(self):
        old=self.add()
        self.revise(155)
        def edit(q):
            result=self.transport(q)
            if q["action"]=="upload":
                dishes=deepcopy(self.item["value"]["dishes"])
                dishes[0]["items"][0]["grams"]=90
                with self.db:
                    self.store.write(self.db,2,"meals","PUT",old["id"],dict(name="加餐",date=TODAY,dishes=dishes))
            return result
        report=self.sync(edit)
        self.assertFalse(report["incoming"])
        self.assertTrue(report["checkMeals"] or report["again"])
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["items"][0]["grams"],90)

    def test_rollback_preserves_the_old_ledger_when_local_update_fails(self):
        from unittest.mock import patch
        old=self.add(menu=True)
        self.revise(155)
        with patch("backend.diary_assistant._remember",side_effect=ValueError("合成回滚")):
            self.assertEqual(self.sync()["invalid"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])
        self.assertEqual(self.db.execute("SELECT receipt FROM meal_plan_links WHERE meal_id=?",
                         (old["id"],)).fetchone()[0],"photo:"+old["revision"])
        for _ in range(2):
            self.assertFalse(self.sync()["invalid"])
        self.assertEqual(self.row()["totals"],self.flow.meal["totals"])
        self.assertEqual(self.row()["id"],old["id"])

    def test_response_loss_followed_by_withdrawal_does_not_replay_an_old_approval(self):
        old=self.add(menu=True)
        self.revise(210)
        def lost(q):
            result=self.transport(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaisesRegex(auto.LinkError,"offline"):
            self.sync(lost)
        self.server.records()["version"]+=1
        def revoked(q):
            result=self.transport(q)
            if q["action"]=="download":
                result["result"]["days"][0].pop("releasedMeals")
            return result
        for _ in range(3):
            self.assertEqual(self.sync(revoked)["incoming"],0)
            self.assertEqual(self.row()["revision"],old["revision"])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        self.assertEqual(self.db.execute("SELECT receipt FROM meal_plan_links WHERE meal_id=?",
                         (old["id"],)).fetchone()[0],"photo:"+old["revision"])

    def test_disabling_sync_while_the_receipt_is_in_flight_cancels_the_read(self):
        old=self.add()
        self.revise(210)
        def revoke(q):
            result=self.transport(q)
            if q["action"]=="upload":
                with self.db:
                    auto.disable(self.db)
            return result
        with self.assertRaises(auto.LinkError):
            self.sync(revoke)
        self.assertEqual(self.row()["revision"],old["revision"])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())

    def test_proof_scope_and_recipe_are_not_disclosed_in_uploads_or_regular_downloads(self):
        from backend import diary_guard
        old=self.add(menu=True)
        self.revise(135)
        self.assertEqual(self.sync()["incoming"],1)
        proof=self.db.execute("SELECT proof FROM diary_meal_receipts WHERE meal_id=?",(old["id"],)).fetchone()[0]
        grant=diary_guard.stamp(self.db,2)
        self.assertRegex(proof,r"^[a-f0-9]{64}$")
        self.assertIsNotNone(grant)
        self.assertEqual({q["action"] for q in self.server.calls},{"index","download","upload"})
        for q in self.server.calls:
            body=json.dumps(q,ensure_ascii=False)
            for value in (proof,grant,"releasedMeals","grant","serving","menuDigest","meal7","米饭",
                          "foodId","kcal","photo:","recordIds","receipt","reviewId","confirmed"):
                self.assertNotIn(value,body)
            self.assertEqual("revisedPhotoMeal" in q, q["action"]=="download")

    def test_a_renewed_consent_for_the_same_grams_also_consumes_its_version(self):
        old=self.add()
        self.revise(100)
        self.assertEqual(self.sync()["incoming"],0)
        self.assertEqual(self.row()["revision"],old["revision"])
        self.revise(180)
        self.server.records()["version"]-=1
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(2,?)",(TODAY,))
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])

    def restart(self):
        from contextlib import closing
        from backend.store import Store
        self.db.close()
        self.flow.store=self.store=Store(self.store.path)
        self.flow.db=self.db=self.enterContext(closing(self.store.connect()))
        self.flow.config=auto.grant(self.db)

    def test_same_device_restart_restores_only_the_local_receipt(self):
        old=self.add(menu=True)
        self.restart()
        self.revise(185)
        self.assertEqual(self.sync()["incoming"],1)
        updated=self.row()
        self.assertEqual((updated["id"],updated["totals"]),(old["id"],self.flow.meal["totals"]))
        self.restart()
        self.assertEqual(self.sync()["incoming"],0)
        self.assertEqual(self.row()["revision"],updated["revision"])

    def test_opening_a_database_from_before_receipts_never_fabricates_consent(self):
        from contextlib import closing
        from unittest.mock import patch
        from backend.store import Store
        # Simulate the former schema in a second empty database under the
        # temporary fixture. No real diary is opened or altered.
        before,marker,after=auto.SCHEMA.partition("CREATE TABLE IF NOT EXISTS diary_meal_receipts")
        self.assertTrue(marker)
        with patch.object(auto,"SCHEMA",before+after.partition(";")[2]):
            self.flow.store=self.store=Store(self.store.path.with_name("earlier.sqlite3"))
        self.flow.db=self.db=self.enterContext(closing(self.store.connect()))
        with self.db:
            self.flow.config=auto.bind(self.db,self.flow.config,self.server.policy)
        self.assertFalse(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='diary_meal_receipts'").fetchone())
        del self.server.features["revisedPhotoMeal"]
        old=self.add(menu=True)
        self.restart()
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())
        self.server.features["revisedPhotoMeal"]="reviewed/1"
        self.revise(185)
        self.assertEqual(self.sync()["checkMeals"],[TODAY])
        self.assertEqual(self.row()["revision"],old["revision"])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_meal_receipts").fetchone())

    def test_explicit_releases_for_separate_slots_do_not_share_receipts(self):
        lunch=deepcopy(self.item)
        lunch.update(id="meal8",reviewId="lunch")
        lunch["value"]["slot"]="午餐"
        review=dict(deepcopy(self.flow.meal),id="lunch",slot="午餐",recordIds=["meal8"])
        cloud=self.server.records()
        cloud["hidden"].append(dict(kind="meal",id=lunch["id"]))
        cloud["reviews"].append(review)
        def both(q):
            result=self.transport(q)
            if q["action"]=="download":
                result["result"]["days"][0]["releasedMeals"].append(deepcopy(lunch))
            return result
        def meals():
            return {m["name"]:m for m in self.store.records(self.db,2,"meals")}
        self.assertEqual(self.sync(both)["incoming"],2)
        first=meals()
        self.assertEqual(set(first),{"加餐","午餐"})
        self.revise(145)
        self.assertEqual(self.sync(both)["incoming"],1)
        after=meals()
        self.assertEqual(after["午餐"]["revision"],first["午餐"]["revision"])
        self.assertEqual(after["加餐"]["totals"],self.flow.meal["totals"])
        lunch.update(revision="confirmed")
        lunch["value"]["dishes"][0]["items"][0]["grams"]=200
        review["items"][0]["grams"]=200
        review["totals"]=meal_totals(review["items"],FOOD_MAP)
        cloud["version"]+=1
        self.assertEqual(self.sync(both)["incoming"],1)
        final=meals()
        self.assertEqual(final["午餐"]["totals"],review["totals"])
        self.assertEqual(final["加餐"]["revision"],after["加餐"]["revision"])
        self.assertEqual({k:v["id"] for k,v in first.items()},{k:v["id"] for k,v in final.items()})
        self.assertEqual(self.db.execute("SELECT count(DISTINCT proof) FROM diary_meal_receipts").fetchone()[0],2)
