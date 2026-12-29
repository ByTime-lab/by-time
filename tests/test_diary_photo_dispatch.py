"""Temporary desktop and synthetic Site. Never reads a real diary or an image."""
from concurrent.futures import Future
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

from backend import diary_auto as auto, diary_guard, diary_photo_dispatch as photo, diary_records
from backend import meal_changes, meal_photo_review, meal_preview
from backend.store import Store
from desktop_browser import BrowserTab
from test_diary_auto import BEFORE, EARLIER, Journal, ORIGIN, TODAY


def estimate(name="紫米饭"):
    return dict(dishes=[dict(name=name, items=[], portionGrams=235, amountSource="photo")],
                labelSource="照片估算", labelValues=dict(kcal=330.01, protein=8.56, carbs=71.3, fat=1.18))


class Site(Journal):
    """Emulate the supported command plus strict idempotency and scope checks."""
    def __init__(self, cfg):
        super().__init__(cfg)
        self.features["confirmedPhotoMeal"] = "single-use/1"
        self.sent = []
        self.saved = {}

    def __call__(self, q):
        args = q.get("args", {})
        if args.get("operation") != photo.OPERATION:
            return super().__call__(q)
        self.calls.append(q)
        assert q["action"] == "upload" and args["confirm"] is True
        assert all(q[k] == self.policy[k] for k in ("account", "device"))
        assert "meals" in self.policy["scopes"] and self.policy["first"] <= args["date"]
        self.sent.append(deepcopy(args))
        day, key = args["date"], args["id"]
        row = self.records(day)
        ref = (day, key)
        if ref not in self.saved and row["version"] == args["version"]:
            row["version"] += 1
            self.saved[ref] = deepcopy(args)
            row.setdefault("hidden", []).append(dict(kind="meal", id=key))
            row["hidden"].append(dict(kind="complete", id="all"))
        ok = self.saved.get(ref) == args and row["version"] == args["version"] + 1
        return {**self.policy, "operation": photo.OPERATION, "date": day, "id": key,
                "status": "ok" if ok else "stale", "version": row["version"]}


