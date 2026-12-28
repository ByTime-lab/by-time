"""Synthetic profiles only. Journal is the in-process disposable diary fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
from functools import partial
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import diary_auto as auto, diary_guard, meal_changes as changes, meal_plans, mealmedia
from backend.store import DISH_REFERENCES, Store
from backend import meal_preview, journal, coach, next_meal, nutrition_totals
from server import Handler, LocalHTTPServer
from test_diary_auto import EARLIER, Journal, ORIGIN, TODAY


RICE = dict(date=TODAY, name="午餐", dishes=[dict(name="米饭", items=[dict(foodId=1, grams=150)])])
PHOTO = dict(name="合成餐", portionGrams=240, amountSource="photo", weightBasis="estimate",
             ingredients=[dict(name="米饭", ratio=50, foodId=1), dict(name="待补", ratio=50)])


def request(**payload):
    return {"requestId":str(uuid4()), **payload}


class MealChanges(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.folder / "meals.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def write(self, method, rec=None, data=None, uid=2):
        with self.db:
            if isinstance(data, dict) and diary_guard.stamp(self.db, uid):
                data = dict(data, journalVersion=diary_guard.journal_version(self.db, uid))
            return changes.change(self.store, self.db, uid, method, rec, data or {})

    def rows(self):
        return self.store.records(self.db, 2, "meals")

    def add(self, **fields):
        return self.write("POST", data=request(**{**RICE, **fields}))

    def edit(self, row, **fields):
        return self.write("PUT", row["id"], request(revision=row["revision"], **{**RICE, **fields}))

    def remove(self, row):
        return self.write("DELETE", row["id"], request(revision=row["revision"]))

    def undo(self, result, **fields):
        return self.write("UNDO", data=request(**{"confirm":True, "undo":result["undo"], **fields}))

    def mark(self, *days):
        with self.db:
            self.db.executemany("INSERT INTO meal_days VALUES(2,?)", [(d,) for d in days])

    def complete(self):
        return {r[0] for r in self.db.execute("SELECT date FROM meal_days WHERE user_id=2")}

    def test_all_operations_replay_and_restart_without_repeating_or_archiving(self):
        def twice(method, rec, data):
            result = self.write(method, rec, data)
            self.store = Store(self.store.path)
            replay = self.write(method, rec, data)
            self.assertEqual(replay, dict(ok=True, replayed=True, id=result["id"], revision=result["revision"]))
            return result
        create = request(**dict(RICE, name="仅限合成测试的标记"))
        first = twice("POST", None, create)
        changed = twice("PUT", first["id"], request(revision=first["revision"], **RICE))
        deleted = twice("DELETE", first["id"], request(revision=changed["revision"]))
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.write("POST", None, create), dict(ok=True, replayed=True, changed=True))
        self.assertEqual(self.rows(), [])
        restored = twice("UNDO", None, request(confirm=True, undo=deleted["undo"]))
        self.assertNotIn("id", self.write("POST", None, create))
        self.assertEqual(self.rows()[0]["revision"], restored["revision"])
        self.assertNotEqual(changed["revision"], restored["revision"])
        with self.assertRaises(changes.StaleMeal):
            self.undo(deleted)
        with self.assertRaises(changes.StaleMeal):
            self.write("POST", None, dict(create, name="内容已变"))
        values = str([tuple(r) for r in self.db.execute("SELECT * FROM meal_requests")])
        for value in (create["name"], create["requestId"], "午餐", "米饭"):
            self.assertNotIn(value, values)

    def test_two_connections_and_request_retry_have_exactly_one_effect(self):
        first = self.add()
        def concurrent(requests):
            ready = Barrier(2)
            def send(payload):
                with closing(self.store.connect()) as con, con:
                    ready.wait(timeout=5)
                    try:
                        return changes.change(self.store, con, 2, "PUT", first["id"], payload)
                    except changes.StaleMeal:
                        return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(send, requests))
        same = request(**RICE, revision=first["revision"])
        replies = concurrent([same, same])
        self.assertEqual(sum(bool(r.get("replayed")) for r in replies), 1)
        self.assertEqual(replies[0]["revision"], replies[1]["revision"])
        commands = [request(**dict(RICE, name=name), revision=replies[0]["revision"]) for name in ("晚餐","加餐")]
        self.assertEqual(len([r for r in concurrent(commands) if r]), 1)
        self.assertEqual(len(self.rows()), 1)

    def test_same_visible_values_and_recycled_ids_reject_stale_windows(self):
        first = self.add()
        edited = self.edit(first)
        self.assertNotEqual(first["revision"], edited["revision"])
        self.remove(edited)
        new = self.add()
        self.assertEqual(first["id"], new["id"])
        for stale in (first, edited):
            for fn in (self.edit, self.remove):
                with self.assertRaises(changes.StaleMeal):
                    fn(stale)
        with self.assertRaises(changes.StaleMeal):
            self.write("DELETE", new["id"])
        with self.assertRaises(changes.StaleMeal):
            self.write("DELETE", new["id"], request(revision=new["revision"]), uid=1)
        self.assertEqual(self.rows()[0]["revision"], new["revision"])

    def test_legacy_clients_can_edit_local_rows_but_not_recycled_or_managed_ids(self):
        first = self.write("POST", data=RICE)
        self.write("PUT", first["id"], RICE)
        self.write("DELETE", first["id"])
        second = self.write("POST", data=RICE)
        self.assertEqual(first["id"], second["id"])
        with self.assertRaises(changes.StaleMeal):
            self.write("PUT", first["id"], RICE)

    def test_child_change_invalidates_previous_revision(self):
        first = self.add()
        with self.db:
            self.db.execute("UPDATE meal_items SET grams=210 WHERE meal_id=?", (first["id"],))
        with self.assertRaises(changes.StaleMeal):
            self.remove(first)
        self.assertEqual(self.rows()[0]["items"][0]["grams"], 210)

    def test_closed_days_and_original_date_restored_unless_changed(self):
        first = self.add(date=EARLIER)
        self.add(name="晚餐")
        self.mark(EARLIER, TODAY)
        moved = self.edit(first)
        self.assertEqual(self.complete(), set())
        self.store = Store(self.store.path)
        undo = self.undo(moved)
        self.assertEqual(self.complete(), {EARLIER, TODAY})
        self.assertEqual(self.rows()[0]["date"], EARLIER)
        removed = self.remove(undo)
        self.assertEqual(self.complete(), {TODAY})
        self.undo(removed)
        self.assertEqual(self.complete(), {EARLIER, TODAY})

    def test_undo_refuses_marker_aba_or_a_new_meal_even_if_deleted(self):
        first = self.add()
        edited = self.edit(first)
        self.mark(TODAY)
        with self.db:
            self.db.execute("DELETE FROM meal_days WHERE user_id=2 AND date=?", (TODAY,))
        with self.assertRaises(changes.StaleMeal):
            self.undo(edited)
        removed = self.remove(edited)
        self.remove(self.add())
        with self.assertRaises(changes.StaleMeal):
            self.undo(removed)
        self.assertEqual(self.rows(), [])

    def test_undo_rejects_expired_changed_unconfirmed_or_other_user(self):
        changed = self.remove(self.add())
        tampered = deepcopy(changed)
        tampered["undo"]["meal"]["name"] = "替换内容"
        with self.assertRaises(changes.StaleMeal):
            self.undo(tampered)
        with self.assertRaises(ValueError):
            self.undo(changed, confirm=1)
        with self.assertRaises(changes.StaleMeal):
            self.write("UNDO", data=request(confirm=True, undo=changed["undo"]), uid=1)
        for offset in (301,-1):
            with patch.object(changes, "time", return_value=changed["undo"]["at"]+offset):
                with self.assertRaises(changes.StaleMeal):
                    self.undo(changed)
        self.assertEqual(self.rows(), [])
        self.undo(changed)

    def test_media_is_never_carried_in_or_restored_from_undo(self):
        image = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00IHDRsynthetic-test-only"
        with self.db:
            mealmedia.set_consent(self.db, 2, True)
            photo = mealmedia.save(self.db, 2, TODAY, "image/png", image)
        meal = self.add(dishes=[PHOTO])
        before = self.rows()[0]
        moved = self.edit(meal, date=EARLIER, dishes=[PHOTO])
        self.assertEqual(mealmedia.list_images(self.db, 2), [dict(id=photo, date=TODAY)])
        deleted = self.remove(self.undo(moved))
        self.assertEqual(mealmedia.list_images(self.db, 2), [dict(id=photo, date=TODAY)])
        self.assertNotIn("synthetic-test-only", json.dumps(deleted))
        with self.db:
            self.db.execute("DELETE FROM meal_photos WHERE id=? AND user_id=2", (photo,))
        self.undo(deleted)
        self.assertEqual(mealmedia.list_images(self.db, 2), [])
        self.assertEqual(self.rows()[0]["dishes"], before["dishes"])

    def test_protected_photo_cannot_be_laundered_through_an_edit_or_undo(self):
        photo = self.add(dishes=[PHOTO, RICE["dishes"][0]])
        with self.assertRaisesRegex(ValueError, "照片估算"), self.db:
            self.store.write(self.db, 2, "meals", "PUT", photo["id"], RICE)
        with self.assertRaisesRegex(ValueError, "照片估算"):
            self.edit(photo, dishes=[dict(PHOTO, name="替换"), dict(name=PHOTO["name"])])
        changed = self.edit(photo, dishes=[dict(PHOTO, portionGrams=220)])
        removed = self.remove(changed)
        forged = deepcopy(removed)
        forged["undo"]["meal"]["dishes"][0].pop("amountSource")
        with self.assertRaises(changes.StaleMeal):
            self.undo(forged)
        self.undo(removed)
        self.assertEqual(self.rows()[0]["dishes"][0]["amountSource"], "photo")

    def test_protected_label_remains_an_estimate_after_restore(self):
        label = dict(dishes=[{"name":"合成","portionGrams":240}], labelSource="照片估算", labelValues=dict(kcal=450))
        first = self.add(**label)
        with self.assertRaisesRegex(ValueError, "照片估算"):
            self.edit(first, **dict(label, labelSource="实测"))
        with self.assertRaisesRegex(ValueError, "照片估算"):
            self.edit(first)
        changed = self.edit(first, **dict(label, labelValues=dict(kcal=402)))
        self.undo(changed)
        restored = self.rows()[0]
        self.assertEqual(restored["labelSource"], "照片估算")
        self.assertEqual(restored["labelValues"], label["labelValues"])
        self.assertFalse(restored["totalsKnown"])

    def test_batch_reference_and_legacy_food_restore_the_same_totals(self):
        key, ref = next(iter(DISH_REFERENCES.items()))
        dishes = [dict(name=ref["name"], referenceDishId=key, portionGrams=125),
                  dict(name="分餐", items=[dict(foodId=2,grams=600)], yieldGrams=500, portionGrams=125)]
        self.add(dishes=dishes)
        self.write("POST", data=request(date=TODAY, name="加餐", items=[dict(foodId=1,grams=124)]))
        for row in self.rows():
            self.undo(self.edit(row))
            after = next(item for item in self.rows() if item["id"] == row["id"])
            self.assertEqual({**row, "revision":after["revision"]}, after)

    def test_plan_keeps_original_completion_across_edit_and_delete_undo(self):
        data = dict(date=TODAY, key="lunch", confirm=True)
        with self.db:
            meal_plans.change(self.store, self.db, 2, dict(data, action="add", items=[dict(foodId=1, grams=200)]))
            token = meal_plans.display(self.db, 2)[0]["token"]
            meal_plans.change(self.store, self.db, 2, dict(data, action="eat", token=token))
        row = self.rows()[0]
        edited = self.edit(row, name="晚餐")
        self.assertTrue(meal_plans.display(self.db, 2))
        self.undo(edited)
        self.assertFalse(meal_plans.display(self.db, 2))
        deleted = self.remove(self.rows()[0])
        self.assertTrue(meal_plans.display(self.db, 2))
        self.undo(deleted)
        self.assertFalse(meal_plans.display(self.db, 2))

    def test_future_meals_rejected_with_safe_legacy_correction_and_future_plans(self):
        future = (date.today()+timedelta(days=2)).isoformat()
        with self.assertRaisesRegex(ValueError, "未来"):
            self.add(date=future)
        meal = self.add()
        with self.assertRaisesRegex(ValueError, "未来"):
            self.edit(meal, date=future)
        with self.db:
            self.db.execute("UPDATE meals SET date=? WHERE user_id=2", (future,))
            meal_plans.change(self.store, self.db, 2, dict(action="add", key="lunch", date=future, confirm=True,
                                                           items=[dict(foodId=1, grams=200)]))
        self.assertTrue(self.edit(self.rows()[0])["undoUnavailable"])
        with self.db:
            self.db.execute("UPDATE meals SET date=? WHERE user_id=2", (future,))
        self.assertTrue(self.remove(self.rows()[0])["undoUnavailable"])
        self.assertEqual(meal_plans.display(self.db, 2)[0]["date"], future)

    def test_malformed_label_and_ambiguous_dish_are_rejected_by_both_entry_points(self):
        for bad in (dict(labelSource="照片估算",labelValues=None),
                    dict(labelSource="照片估算"),
                    dict(dishes=[dict(RICE["dishes"][0],ingredients=[])])):
            with self.subTest(keys=list(bad)):
                with self.assertRaises(ValueError):
                    self.add(**bad)
                with self.assertRaises(ValueError),self.db:
                    self.store.write(self.db,2,"meals","POST",None,{**RICE,**bad})
                self.assertFalse(self.rows())

    def test_malformed_and_media_fields_do_not_persist(self):
        for fields in (dict(requestId=" "), dict(requestId=None), dict(revision="stale"),
                       dict(image="synthetic"), dict(dishes=[dict(name="合成", video="synthetic")]),
                       dict(dishes=[dict(name="合成", items=[dict(foodId=1, grams=20, raw="synthetic")])])):
            with self.subTest(keys=tuple(fields)), self.assertRaises(ValueError):
                self.add(**fields)
        self.assertFalse(self.rows())
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_requests").fetchone())

    def bind(self):
        grant = auto.new_grant(ORIGIN, EARLIER, ["meals"])
        self.remote = Journal(grant)
        with self.db:
            self.config = auto.bind(self.db, grant, self.remote.policy)
        self.cycle()

    def cycle(self, transport=None):
        return auto.Cycle(self.store, self.config, transport or self.remote).run()

    def test_local_undo_before_sync_keeps_stable_identity_and_remote_edits_win(self):
        first = self.add()
        self.bind()
        remote = self.remote.records()["records"]
        (kind, key), = remote
        with self.assertRaisesRegex(changes.StaleMeal, "跨日"):
            self.edit(first, date=EARLIER)
        before = changes._identity(self.db, 2, first["id"])
        deleted = self.remove(first)
        self.assertNotIn(before, json.dumps(deleted))
        self.undo(deleted)
        self.assertEqual(changes._identity(self.db, 2, first["id"]), before)
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual(len(remote), 1)
        deleted = self.remove(self.rows()[0])
        self.remote.change(kind, key, dict(remote[kind,key], slot="晚餐"))
        self.undo(deleted)
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual([r["name"] for r in self.rows()], ["晚餐"])
        self.assertEqual(len(remote), 1)

    def test_lost_or_confirmed_diary_deletion_cannot_be_undone_as_new_entry(self):
        meal = self.add()
        self.bind()
        removed = self.remove(meal)
        def lost(q):
            reply = self.remote(q)
            if q["action"] == "upload":
                raise auto.LinkError("offline")
            return reply
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.assertTrue(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        with self.assertRaises(changes.StaleMeal):
            self.undo(removed)
        self.cycle()
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        with self.assertRaises(changes.StaleMeal):
            self.undo(removed)
        self.assertFalse(self.rows())
        self.assertFalse(self.remote.records()["records"])

    def test_day_preview_matches_replacement_receipt_and_stale_day_is_rejected(self):
        row = self.add()
        before = self.db.total_changes
        draft = {**RICE, "dishes":[{"name":"米饭","items":[{"foodId":1,"grams":127}]}]}
        data = {**draft, "editId":row["id"], "revision":row["revision"]}
        view = meal_preview.for_day(self.store, self.db, 2, data)["dayPreview"]
        self.assertEqual(view["before"]["known"]["kcal"],174)
        self.assertEqual(view["after"]["known"]["kcal"],147.32)
        self.assertEqual(self.db.total_changes,before)
        with self.assertRaises(changes.StaleMeal):
            meal_preview.for_day(self.store,self.db,1,data)
        payload = request(**draft,revision=row["revision"],dayRevision=view["revision"])
        query = {"requestId":payload["requestId"]}
        self.assertEqual(changes.check_receipt(self.db,2,query),{"ok":False})
        saved = self.write("PUT",row["id"],payload)
        self.assertEqual(changes.check_receipt(self.db,2,query)["revision"],saved["revision"])
        self.assertEqual(changes.check_receipt(self.db,1,query),{"ok":False})
        self.assertEqual(view["after"]["known"],self.store.state(self.db,2,TODAY)["summary"]["known"])
        preview = meal_preview.for_day(self.store,self.db,2,{**draft,"editId":row["id"],
                                                               "revision":saved["revision"]})["dayPreview"]
        self.add(name="加餐")
        with self.assertRaises(changes.StaleMeal):
            self.edit(saved,dayRevision=preview["revision"])
        self.assertTrue(self.write("PUT",row["id"],payload)["replayed"])
        self.remove(saved)
        self.assertTrue(changes.check_receipt(self.db,2,query)["changed"])
        self.assertEqual(len(self.rows()),1)
        for invalid in ("",True,[],{},0,2**99):
            with self.assertRaises(ValueError):
                meal_preview.for_day(self.store,self.db,2,{**data,"editId":invalid})

    def test_missing_label_values_partial_dishes_and_measured_zero_are_distinct(self):
        self.add(dishes=[{"name":"合成标签","items":[]}],labelValues={"kcal":0,"fat":0},labelSource="实测")
        self.mark(TODAY)
        daily = journal.energy_days(self.db,2,self.rows(),TODAY,7)
        self.assertIsNone(daily[-2]["known"]["kcal"])
        self.assertEqual(daily[-1]["known"],dict(kcal=0,protein=None,carbs=None,fat=0))
        self.assertFalse(daily[-1]["completeByNutrient"]["protein"])
        self.assertTrue(daily[-1]["completeByNutrient"]["kcal"])
        self.assertEqual(coach.weekly(self.store.state(self.db,2,TODAY))["averageKcal"],0)
        advice=next_meal.recommend(self.db,2,TODAY,self.rows())
        self.assertEqual(advice["intake"]["amountSources"]["weighed"]["kcal"],0)
        self.assertIsNone(advice["remaining"]["protein"])
        self.add(dishes=[PHOTO])
        state = self.store.state(self.db,2,TODAY)
        self.assertTrue(state["energyDay"]["estimated"])
        self.assertEqual(state["energyDay"]["known"],state["summary"]["known"])
        self.assertFalse(state["energyDay"]["completeByNutrient"]["kcal"])
        self.assertGreater(state["energyDay"]["known"]["kcal"],0)
        self.assertIsNone(coach.weekly(state)["averageKcal"])
        self.assertFalse(next_meal.recommend(self.db,2,TODAY,self.rows())["suggestions"])

    def test_overshoot_is_visible_in_advice_and_all_trends(self):
        self.add(dishes=[{"name":"合成标签","items":[]}],
                 labelValues={"kcal":3560.25,"fat":158,"protein":164,"carbs":460},labelSource="估算")
        self.mark(TODAY)
        rows=self.rows()
        advice=next_meal.recommend(self.db,2,TODAY,rows)
        self.assertEqual(advice["status"],"completed")
        self.assertLess(advice["remaining"]["kcal"],0)
        for span in (1,7,28):
            d=journal.energy_days(self.db,2,rows,TODAY,span)[-1]
            self.assertEqual(d["remaining"],advice["remaining"])
            self.assertEqual(d["status"],"above")
            self.assertEqual(d["known"]["kcal"],3560.25)
        self.assertEqual(nutrition_totals.balance({"fat":10},{"fat":12})["fat"],-2)

    def test_http_conflict_codes_and_confirmation(self):
        handler = partial(Handler, store=self.store, cache_dir=self.folder)
        server = self.enterContext(LocalHTTPServer(("127.0.0.1", 0), handler))
        server.daemon_threads = False
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval":.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        def call(method, path, data=None, status=200):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as conn:
                conn.request(method, "/api/meals"+path+"?mode=personal", json.dumps(data).encode() if data else None,
                             {"Content-Type":"application/json"})
                reply = conn.getresponse()
                self.assertEqual(reply.status, status)
                return json.loads(reply.read())
        first = call("POST", "", request(**RICE))
        path = "/" + str(first["id"])
        meal = call("GET", "")["items"][0]
        self.assertEqual(meal["revision"], first["revision"])
        data = request(revision=first["revision"], **dict(RICE, name="早饭"))
        changed = call("PUT", path, data)
        self.assertTrue(call("PUT", path, data)["replayed"])
        call("PUT", path, dict(data, requestId=str(uuid4())), 409)
        call("DELETE", path, request(revision=first["revision"]), 409)
        call("POST", "/undo", request(undo=changed["undo"]), 400)
        restored = call("POST", "/undo", request(undo=changed["undo"], confirm=True))
        deleted = call("DELETE", path, request(revision=restored["revision"]))
        self.assertTrue(deleted["undo"])
        call("DELETE", path, request(revision=restored["revision"]), 409)
