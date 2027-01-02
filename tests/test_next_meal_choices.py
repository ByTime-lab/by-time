"""A disposable account can edit goals, switch profiles and retry without losing exclusions."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import diary_records, meal_changes, meal_plans, next_meal
from backend.store import Store


DAY = date.today().isoformat()
NEXT_WEEK = (date.today()+timedelta(days=7)).isoformat()
RICE = [dict(foodId=1, grams=200)]
EGG_DISH = 2000000037


class MealChoices(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "choices.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def view(self, uid=2, *, day=DAY, db=None, **fields):
        db = db or self.db
        start = db.total_changes
        meals = self.store.records(db, uid, "meals", day, day)
        result = next_meal.recommend(db, uid, day, meals, **fields)
        self.assertEqual(db.total_changes, start)
        return result

    def update(self, form, uid=2, **changes):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return next_meal.edit_preferences(self.db, uid, dict(
                preferenceVersion=form["preferenceVersion"], **changes))

    def change(self, action, **fields):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return meal_plans.change(self.store, self.db, 2,
                                     dict(action=action, key="lunch", date=DAY, confirm=True, **fields))

    def test_other_writer_or_profile_cannot_silently_clear_exclusions(self):
        one = self.view()
        with closing(self.store.connect()) as db, db:
            diary_records.apply_profile(self.store, db, 2, dict(allergens=["蛋类"], avoid=["生姜"]))
        for fields in (dict(allergens=[], dislikes=[]), dict(priceUpdate=dict(id=EGG_DISH, value=4)),
                       dict(addDislike="西红柿")):
            with self.subTest(fields=fields), self.assertRaises(meal_changes.StaleMeal):
                self.update(one, **fields)
        actual = self.view()
        self.assertEqual(actual["preferences"]["allergens"], ["蛋类"])
        self.assertEqual(actual["preferences"]["dislikes"], ["生姜"])
        with self.assertRaises(meal_changes.StaleMeal):
            self.update(self.view(uid=1), uid=2, budget=4)
        self.assertEqual(self.view(uid=1)["preferences"]["dislikes"], [])
        self.assertEqual(actual["preferences"], self.view()["preferences"])
        with self.db:
            self.db.execute("INSERT INTO diary_grant_stamps VALUES(2,?)", (uuid4().hex,))
        with self.assertRaises(meal_changes.StaleMeal):
            self.update(actual, budget=6)
        with self.assertRaises(meal_changes.StaleMeal), self.db:
            next_meal.edit_preferences(self.db, 2, dict(allergens=[]))
        updated = self.update(self.view(), pantry=["鸡蛋"], maxMinutes=20)
        self.assertEqual(updated["allergens"], ["蛋类"])
        self.assertEqual(updated["pantry"], ["鸡蛋"])

    def test_local_legacy_forms_and_unrelated_days_work_without_duplicating_edits(self):
        with self.db:
            next_meal.edit_preferences(self.db, 2, dict(dislikes=["西红柿"]))
        form = self.view()
        with self.db:
            self.store.write(self.db, 2, "meals", "POST", None, dict(date=DAY,name="午饭",items=RICE))
        self.update(form, allergens=["大豆"], budget=0)
        settings = self.view()
        self.assertEqual(settings["mealName"], "晚餐")
        changes = self.db.total_changes
        self.update(settings, allergens=["大豆"], budget=0)
        self.assertEqual(self.db.total_changes, changes)
        with closing(self.store.connect()) as db:
            week = self.view(day=NEXT_WEEK, db=db)
        self.assertEqual(week["preferences"], settings["preferences"])
        self.assertEqual(week["preferences"]["budget"], 0)
        self.assertEqual(week["preferences"]["dislikes"], ["西红柿"])
        self.assertEqual(week["budget"]["mealCount"], 0)
        self.assertIsNone(week["budget"]["actual"]["kcal"])

    def test_a_saved_plan_warns_on_current_exclusions_without_rewriting_the_plan(self):
        self.change("add", items=[dict(foodId=EGG_DISH, grams=120),dict(foodId=3, grams=20)])
        before = self.view(slot="午餐")
        self.assertFalse(before.get("planExclusions"))
        self.update(before, allergens=["花生","蛋类","鱼类"])
        now = self.view(slot="午餐")
        self.assertCountEqual(now["planExclusions"], ["蛋类","花生"])
        self.assertEqual(now["budget"], before["budget"])
        plan, = meal_plans.display(self.db, 2)
        self.assertEqual(plan["planExclusions"], now["planExclusions"])
        self.assertFalse(self.view(slot="晚餐").get("planExclusions"))
        proposed = self.view(slot="午餐", replace="lunch")
        self.assertTrue(proposed["suggestions"])
        for item in proposed["suggestions"]:
            labels = item["allergen_info"]
            self.assertFalse(set(now["preferences"]["allergens"]).intersection(labels["contains"]+labels["possible"]))
        self.assertNotIn("planExclusions", str(diary_records.collect(self.store, self.db, 2, DAY, DAY, ["meals"], False)))
        self.assertEqual(self.view(uid=1)["preferences"]["allergens"], [])
        self.update(now, allergens=[])
        self.assertFalse(meal_plans.display(self.db, 2)[0].get("planExclusions"))

    def test_reopening_lunch_cannot_overwrite_a_completed_plan_or_its_actual_meal(self):
        add = dict(items=RICE,requestId=str(uuid4()))
        self.change("add", **add)
        plan, = meal_plans.display(self.db, 2)
        self.change("eat", token=plan["token"], items=[dict(foodId=1, grams=150)])
        self.assertTrue(self.change("add", **add)["changed"])
        end = self.view(slot="午餐")
        self.assertTrue(end["slotCompleted"])
        self.assertTrue(end["suggestions"])
        self.assertEqual(end["budget"]["actual"]["kcal"], 174)
        self.assertEqual(end["reserved"]["kcal"], 0)
        with self.assertRaisesRegex(ValueError, "已完成"):
            self.change("add", budgetVersion=end["budgetVersion"], requestId=uuid4().hex, items=RICE)
        self.assertFalse(meal_plans.display(self.db, 2))
        self.assertEqual(self.view(slot="午餐"), end)
        self.assertFalse(self.view(slot="加餐")["slotCompleted"])

    def test_alias_and_source_precision_follow_the_same_recorded_meal(self):
        for terms in (("芝麻油","香油","麻油"), ("番茄","西红柿","蕃茄")):
            self.assertEqual(len({next_meal._key(v) for v in terms}), 1)
        with self.db:
            self.store.write(self.db, 2, "meals", "POST", None, dict(date=DAY, name="晚饭",
                dishes=[dict(name="米饭", amountSource="weighed", items=[dict(foodId=1, grams=21.1)])]*2))
        result = self.view()
        self.assertEqual(result["mealName"], "加餐")
        self.assertEqual(result["budget"]["actual"]["kcal"], 48.95)
        self.assertEqual(result["intake"]["amountSources"]["weighed"], result["budget"]["actual"])
        with self.db:
            self.store.write(self.db, 2, "meals", "POST", None, dict(date=DAY, name="午餐",
                dishes=[dict(name="米饭", amountSource=source, items=[dict(foodId=1, grams=21.1)])
                        for source in ("photo", "weighed", "label", "estimate")]))
        mixed = self.view()
        sources = mixed["intake"]["amountSources"]
        for key, total in mixed["budget"]["actual"].items():
            self.assertEqual(sum(round(group[key]*100) for group in sources.values()), round(total*100))

    def test_settings_must_not_break_the_next_authorized_profile_exchange(self):
        form = self.view()
        for data in (dict(dislikes=["https://invalid.example"]), dict(pantry=["菜品.png"]),
                     dict(maxMinutes=5.001), dict(budget=0.004), dict(allergens=[{}])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.update(form, **data)
        self.assertEqual(self.view()["preferences"], form["preferences"])