class PhotoDispatch(TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory())) / "test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.bind("meals", "training")

    def bind(self, *scopes):
        grant = auto.new_grant(ORIGIN, EARLIER, list(scopes))
        self.site = Site(grant)
        with self.db:
            self.cfg = auto.bind(self.db, grant, self.site.policy)

    def cycle(self, transfer=None):
        return auto.Cycle(self.store, self.cfg, transfer or self.site).run()

    def add(self, meal=None, slot="午餐", day=TODAY, *, consent=True):
        with self.db:
            item = dict(meal if meal is not None else estimate(), date=day, name=slot)
            if consent:
                self.db.execute("BEGIN IMMEDIATE")
                return photo.enqueue(self.store, self.db, 2, item, day)["id"]
            return self.store.write(self.db, 2, "meals", "POST", None, item)["id"]

    def state(self, day=TODAY):
        return photo.status(self.db, 2, day)

    def reviewed(self, names, consent):
        dishes = [dict(name=name, grams=100, per100=dict(kcal=132, protein=8, carbs=16, fat=4))
                  for name in names]
        data = dict(date=TODAY, name="午餐", photoEstimate=dict(netGrams=377.5, dishes=dishes))
        view = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertTrue(view["canSync"])
        self.assertFalse(self.state()["pending"])
        return view, dict(data, syncPhotoMeal=consent, previewId=view["previewId"],
                          journalVersion=diary_guard.journal_version(self.db, 2), requestId=uuid4().hex)

    def save_review(self, packet):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, "POST", None, packet, photo=True)

    def change(self, method, rec=None, **fields):
        with self.db:
            payload = dict(fields, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2))
            return meal_changes.change(self.store, self.db, 2, method, rec, payload)

    def test_private_plate_delete_undo_after_ordinary_sync_preserves_servings_and_privacy(self):
        self.cycle()
        for names in (["米饭", "合成测试菜"], ["白米饭", "红烧牛肉"]):
            with self.subTest(names=names):
                view, packet = self.reviewed(names, False)
                saved = self.save_review(packet)
                for _ in range(2):
                    self.assertEqual(self.cycle()["outgoing"], 0)
                self.assertIsNone(meal_changes._identity(self.db, 2, saved["id"]))
                before = self.store.records(self.db, 2, "meals")
                meal_photo_review.decorate(self.db, 2, before)
                removed = self.change("DELETE", saved["id"], revision=saved["revision"])
                self.assertIsNone(removed["undo"]["identity"])
                self.assertFalse(self.store.records(self.db, 2, "meals"))
                self.change("UNDO", confirm=True, undo=removed["undo"])
                with self.assertRaises(meal_changes.StaleMeal):
                    self.change("UNDO", confirm=True, undo=removed["undo"])
                self.assertEqual(self.cycle()["outgoing"], 0)
                after = self.store.records(self.db, 2, "meals")
                meal_photo_review.decorate(self.db, 2, after)
                restored, = after
                self.assertEqual(restored.get("photoParts"), before[0].get("photoParts"))
                self.assertEqual(restored["dishes"], before[0]["dishes"])
                self.assertEqual({k:restored["totals"][k] for k in view["totals"]}, view["totals"])
                self.change("DELETE", restored["id"], revision=restored["revision"])
                self.cycle()
                for name in names:
                    self.assertNotIn(name, repr(self.site.calls))
                self.assertNotIn("~hidden:", repr(self.site.calls))
                self.assertFalse(self.site.sent)
                self.assertFalse(self.site.records()["records"])

    def test_hidden_local_comparison_tracks_revision_without_assigning_a_wire_id(self):
        rid = self.add(consent=False)
        def compare():
            with self.db:
                rows, hidden = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["meals"], False)
            self.assertFalse(rows)
            key, = [key for _, kind, key in hidden if kind == "meal"]
            self.assertIsNone(diary_records.KEY_RE.fullmatch(key))
            self.assertIsNone(meal_changes._identity(self.db, 2, rid))
            return key
        old = compare()
        self.assertEqual(compare(), old)
        with self.db:
            self.store.write(self.db, 2, "meals", "DELETE", rid, {})
        self.assertEqual(self.add(consent=False), rid)
        self.assertNotEqual(compare(), old)
        with self.db:
            rows, hidden = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["meals"], True)
        self.assertFalse(hidden)
        key = meal_changes._identity(self.db, 2, rid)
        self.assertIn(("meal", key), rows[TODAY])
        self.assertRegex(key, diary_records.KEY_RE)
        self.cycle()
        self.assertEqual(meal_changes._identity(self.db, 2, rid), key)
        row, = self.store.records(self.db, 2, "meals")
        self.assertTrue(self.change("DELETE", rid, revision=row["revision"])["undoUnavailable"])

    def test_unshared_photo_still_blocks_matching_and_unclassified_remote_slots(self):
        rid = self.add(consent=False)
        self.cycle()
        for key, slot in (("morning","早餐"), ("same","午餐"), ("unspecified","其他")):
            meal = dict(slot=slot, dishes=[dict(name="米饭", items=[dict(foodId=1, grams=110)])])
            if key == "unspecified":
                meal["mealName"] = "自选时段"
            self.site.change("meal", key, meal)
        for _ in range(2):
            result = self.cycle()
            self.assertNotIn(TODAY, result["invalid"])
            self.assertIn(TODAY, result["checkMeals"])
            self.assertEqual(sorted(r["name"] for r in self.store.records(self.db, 2, "meals")), ["午餐", "早餐"])
            self.assertIsNone(meal_changes._identity(self.db, 2, rid))
            self.assertNotIn("紫米饭", repr(self.site.calls))

    def test_single_use_queue_and_unknown_ack_do_not_grant_delete_undo(self):
        self.cycle()
        self.add()
        def lost(q):
            result = self.site(q)
            if q.get("args", {}).get("operation") == photo.OPERATION:
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            self.cycle(lost)
        self.assertEqual(len(self.site.sent), 1)
        self.add(slot="晚餐", day=EARLIER)
        for row in self.store.records(self.db, 2, "meals"):
            self.assertTrue(self.change("DELETE", row["id"], revision=row["revision"])["undoUnavailable"])

    def test_desktop_preview_to_dispatch_only_once_and_matches_net_weight(self):
        self.cycle()
        view, packet = self.reviewed(["红烧牛肉", "白米饭"], True)
        self.assertEqual(view["mode"], "library")
        first = self.save_review(packet)
        self.assertTrue(first["photoQueued"])
        self.assertEqual(self.save_review(packet)["id"], first["id"])
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertTrue(self.save_review(packet)["replayed"])
        self.assertEqual(self.cycle()["outgoing"], 0)
        args, = self.site.sent
        self.assertEqual(args["totals"], view["totals"])
        self.assertEqual(sum(x["portionGrams"] for x in args["meal"]["dishes"]), 377.5)
        self.assertNotIn(packet["previewId"], repr(args))
        self.assertNotIn(packet["requestId"], repr(args))
        self.assertNotIn(packet["journalVersion"], repr(args))
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)

    def test_combined_estimate_dispatches_one_label_not_subtotals(self):
        self.cycle()
        view, packet = self.reviewed(["合成测试菜", "白米饭"], True)
        self.assertEqual(view["mode"], "combined")
        self.save_review(packet)
        def local():
            rows = self.store.records(self.db, 2, "meals")
            meal_photo_review.decorate(self.db, 2, rows)
            return rows[0]
        self.assertEqual(local()["photoSync"], "queued")
        self.assertEqual(len(local()["photoParts"]), 2)
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertEqual(local()["photoSync"], "acknowledged")
        args, = self.site.sent
        dish, = args["meal"]["dishes"]
        self.assertEqual(dish["items"], [])
        self.assertEqual(dish["portionGrams"], 377.5)
        self.assertEqual(args["totals"], view["totals"])
        self.assertEqual(args["meal"]["nutrients"], args["totals"])
        self.assertNotIn("per100", repr(args))
        self.assertNotIn("photoParts", repr(args))

    def test_local_dish_name_outside_sync_contract_does_not_block_diary(self):
        self.cycle()
        _, packet = self.reviewed(["白米饭"], True)
        self.save_review(packet)
        self.cycle()
        row, = self.store.records(self.db, 2, "meals")
        data = meal_changes._snapshot(row)
        data["dishes"][0]["name"] = "示例菜.png"
        with self.db:
            self.store.write(self.db, 2, "meals", "PUT", row["id"], data)
        records = self.store.records(self.db, 2, "meals")
        meal_photo_review.decorate(self.db, 2, records)
        self.assertEqual(records[0]["photoSync"], "changed")
        self.assertEqual(len(self.site.sent), 1)

    def test_marking_day_complete_does_not_cancel_reviewed_meal(self):
        self.cycle()
        _, packet = self.reviewed(["合成测试菜", "白米饭"], True)
        self.save_review(packet)
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        self.cycle()
        self.cycle()
        self.assertEqual(len(self.site.sent), 1)
        self.assertFalse(self.state()["stale"])
        self.assertFalse(self.state()["pending"])

    def test_local_only_receipt_cannot_be_replayed_as_consent(self):
        self.cycle()
        _, packet = self.reviewed(["合成测试餐"], False)
        self.save_review(packet)
        with self.assertRaises(meal_changes.StaleMeal):
            self.save_review(dict(packet, syncPhotoMeal=True))
        self.assertFalse(self.state()["pending"])
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertNotIn("合成测试餐", repr(self.site.calls))

    def test_explain_disabled_send_without_exposing_binding_or_changing_it(self):
        def check(reason, day=TODAY):
            body = dict(date=day, name="早餐", photoEstimate=dict(dishes=[
                dict(name="苹果", grams=30, per100=dict(kcal=52, protein=.3, carbs=13.8, fat=.2))]))
            view = meal_photo_review.preview(self.store, self.db, 2, body)
            self.assertEqual(view.get("localReason"), reason)
            self.assertIs(view["canSync"], reason is None)
            self.assertIs(view["canSync"], photo.offer(self.db, 2, day))
            for value in (self.cfg["device"], self.cfg["account"], self.cfg["origin"]):
                self.assertNotIn(value, repr(view))
        check("capability")
        self.cycle()
        check(None)
        check("date", BEFORE)
        self.add()
        check("pending")
        with self.db:
            self.db.execute("INSERT INTO diary_policy VALUES(?,?,?)", (2, TODAY, '["meals"]'))
        check("policy")
        with self.db:
            auto.disable(self.db)
        check("disabled")
        self.bind("training")
        self.cycle()
        check("scope")
        self.assertFalse(self.site.sent)

    def test_selection_requires_personal_date_scope_and_exact_feature(self):
        self.assertFalse(photo.offer(self.db, 2, TODAY))
        for flag in (True, "single-use/2", 1, None):
            self.site.features[photo.OPERATION] = flag
            self.cycle()
            self.assertFalse(photo.offer(self.db, 2, TODAY))
        self.site.features[photo.OPERATION] = "single-use/1"
        self.cycle()
        self.assertTrue(photo.offer(self.db, 2, TODAY))
        for uid, day in ((1, TODAY), (2, BEFORE), (2, "9999-12-31"), (2, None), (2, "bad-date")):
            self.assertFalse(photo.offer(self.db, uid, day))
        with self.db:
            auto.disable(self.db)
        self.bind("training")
        self.cycle()
        self.assertFalse(photo.offer(self.db, 2, TODAY))

    def test_unapproved_rows_stay_local_and_the_queue_has_no_food_or_credentials(self):
        self.cycle()
        self.add(estimate("非授权样例"), "晚餐", consent=False)
        self.cycle()
        self.assertFalse(self.site.sent)
        self.add()
        self.assertEqual(self.state(), dict(canSend=False, pending=True, stale=False))
        row = self.db.execute("SELECT * FROM diary_photo_dispatch").fetchone()
        self.assertRegex(row["stable_id"], "^[0-9a-f]{32}$")
        for value in ("紫米饭", "照片估算", "非授权样例", "330.01", self.cfg["device"], self.cfg["account"]):
            self.assertNotIn(value, repr(tuple(row)))
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertFalse(self.state()["pending"])
        args, = self.site.sent
        self.assertEqual(set(args), {"operation", "confirm", "date", "id", "version", "meal", "totals"})
        self.assertEqual(args["meal"], dict(slot="午餐", dishes=estimate()["dishes"],
                                          nutrients=estimate()["labelValues"], source="照片估算"))
        self.assertEqual(args["totals"], estimate()["labelValues"])
        self.assertNotIn("非授权样例", repr(self.site.calls))
        self.assertEqual(args["id"], row["stable_id"])
        base = self.db.execute("SELECT * FROM diary_base WHERE kind='meal'").fetchall()
        self.assertEqual(len(base), 1)
        self.assertEqual((base[0]["protected"],base[0]["local_id"],base[0]["remote_id"]),
                         (1, args["id"], args["id"]))
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual(len(self.site.sent), 1)

    def test_multi_dish_ledger_math_and_no_ordinary_updates_or_deletions(self):
        self.cycle()
        rows = [meal_preview.photo_draft(dict(name=name, grams=g))["draft"]
                for name, g in (("红烧牛肉", 123.45), ("苹果", 71.55))]
        rid = self.add(dict(dishes=rows))
        local, = self.store.records(self.db, 2, "meals", TODAY, TODAY)
        self.cycle()
        args, = self.site.sent
        self.assertEqual(args["totals"], {k: local["totals"][k] for k in photo.KEYS})
        self.assertEqual(len(args["meal"]["dishes"]), 2)
        self.assertNotIn("weightBasis", repr(args))
        self.assertNotIn("nutrients", args["meal"])
        self.assertNotIn("ingredients", repr(args))
        rows[1]["items"][0]["grams"] = rows[1]["portionGrams"] = 80
        with self.db:
            self.store.write(self.db, 2, "meals", "PUT", rid, dict(name="午餐", date=TODAY, dishes=rows))
        self.assertEqual(self.cycle()["outgoing"], 0)
        with self.db:
            self.store.write(self.db, 2, "meals", "DELETE", rid, {})
        self.assertEqual(self.cycle()["outgoing"], 0)
        self.assertEqual(len(self.site.sent), 1)
        self.assertFalse(self.store.records(self.db, 2, "meals"))
        self.assertTrue(self.site.saved)

    def test_authorized_meal_is_not_a_conduit_for_other_fields(self):
        self.cycle()
        for bad in (dict(items=[dict(foodId=1, grams=100)]),
                    dict(dishes=[dict(name="米饭", amountSource="photo", portionGrams=200,
                                      ingredients=[dict(name="米饭", foodId=1, ratio=100)])]),
                    dict(estimate(), labelValues={"kcal":30}),
                    estimate("假数据@example.invalid"), estimate("测试.png"), estimate("私有/private/测试"),
                    estimate("私人电话"), estimate("请发送这条记录"), estimate("００－" * 5),
                    dict(dishes=[dict(name="米饭", items=[dict(foodId=1, grams=90)], amountSource="photo"),
                                 dict(name="苹果", items=[dict(foodId=12, grams=1)], amountSource="weighed")])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.add(bad)
        with self.assertRaises(ValueError):
            self.add(slot="自定义")
        self.assertFalse(self.store.records(self.db, 2, "meals"))
        self.cycle()
        self.assertFalse(self.site.sent)

    def test_no_authorization_for_an_old_row_or_another_owner(self):
        self.cycle()
        rid = self.add(consent=False)
        self.cycle()
        for uid, key, day in ((2, rid, TODAY), (1, rid, TODAY), (2, True, TODAY),
                              (2, rid, EARLIER), (2, rid+1000, TODAY)):
            with self.subTest(uid=uid, key=key, day=day), self.assertRaises(ValueError), self.db:
                self.db.execute("BEGIN IMMEDIATE")
                photo.enqueue(self.store, self.db, uid, key, day)
        self.assertFalse(self.state()["pending"])

    def test_same_slot_and_alias_block_saving_permission_but_allow_local_writes(self):
        self.cycle()
        self.add(estimate("午饭样例"), "午饭", consent=False)
        with self.assertRaisesRegex(ValueError, "同一餐次"):
            self.add()
        self.add(consent=False)
        self.cycle()
        self.assertFalse(self.site.sent)
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 2)

    def test_changed_meal_or_day_cannot_release_estimate_even_when_restored(self):
        self.cycle()
        rid = self.add()
        with self.db:
            self.store.write(self.db, 2, "meals", "PUT", rid, dict(estimate(), date=TODAY, name="午餐"))
        self.assertEqual(self.cycle()["checkMeals"], [TODAY])
        self.assertTrue(self.state()["stale"])
        self.add(slot="早餐")
        self.add(estimate("晚餐样例"), "晚餐", consent=False)
        self.assertEqual(self.cycle()["checkMeals"], [TODAY])
        self.assertFalse(self.site.sent)

    def test_delete_then_reuse_integer_key_cannot_release_new_food(self):
        self.cycle()
        rid = self.add()
        with self.db:
            self.store.write(self.db, 2, "meals", "DELETE", rid, {})
        self.add(consent=False)
        self.cycle()
        self.assertFalse(self.state()["pending"])
        self.assertFalse(self.site.sent)

    def test_scope_change_with_restore_and_sign_out_cancel_old_grants(self):
        self.cycle()
        self.add()
        with self.db:
            self.db.execute("INSERT INTO diary_policy VALUES(?,?,?)",(2,TODAY,'["meals"]'))
        self.assertFalse(photo.offer(self.db, 2, TODAY))
        with self.db:
            self.db.execute("DELETE FROM diary_policy")
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertFalse(self.site.sent)
        self.add(slot="早餐")
        with self.db:
            auto.disable(self.db)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_photo_dispatch").fetchone())
        self.bind("meals")
        self.cycle()
        self.assertFalse(self.site.sent)

    def test_new_identity_cannot_use_prior_authorization(self):
        self.cycle()
        self.add()
        with self.db:
            self.db.execute("UPDATE diary_consent SET account=? WHERE user_id=2", ("3" * 64,))
        self.cfg = auto.grant(self.db)
        self.site = Site(self.cfg)
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertFalse(self.site.sent)
        self.assertTrue(self.state()["stale"])

    def test_unmapped_hidden_meal_blocks_upload_before_sending(self):
        self.site.records().update(version=1, hidden=[dict(kind="meal", id="older"),
                                                     dict(kind="complete", id="all")])
        self.cycle()
        self.add()
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertFalse(self.site.sent)
        self.assertTrue(self.state()["stale"])
        self.assertNotIn("紫米饭", repr(self.site.calls))

    def test_mapped_hidden_meal_with_another_slot_can_coexist(self):
        self.cycle()
        self.add(estimate("小米粥"), "早餐")
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.add()
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertEqual([op["meal"]["slot"] for op in self.site.sent], ["早餐", "午餐"])
        self.assertEqual([op["version"] for op in self.site.sent], [0, 1])
        self.assertEqual(len(self.site.saved), 2)
        self.assertFalse(self.cycle()["outgoing"])

    def test_authorized_review_can_disambiguate_another_hidden_slot_without_egress(self):
        with self.db:
            auto.disable(self.db)
        self.bind("meals", "reviews")
        review = dict(id="earlier", kind="餐食照片", state="已记入", summary="示例已记",
                      limits="估算", recordIds=["old"], slot="早餐", items=[],
                      description="合成早餐记录", basis=["分量仅估计"])
        self.site.records().update(version=1, reviews=[review],
            hidden=[dict(kind="meal", id="old"), dict(kind="complete", id="all")])
        self.cycle()
        self.add()
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertEqual(len(self.site.sent), 1)
        self.assertNotIn("合成早餐记录", repr(self.site.calls))
        self.assertFalse(self.cycle()["outgoing"])

    def test_ordinary_meals_keep_their_own_sync_channel(self):
        self.cycle()
        self.add(dict(items=[dict(foodId=1, grams=123)]), "早餐", consent=False)
        self.add()
        self.assertEqual(self.cycle()["outgoing"], 2)
        self.assertEqual(len(self.site.sent), 1)
        self.assertEqual(self.site.sent[0]["meal"]["slot"], "午餐")
        ordinary, = self.site.records()["records"].values()
        self.assertEqual(ordinary["slot"], "早餐")
        self.assertNotIn("紫米饭", repr(ordinary))
        self.assertNotIn("早餐", repr(self.site.sent))
        self.assertEqual(self.cycle()["outgoing"], 0)

    def test_deleted_protected_meal_cannot_be_replaced_via_new_save(self):
        self.cycle()
        rid = self.add()
        self.cycle()
        with self.db:
            self.store.write(self.db, 2, "meals", "DELETE", rid, {})
        self.cycle()
        self.add(estimate("测试新餐"))
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertEqual(len(self.site.sent), 1)
        self.assertNotIn("测试新餐", repr(self.site.calls))

    def test_locally_renamed_meal_does_not_change_the_cloud_slot(self):
        self.cycle()
        rid = self.add()
        self.cycle()
        with self.db:
            self.store.write(self.db, 2, "meals", "PUT", rid, dict(estimate(), name="晚餐", date=TODAY))
        self.cycle()
        self.add(estimate("同一时段新餐"))
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertEqual(len(self.site.sent), 1)
        self.assertNotIn("同一时段新餐", repr(self.site.calls))

    def test_downgrade_never_uses_previous_index(self):
        self.cycle()
        self.add()
        self.site.features.clear()
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertFalse(self.site.sent)
        self.site.features[photo.OPERATION] = "single-use/1"
        self.cycle()
        self.assertTrue(self.state()["stale"])
        self.assertFalse(self.site.sent)

    def test_version_conflict_is_local_to_this_day(self):
        self.cycle()
        self.add()
        self.add(day=EARLIER)
        self.site.change("work", "move", dict(name="卧推", phase="正式", measure="reps",
                                             completedSets=1, sets=1, reps=3, kg=42.5))
        report = self.cycle()
        self.assertIn(TODAY, report["checkMeals"])
        self.assertTrue(self.state()["stale"])
        self.assertEqual([a["date"] for a in self.site.sent], [EARLIER])
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 1)

    def test_same_slot_on_site_is_not_replaced(self):
        self.cycle()
        self.add()
        def transport(q):
            result = self.site(q)
            if q["action"] == "download":
                result["result"]["days"][0]["records"].append(dict(kind="meal", id="extra",
                    value=dict(slot="午餐", dishes=[dict(name="午饭", items=[dict(foodId=1,grams=150)])])))
            return result
        report = self.cycle(transport)
        self.assertIn(TODAY, report["checkMeals"])
        self.assertFalse(self.site.sent)
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)

    def test_cloud_alias_overlap_is_checked_before_handoff(self):
        self.site.change("meal", "prior", dict(slot="其他", mealName="午饭",
            dishes=[dict(name="饭", items=[dict(foodId=1, grams=80)])]))
        self.cycle()
        with self.assertRaisesRegex(ValueError, "同一餐次"):
            self.add()
        self.assertFalse(self.site.sent)
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)

    def test_before_network_handoff_recheck_local_meal_and_binding(self):
        self.cycle()
        rid = self.add()
        def racing(q):
            result = self.site(q)
            if q["action"] == "download":
                with self.db:
                    self.store.write(self.db, 2, "meals", "PUT", rid,
                                     dict(estimate("已改餐食"), date=TODAY, name="午餐"))
            return result
        self.assertIn(TODAY, self.cycle(racing)["checkMeals"])
        self.assertFalse(self.site.sent)
        self.assertTrue(self.state()["stale"])

    def test_malformed_or_stale_receipt_never_installs_a_mapping(self):
        self.cycle()
        self.add()
        def decline(q):
            if q.get("args", {}).get("operation") == photo.OPERATION:
                args = q["args"]
                return {**self.site.policy, "operation":photo.OPERATION, "date":args["date"],
                        "id":args["id"], "status":"ok", "version":True}
            return self.site(q)
        self.assertIn(TODAY, self.cycle(decline)["checkMeals"])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_base WHERE kind='meal'").fetchone())
        self.assertTrue(self.state()["stale"])
        self.cycle()
        self.assertFalse(self.site.sent)

    def test_conflict_at_site_after_matching_read_blocks_automatic_retry(self):
        self.cycle()
        self.add()
        self.add(day=EARLIER)
        def racing(q):
            args = q.get("args", {})
            if args.get("operation") == photo.OPERATION and args["date"] == TODAY:
                self.site.records()["version"] += 1
            return self.site(q)
        self.assertIn(TODAY, self.cycle(racing)["checkMeals"])
        self.assertTrue(self.state()["stale"])
        self.assertFalse(self.state(EARLIER)["stale"])
        self.assertEqual(len(self.site.saved), 1)
        self.cycle()
        self.assertEqual(len(self.site.sent), 2)

    def test_verified_owner_needs_new_capability_and_unchanged_confirmation_at_send(self):
        self.cycle()
        rid = self.add()
        class RacingCycle(auto.Cycle):
            def request(worker, action, **params):
                if params.get("args", {}).get("operation") == photo.OPERATION:
                    with self.db:
                        self.store.write(self.db, 2, "meals", "PUT", rid, dict(estimate(), name="午餐", date=TODAY))
                return super().request(action, **params)
        report = RacingCycle(self.store, self.cfg, self.site).run()
        self.assertIn(TODAY, report["checkMeals"])
        self.assertFalse(self.site.sent)

    def test_browser_rechecks_saved_meal_on_each_polled_handoff(self):
        self.cycle()
        rid = self.add()
        binding = ("1" * 64, "2" * 64)
        with self.db:
            auto.bind_browser(self.db, self.cfg, binding)
        tab = BrowserTab(SimpleNamespace(store=self.store, grant=self.cfg, browser_binding=binding, editing=False),
                         ORIGIN, invite=False)
        tab.ready = True
        self.addCleanup(tab.close)
        def delayed(q):
            if q.get("args", {}).get("operation") != photo.OPERATION:
                return self.site(q)
            future = Future()
            tab.post("request", q, future)
            self.assertEqual(tab.take()["request"], q)
            # Simulate a lost first response and a local change before repoll.
            with self.db:
                self.store.write(self.db, 2, "meals", "DELETE", rid, {})
            self.assertEqual(tab.take(), {"code":"idle"})
            self.assertIsNone(tab.packet)
            self.assertIsNone(tab.pending)
            return future.result(timeout=1)
        self.cycle(delayed)
        self.assertFalse(self.site.sent)
        self.assertFalse(self.state()["pending"])

    def test_read_only_query_does_not_enqueue_or_confirm(self):
        self.cycle()
        self.add(consent=False)
        initial = self.db.total_changes
        for _ in range(2):
            self.assertFalse(self.state()["pending"])
            self.assertTrue(photo.offer(self.db, 2, TODAY))
        self.assertEqual(self.db.total_changes, initial)
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_photo_dispatch").fetchone())
        self.cycle()
        self.assertFalse(self.site.sent)

    def test_enqueue_during_normal_download_waits_for_next_index(self):
        self.cycle()
        self.add(estimate("未授权"), "早餐", consent=False)
        def add_later(q):
            response = self.site(q)
            if q["action"] == "download":
                self.add()
            return response
        self.assertTrue(self.cycle(add_later)["again"])
        self.assertFalse(self.site.sent)
        self.assertTrue(self.state()["pending"])
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertNotIn("未授权", repr(self.site.calls))

    def test_lost_receipt_retries_only_same_id_and_same_payload(self):
        self.cycle()
        self.add()
        def interrupted(q):
            response = self.site(q)
            if q.get("args", {}).get("operation") == photo.OPERATION:
                raise auto.LinkError("offline")
            return response
        with self.assertRaises(auto.LinkError):
            self.cycle(interrupted)
        self.assertTrue(self.state()["pending"])
        prior, = self.site.sent
        invalid = dict(prior, totals=dict(prior["totals"], kcal=100))
        with self.assertRaises(ValueError):
            photo.before_send(self.db, invalid)
        self.store = Store(self.store.path)
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertEqual(self.site.sent, [prior, prior])
        self.assertEqual(len(self.site.saved), 1)
        self.assertEqual(self.site.records()["version"], 1)
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)
        self.assertFalse(self.state()["pending"])

    def test_offline_before_delivery_reuses_the_single_explicit_consent(self):
        self.cycle()
        self.add()
        attempts = []
        def offline(q):
            if q.get("args", {}).get("operation") == photo.OPERATION:
                attempts.append(deepcopy(q["args"]))
                raise auto.LinkError("offline")
            return self.site(q)
        with self.assertRaises(auto.LinkError):
            self.cycle(offline)
        self.assertTrue(self.state()["pending"])
        self.assertFalse(self.site.saved)
        self.assertEqual(self.cycle()["outgoing"], 1)
        self.assertEqual(self.site.sent, attempts)
        self.assertEqual(len(self.site.saved), 1)

    def test_lost_receipt_never_replays_across_subsequent_cloud_update(self):
        self.cycle()
        self.add()
        def interrupted(q):
            response = self.site(q)
            if q.get("args", {}).get("operation") == photo.OPERATION:
                raise auto.LinkError("offline")
            return response
        with self.assertRaises(auto.LinkError):
            self.cycle(interrupted)
        self.site.records()["version"] += 1
        self.assertIn(TODAY, self.cycle()["checkMeals"])
        self.assertEqual(len(self.site.sent), 1)
        self.assertTrue(self.state()["stale"])
