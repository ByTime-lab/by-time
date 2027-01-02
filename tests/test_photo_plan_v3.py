"""Local-only fixtures. A confirmed photograph may replace just the reviewed plan."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import unittest

from backend import diary_auto as auto, diary_guard, diary_records, diary_reviews, meal_changes, meal_photo_review, meal_plans
import test_diary_photo_dispatch as photo_tests
from backend.store import Store
from test_meal_photo_review import TODAY, dish


class PhotoPlan(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory())) / "day.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.data = dict(date=TODAY, name="早餐", photoEstimate=dict(netGrams=250.23,
                         dishes=[dict(dish("鸡蛋", 50), locked=True), dish("米饭", 170)]))
        self.plan()

    def plan(self, start="08:00"):
        with self.db:
            meal_plans.set_plan(self.db, 2, TODAY, "breakfast", dict(
                status="planned", start=start, items=[dict(foodId=1, grams=210)]))

    def view(self):
        return meal_photo_review.preview(self.store, self.db, 2, self.data)

    def packet(self):
        v = self.view()
        return dict(self.data, planToken=v["plan"]["token"], previewId=v["previewId"],
                    requestId=uuid4().hex, syncPhotoMeal=False,
                    journalVersion=diary_guard.journal_version(self.db, 2))

    def save(self, packet, uid=2):
        with self.db:
            return meal_changes.change(self.store, self.db, uid, "POST", None, packet, photo=True)

    def ordinary(self, method, rec=None, **data):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, method, rec, dict(requestId=uuid4().hex, **data))

    def rows(self):
        return self.store.records(self.db, 2, "meals")

    def status(self):
        (_, _, p), = meal_plans.entries(self.db, 2, TODAY, TODAY)
        return p["status"]

    def test_one_review_one_actual_one_completion(self):
        v = self.view()
        self.assertEqual(v["plan"]["key"], "breakfast")
        self.assertEqual(v["plan"]["start"], "08:00")
        self.assertEqual([d["grams"] for d in v["dishes"]], [50, 200.23])
        self.assertEqual(self.status(), "planned")
        self.assertFalse(self.rows())
        packet = self.packet()
        saved = self.save(packet)
        self.assertEqual(self.save(packet)["id"], saved["id"])
        meal, = self.rows()
        self.assertEqual({k: meal["totals"][k] for k in v["totals"]}, v["totals"])
        self.assertEqual(self.status(), "done")
        self.assertEqual(meal_plans.undo_anchor(self.db, 2, meal["id"])["key"], "breakfast")
        again = self.view()
        self.assertNotIn("plan", again)
        self.assertEqual([e["id"] for e in again["existing"]], [meal["id"]])
        self.assertFalse(again["canSync"])
        projected, hidden = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["meals"], False)
        self.assertIn((TODAY, "menu", "breakfast"), hidden)
        self.assertNotIn(("menu", "breakfast"), projected.get(TODAY, {}))
        self.assertFalse(any(k == "meal" for k, _ in projected.get(TODAY, {})))
        packet = dict(self.data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                      syncPhotoMeal=False, previewId=again["previewId"])
        with self.assertRaisesRegex(ValueError, "核对"):
            self.save(packet)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.store.state(self.db, 2, TODAY)["summary"]["known"]["kcal"], v["totals"]["kcal"])

    def test_stale_implicit_and_wrong_profile_do_not_write(self):
        packet = self.packet()
        absent = dict(packet)
        del absent["planToken"]
        for wrong in (absent, dict(packet, planToken="wrong"), dict(packet, planToken=True)):
            with self.assertRaises(ValueError):
                self.save(wrong)
        with self.assertRaises(ValueError):
            self.save(packet, 1)
        self.plan("09:00")
        with self.assertRaises(ValueError):
            self.save(packet)
        self.assertFalse(self.rows())
        self.assertEqual(self.status(), "planned")

    def test_delete_undo_and_change_slot_preserve_the_right_link(self):
        self.save(self.packet())
        meal, = self.rows()
        removed = self.ordinary("DELETE", meal["id"], revision=meal["revision"])
        self.assertEqual(self.status(), "planned")
        self.ordinary("UNDO", confirm=True, undo=removed["undo"])
        self.assertEqual(self.status(), "done")
        restored, = self.rows()
        moved = self.ordinary("PUT", restored["id"], revision=restored["revision"],
                              **dict(meal_changes._snapshot(restored), name="午餐"))
        self.assertEqual(self.status(), "planned")
        self.ordinary("UNDO", confirm=True, undo=moved["undo"])
        self.assertEqual(self.status(), "done")

    def connect(self, supported=True):
        grant = auto.new_grant(photo_tests.ORIGIN, TODAY, ["meals"])
        self.site = photo_tests.Site(grant)
        if supported:
            self.site.features["photoMealTask"] = "explicit/1"
        with self.db:
            self.cfg = auto.bind(self.db, grant, self.site.policy)
        self.assertFalse(self.view()["canSync"])
        self.cycle()

    def cycle(self, transport=None):
        return auto.Cycle(self.store, self.cfg, transport or self.transport).run()

    def transport(self, request):
        response = self.site(request)
        if request.get("args", {}).get("completeMenu") and response["status"] == "ok":
            self.site.records()["records"]["menu", "breakfast"]["status"] = "done"
            response["menuCompleted"] = True
        return response

    def test_no_capability_and_local_only_reveal_no_menu_status(self):
        self.connect(False)
        self.assertFalse(self.view()["canSync"])
        self.save(self.packet())
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual(self.site.records()["records"]["menu", "breakfast"]["status"], "planned")
        self.assertEqual(self.status(), "done")
        self.assertFalse(self.site.sent)

    def test_single_grant_lost_reply_restart_and_private_move(self):
        self.connect()
        self.assertTrue(self.view()["canSync"])
        packet = dict(self.packet(), syncPhotoMeal=True)
        self.save(packet)
        def drop(request):
            reply = self.transport(request)
            if request.get("args", {}).get("completeMenu"):
                raise auto.LinkError("offline")
            return reply
        with self.assertRaises(auto.LinkError):
            self.cycle(drop)
        self.store = Store(self.store.path)
        self.assertEqual(self.cycle()["outgoing"], 1)
        first, retry = self.site.sent
        self.assertEqual(first, retry)
        self.assertTrue(first["completeMenu"])
        self.assertNotIn(packet["planToken"], repr(first))
        self.assertEqual(self.site.records()["version"], 2)
        self.assertEqual(len(self.site.saved), 1)
        meal, = self.rows()
        self.ordinary("PUT", meal["id"], revision=meal["revision"], **dict(
            meal_changes._snapshot(meal), name="晚餐", journalVersion=diary_guard.journal_version(self.db, 2)))
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual(self.site.records()["version"], 2)
        self.assertEqual(self.status(), "planned")
        self.assertEqual(self.site.records()["records"]["menu", "breakfast"]["status"], "done")

    def test_remote_changed_plan_prevents_sending(self):
        self.connect()
        self.save(dict(self.packet(), syncPhotoMeal=True))
        self.site.change("menu", "breakfast", dict(status="planned", start="09:30",
                                                  items=[dict(foodId=1,grams=65)]))
        self.cycle()
        self.assertEqual(self.status(), "done")
        self.assertFalse(self.site.sent)
        self.assertEqual(self.site.records()["records"]["menu", "breakfast"]["status"], "planned")

    def test_saved_analysis_is_local_only_and_does_not_book_a_pending_meal(self):
        data = dict(self.data, previewId=self.view()["previewId"], confirm=True, requestId=uuid4().hex,
                    journalVersion=diary_guard.journal_version(self.db, 2))
        with self.db:
            result = meal_photo_review.keep(self.store, self.db, 2, data)
            self.assertEqual(result, meal_photo_review.keep(self.store, self.db, 2, data))
        self.assertEqual(self.status(), "planned")
        self.assertEqual(self.rows(), [])
        reviews = diary_reviews.dispatch(self.store, self.db, 2, "reviews", {"date": TODAY})
        kept, = reviews["items"]
        self.assertEqual(kept["state"], "仅分析")
        self.assertEqual(kept["source"], "local")
        self.assertEqual(kept["linked"], [])
        self.assertEqual(kept["totals"], self.view()["totals"])
        self.assertFalse(kept["recordIds"])
        with self.assertRaises(ValueError):
            meal_photo_review.keep(self.store, self.db, 1, data)
        with self.assertRaises(ValueError):
            meal_photo_review.keep(self.store, self.db, 2, dict(data, image="不接收"))
        with self.db:
            diary_reviews.dispatch(self.store,self.db,2,"review-delete",dict(
                source="local", date=TODAY, revision=reviews["revision"], id=kept["id"]))
        with self.assertRaises(ValueError):
            meal_photo_review.keep(self.store,self.db,2,data)

    def test_served_fraction_scale_once_and_weighed_grams_win(self):
        eggs = dict(dish("鸡蛋",50), locked=True, portionBasis="weighed")
        rice = dict(dish("米饭",300), eatenPercent=50, portionBasis="user")
        self.data["photoEstimate"] = dict(dishes=[eggs,rice])
        v = self.view()
        self.assertEqual(v["totalGrams"], 200)
        self.assertEqual(v["dishes"][1]["grams"],150)
        self.data["photoEstimate"]["netGrams"]=210
        self.assertEqual([d["grams"] for d in self.view()["dishes"]],[50,160])
        self.data["photoEstimate"]["netGrams"]=200
        self.data["photoEstimate"]["dishes"].append(dish("西红柿",60))
        self.assertEqual([d["grams"] for d in self.view()["dishes"]],[50,107.14,42.86])
        for bad in (dict(eggs,eatenPercent=50),dict(eggs,locked=False),dict(rice,eatenPercent=0),
                    dict(rice,eatenPercent=101),dict(rice,eatenPercent=True),dict(rice,portionBasis="note")):
            self.data["photoEstimate"] = dict(dishes=[bad])
            with self.assertRaises(ValueError):
                self.view()
