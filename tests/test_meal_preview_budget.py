"""Use disposable personal diaries and constructed foods, never a model or a photo."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import diary_guard, diary_records, journal, meal_changes, meal_photo_review, meal_plans, meal_preview
from backend.store import Store


TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()


class MealBalancePreview(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "preview.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, YESTERDAY,
                                        dict(kcal=2200, protein=140, carbs=270, fat=70))
        self.plan("dinner", 15, 560)

    def plan(self, key, food, grams):
        with self.db:
            meal_plans.set_plan(self.db, 2, TODAY, key,
                                dict(status="planned", items=[dict(foodId=food, grams=grams)]))

    def rice(self, grams, slot="午餐"):
        return dict(date=TODAY, name=slot, dishes=[
            dict(name="米饭", portionGrams=grams, amountSource="weighed", items=[dict(foodId=1, grams=grams)])])

    def photo(self, slot="晚餐"):
        return dict(date=TODAY, name=slot, photoEstimate=dict(netGrams=330, dishes=[
            dict(name="米饭", grams=150, per100=dict(kcal=132, protein=8, carbs=16, fat=4)),
            dict(name="临时合成菜", grams=180, per100=dict(kcal=130, protein=10, carbs=13, fat=5))]))

    def submit(self, body, row=None, photo=False):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, "PUT" if row else "POST", row, body, photo=photo)

    def preview(self, data, existing=None):
        if existing:
            data = dict(data, editId=existing["id"], revision=existing["revision"])
        changes = self.db.total_changes
        view = meal_preview.for_day(self.store, self.db, 2, data)["dayPreview"]
        self.assertEqual(changes, self.db.total_changes)
        self.compare(view["before"], self.budget(view["date"]))
        return view

    def payload(self, body, view, existing=None):
        fields = {"revision":existing["revision"]} if existing else {}
        return dict(body, **fields, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                    dayRevision=view["revision"], budgetRevision=view["budgetRevision"])

    def save(self, body, existing=None):
        view = self.preview(body, existing)
        saved = self.submit(self.payload(body, view, existing), existing and existing["id"])
        self.compare(view["after"], self.budget(view["date"]))
        return saved

    def budget(self, day=TODAY):
        meals = self.store.records(self.db, 2, "meals")
        return journal.energy_days(self.db, 2, meals, day, 1)[0]["budget"]

    def compare(self, preview, actual):
        self.assertEqual(preview["known"], actual["actual"])
        for field in ("remaining", "available", "reserved", "completeByNutrient", "estimated", "mealCount"):
            self.assertEqual(preview[field], actual[field], field)

    def menu(self, key="lunch", grams=100):
        plan = next(p for p in meal_plans.display(self.db, 2) if p["key"] == key)
        return dict(date=TODAY, key=key, token=plan["token"], extra=bool(plan["matchedMealIds"]),
                    items=[dict(foodId=p["foodId"], grams=grams) for p in plan["items"]])

    def consume(self, data, preview):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return meal_plans.change(self.store, self.db, 2, dict(data, action="eat", confirm=True,
                                                                previewId=preview["previewId"]))

    def test_half_rice_preview_is_read_only_releases_just_lunch_and_replays(self):
        self.plan("lunch", 1, 200)
        self.assertEqual([p["key"] for p in meal_plans.display(self.db, 2)], ["lunch", "dinner"])
        item = self.menu()
        before = self.db.total_changes
        preview = meal_plans.preview(self.store, self.db, 2, item)
        self.assertEqual(preview["totals"]["kcal"], 116)
        self.assertEqual(preview["dayPreview"]["released"]["totals"]["kcal"], 232)
        self.assertEqual(preview["dayPreview"]["planNames"], ["晚餐"])
        self.assertEqual(preview["dayPreview"]["after"]["available"]["kcal"], 1384)
        self.assertEqual(self.db.total_changes, before)
        self.compare(preview["dayPreview"]["before"], self.budget())
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(self.menu(grams=150), preview)
        first = self.consume(item, preview)
        self.assertEqual(first["id"], self.consume(item, preview)["id"])
        self.compare(preview["dayPreview"]["after"], self.budget())
        self.assertEqual(len(self.store.records(self.db, 2, "meals")), 1)
        self.assertIsNone(self.store.records(self.db, 2, "meals")[0]["dishes"][0]["amountSource"])

    def test_explicit_estimate_stays_with_the_portion_not_the_plan(self):
        plan = [dict(foodId=1, grams=200), dict(foodId=2, grams=100)]
        with self.db:
            meal_plans.set_plan(self.db, 2, TODAY, "lunch", dict(status="planned", items=plan))
        old = self.menu()
        data = dict(old, items=[dict(old["items"][0], amountSource="estimate"), old["items"][1]])
        changes = self.db.total_changes
        for bad in ("weighed", "photo", "recipe", "label", False, None, [], {}):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                meal_plans.preview(self.store, self.db, 2,
                    dict(data, items=[dict(data["items"][0], amountSource=bad), data["items"][1]]))
        with self.assertRaises(ValueError):
            meal_plans.validate("lunch", dict(status="planned", items=data["items"]))
        preview = meal_plans.preview(self.store, self.db, 2, data)
        self.assertTrue(preview["dayPreview"]["after"]["estimated"])
        self.assertFalse(meal_plans.preview(self.store, self.db, 2, old)["dayPreview"]["after"]["estimated"])
        self.assertEqual(self.db.total_changes, changes)
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(old, preview)
        with self.assertRaises(ValueError), self.db:
            meal_plans.change(self.store, self.db, 2, dict(data, confirm=True, action="eat"))
        result = self.consume(data, preview)
        self.assertEqual(self.consume(data, preview)["revision"], result["revision"])
        self.compare(preview["dayPreview"]["after"], self.budget())
        self.assertEqual(self.budget()["status"], "estimated")
        with self.db:
            meals, hidden = diary_records.collect(self.store, self.db, 2, TODAY, TODAY, ["meals"], False)
        self.assertFalse(hidden)
        self.assertEqual(meals[TODAY]["menu","lunch"], dict(items=plan, status="done"))
        meal, = [v for (kind,_),v in meals[TODAY].items() if kind=="meal"]
        self.assertEqual(meal["dishes"][0]["amountSource"], "estimate")
        self.assertNotIn("amountSource", meal["dishes"][0]["items"][0])
        self.assertNotIn("amountSource", meal["dishes"][1])
        self.assertEqual(diary_records.checked_meal(meal,TODAY)["dishes"],meal["dishes"])
        with self.assertRaises(ValueError):
            self.consume(old,preview)

    def test_estimate_does_not_follow_the_same_plan_to_another_day_or_grant(self):
        self.plan("lunch", 1, 200)
        with self.db:
            meal_plans.set_plan(self.db, 2, YESTERDAY, "lunch",
                                dict(status="planned", items=[dict(foodId=1, grams=200)]))

        def request(day):
            plan = next(p for p in meal_plans.display(self.db, 2) if p["date"] == day and p["key"] == "lunch")
            return dict(date=day, key="lunch", token=plan["token"],
                        items=[dict(foodId=1, grams=100, amountSource="estimate")])

        today = request(TODAY)
        preview = meal_plans.preview(self.store, self.db, 2, today)
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(request(YESTERDAY), preview)
        with self.db:
            self.db.execute("INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,))
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 2, today)
        with self.assertRaises(ValueError):
            self.consume(today, preview)
        self.assertEqual(self.budget()["mealCount"], 0)
        fresh = request(TODAY)
        verified = meal_plans.preview(self.store, self.db, 2, fresh)
        saved = self.consume(fresh, verified)
        self.assertEqual(self.consume(fresh, verified)["revision"], saved["revision"])
        with self.db:
            self.db.execute("UPDATE diary_grant_stamps SET version=? WHERE user_id=2", (uuid4().hex,))
        with self.assertRaises(ValueError):
            self.consume(fresh, verified)
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertTrue(self.budget()["estimated"])
        self.assertEqual(self.budget(YESTERDAY)["mealCount"], 0)
        self.assertEqual(self.budget(YESTERDAY)["reserved"]["kcal"], 232)

    def test_menu_preview_rechecks_preferences_targets_and_authority(self):
        self.plan("lunch", 2000000037, 200)
        item = self.menu()
        preview = meal_plans.preview(self.store, self.db, 2, item)
        with self.db:
            diary_records.apply_profile(self.store, self.db, 2, dict(allergens=["蛋类"]))
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(item, preview)
        changed = meal_plans.preview(self.store, self.db, 2, item)
        self.assertEqual(changed["planExclusions"], ["蛋类"])
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, TODAY,
                                        dict(kcal=2100, protein=140, carbs=270, fat=70))
        with self.assertRaises(meal_changes.StaleMeal):
            self.consume(item, changed)
        for wrong in (dict(items=[dict(foodId=1, grams=100)]), dict(items=[]),
                      dict(confirmed=True), dict(extra=True), dict(extra=1), dict(date=YESTERDAY)):
            with self.assertRaises(ValueError):
                meal_plans.preview(self.store, self.db, 2, dict(item, **wrong))
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 1, item)
        self.assertEqual(self.budget()["mealCount"], 0)
        final = meal_plans.preview(self.store, self.db, 2, item)
        self.consume(item, final)
        self.compare(final["dayPreview"]["after"], self.budget())

    def test_menu_duplicate_needs_explicit_extra_even_in_preview(self):
        self.plan("lunch", 1, 200)
        first = self.menu()
        preview = meal_plans.preview(self.store, self.db, 2, first)
        self.save(self.rice(150))
        with self.assertRaises(ValueError):
            self.consume(first, preview)
        with self.assertRaises(ValueError):
            meal_plans.preview(self.store, self.db, 2, first)
        extra = self.menu()
        self.assertTrue(extra["extra"])
        with self.assertRaisesRegex(ValueError, "关联"):
            meal_plans.preview(self.store, self.db, 2, dict(extra, extra=False))
        more = meal_plans.preview(self.store, self.db, 2, extra)
        self.assertEqual(more["dayPreview"]["after"]["known"]["kcal"], 290)
        self.consume(extra, more)
        self.compare(more["dayPreview"]["after"], self.budget())

    def test_manual_add_edit_and_substitution_of_a_linked_meal(self):
        self.plan("lunch", 1, 200)
        saved = self.save(self.rice(200))
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)
        plan = next(p for p in meal_plans.display(self.db,2) if p["key"] == "lunch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            meal_plans.change(self.store, self.db, 2, dict(action="link", key="lunch", token=plan["token"],
                              date=TODAY, confirm=True, mealId=saved["id"]))
        saved = self.save(self.rice(150), saved)
        self.assertEqual(self.budget()["reserved"]["kcal"], 700)
        self.assertEqual(self.budget()["available"]["kcal"], 1326)
        # Replacing the only dish detaches the old plan. A preview cannot spend its returned reserve.
        food = dict(date=TODAY, name="午餐", dishes=[dict(name="新菜", items=[dict(foodId=2, grams=80)])])
        self.save(food, saved)
        self.assertEqual(self.budget()["reserved"]["kcal"], 932)

    def test_missing_meal_never_converts_a_lower_bound_to_exact_allowance(self):
        partial = self.rice(150)
        partial["dishes"].append(dict(name="还没补全的菜",items=[]))
        self.save(partial)
        view = self.preview(self.rice(100))
        self.assertEqual(view["after"]["known"]["kcal"], 290)
        self.assertIsNone(view["after"]["remaining"]["kcal"])
        self.assertIsNone(view["after"]["available"]["protein"])
        self.assertEqual(view["after"]["reserved"]["kcal"], 700)

    def test_budget_precondition_is_local_to_its_day_and_supports_replay(self):
        body = self.rice(125)
        first = self.preview(body)
        stale = self.payload(body, first)
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, TODAY, dict(kcal=2300))
        self.assertEqual(self.preview(body)["revision"], first["revision"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(stale)
        view = self.preview(body)
        packet = self.payload(body, view)
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, dict(trainingDays=2))
            self.store.write(self.db, 2, "meals", "POST", None, dict(self.rice(160), date=YESTERDAY))
        saved = self.submit(packet)
        self.compare(view["after"], self.budget())
        self.plan("dinner", 1, 300)
        replay = self.submit(packet)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["id"], saved["id"])
        self.assertEqual(self.budget()["mealCount"], 1)

    def test_photo_completion_releases_only_its_plan_and_confirm_rechecks(self):
        self.plan("snack", 1, 200)
        self.save(self.rice(80, "早餐"))
        data = self.photo()
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        old = self.db.total_changes
        quoted = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertEqual(self.db.total_changes, old)
        self.assertEqual(quoted["dayPreview"]["before"]["reserved"]["kcal"], 932)
        self.assertEqual(quoted["dayPreview"]["after"]["reserved"]["kcal"], 232)
        self.assertEqual(quoted["dayPreview"]["released"]["name"], "晚餐")
        packet = dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db,2),
                      previewId=quoted["previewId"], planToken=quoted["plan"]["token"], syncPhotoMeal=False)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(dict(packet, planToken="invalid"), photo=True)
        self.submit(packet, photo=True)
        self.compare(quoted["dayPreview"]["after"], self.budget())
        self.assertTrue(self.submit(packet, photo=True)["replayed"])
        self.assertEqual(self.budget()["mealCount"], 2)
        self.assertFalse(self.budget()["completed"])

    def test_extra_same_slot_photo_cannot_release_unrelated_plan(self):
        self.save(self.rice(200, "晚餐"))
        data = self.photo()
        quote = meal_photo_review.preview(self.store, self.db, 2, data)
        self.assertTrue(quote["collision"])
        self.assertNotIn("plan", quote)
        self.assertEqual(quote["dayPreview"]["after"]["reserved"]["kcal"], 700)
        packet = dict(data, requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db,2),
                      previewId=quote["previewId"], syncPhotoMeal=False)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet, photo=True)
        self.submit(dict(packet, extraMeal=True), photo=True)
        self.compare(quote["dayPreview"]["after"], self.budget())

    def test_move_previews_both_days_and_binds_previous_day_until_confirmation(self):
        self.plan("lunch", 1, 160)
        original = self.save(self.rice(120))
        plan = next(p for p in meal_plans.display(self.db, 2) if p["key"] == "lunch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            meal_plans.change(self.store, self.db, 2, dict(action="link", key="lunch", token=plan["token"],
                              date=TODAY, confirm=True, mealId=original["id"]))
            meal_plans.set_plan(self.db, 2, YESTERDAY, "lunch",
                                dict(status="planned",items=[dict(foodId=1, grams=100)]))
        moved = dict(self.rice(150), date=YESTERDAY)
        estimate = self.preview(moved, original)
        self.assertEqual(estimate["previous"]["date"], TODAY)
        self.compare(estimate["previous"]["before"], self.budget())
        self.assertEqual(estimate["previous"]["reopened"], "午餐")
        self.assertIsNone(estimate["previous"]["after"]["known"]["kcal"])
        self.assertEqual(estimate["previous"]["after"]["reserved"]["kcal"], 885.6)
        self.assertEqual(estimate["after"]["reserved"]["kcal"], 116)
        self.assertEqual(estimate["after"]["available"]["kcal"], 1910)
        packet = self.payload(moved, estimate, original)
        self.plan("snack", 1, 200)
        with self.assertRaises(meal_changes.StaleMeal):
            self.submit(packet, original["id"])
        self.assertEqual(self.budget()["mealCount"], 1)
        self.assertEqual(self.budget(YESTERDAY)["mealCount"], 0)
        refreshed = self.preview(moved, original)
        self.assertEqual(refreshed["revision"], estimate["revision"])
        self.assertNotEqual(refreshed["budgetRevision"], estimate["budgetRevision"])
        changed = self.submit(self.payload(moved, refreshed, original), original["id"])
        self.compare(refreshed["previous"]["after"], self.budget())
        self.compare(refreshed["after"], self.budget(YESTERDAY))
        with self.db:
            meal_changes.change(self.store, self.db, 2, "UNDO", None, dict(
                requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2),
                confirm=True, undo=changed["undo"]))
        self.compare(refreshed["previous"]["before"], self.budget())
        self.compare(refreshed["before"], self.budget(YESTERDAY))

    def test_preview_wont_offer_a_move_or_source_change_that_cannot_be_saved(self):
        fields = dict(date=TODAY, name="午餐", dishes=[dict(name="合成估算", items=[])],
                      labelValues=dict(kcal=260, protein=12), labelSource="照片估算")
        original = self.save(fields)
        with self.db:
            self.db.execute("INSERT INTO diary_identity VALUES(2,'meal',?,?)", (str(original["id"]), uuid4().hex))
        changes = self.db.total_changes
        with self.assertRaisesRegex(meal_changes.StaleMeal, "跨日"):
            self.preview(dict(fields, date=YESTERDAY), original)
        with self.assertRaisesRegex(ValueError, "保留照片估算来源"):
            self.preview(dict(fields, labelSource="实测"), original)
        with self.assertRaisesRegex(ValueError, "保留照片估算来源"):
            self.preview(self.rice(120), original)
        corrected = self.preview(dict(fields, labelValues=dict(kcal=255)), original)
        self.assertEqual(corrected["after"]["known"]["kcal"], 255)
        self.assertTrue(corrected["after"]["estimated"])
        self.assertEqual(self.db.total_changes, changes)

    def test_nutrition_label_zero_has_budget_and_missing_macros_do_not(self):
        fields = dict(date=TODAY, name="午餐", dishes=[dict(name="样例饮料",items=[])],
                      labelValues=dict(kcal=0, fat=0), labelSource="实测")
        first = self.save(fields)
        self.assertEqual(self.budget()["available"]["kcal"], 1500)
        self.assertIsNone(self.budget()["available"]["protein"])
        changed = dict(fields, labelValues=dict(kcal=83.5, protein=5.4))
        self.save(changed, first)
        self.assertEqual(self.budget()["available"]["kcal"], 1416.5)
        self.assertEqual(self.budget()["available"]["protein"], 11.4)
        self.assertIsNone(self.budget()["available"]["fat"])
        for invalid in (dict(labelValues=dict(kcal=True)), dict(labelSource="未知"),
                        dict(dishes=self.rice(50)["dishes"]),dict(labelValues=dict(kcal=30, fat=-1))):
            with self.assertRaises(ValueError):
                self.preview(dict(fields, **invalid))
