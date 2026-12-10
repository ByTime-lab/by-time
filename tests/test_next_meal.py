from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import next_meal
from backend.store import Store


class NextMealTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "meals.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.today = date.today().isoformat()
        self.yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.recipes = {r["id"] - 2_000_000_000: r for r in next_meal._recipes()}

    def suggest(self, uid=2, when=None):
        when = when or self.today
        return next_meal.recommend(
            self.db, uid, when, self.store.records(self.db, uid, "meals", first=when, last=when),
        )

    def test_macro_snapshots_respect_effective_day_and_legacy_unknown(self):
        self.assertEqual(self.suggest(when=self.yesterday)["status"], "target_missing")
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "proteinTarget": 130, "carbsTarget": 215, "fatTarget": 70,
        })
        self.assertEqual(self.suggest()["targets"], {"kcal": 2000, "protein": 130, "carbs": 215, "fat": 70})
        self.assertIsNone(self.suggest(when=self.yesterday)["remaining"]["protein"])
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.assertEqual(self.suggest(when=tomorrow)["targets"], self.suggest()["targets"])
        self.assertNotEqual(self.suggest(uid=1)["targets"]["protein"], 130)

    def test_sources_and_partial_macros_use_only_recorded_intake(self):
        self.store.write(self.db, 2, "meals", "POST", None, {"date": self.today, "name": "午餐", "dishes": [
            {"name": "煮鸡蛋", "items": [{"foodId": 3, "grams": 100}], "amountSource": "weighed"},
            {"name": "未知的菜", "items": []},
            {"name": "青椒肉丝照片估算", "portionGrams": 100, "amountSource": "photo", "ingredients": [
                {"name": "鸡肉", "foodId": 2, "ratio": 50},
                {"name": "待匹配食材", "foodId": None, "ratio": 50},
            ]},
        ]})
        before = self.db.total_changes
        draft = self.suggest()
        self.assertEqual(draft, self.suggest())
        self.assertEqual(before, self.db.total_changes)
        self.assertEqual(draft["mealName"], "晚餐")
        self.assertEqual(draft["intake"]["pending"], 2)
        self.assertEqual(set(draft["intake"]["amountSources"]), {"weighed", "photo"})
        sources = draft["intake"]["amountSources"]
        self.assertEqual(sources["weighed"]["kcal"], 143)
        self.assertLess(draft["remaining"]["protein"], draft["targets"]["protein"])
        self.assertGreater(draft["remaining"]["protein"], 0)
        self.assertEqual(draft["intake"]["totals"]["kcal"],
                         round(sources["weighed"]["kcal"] + sources["photo"]["kcal"], 2))

    def test_dislikes_by_food_alias_and_dish_name_hold_across_days(self):
        dishes = [self.recipes[k] for k in (5, 30, 37, 38, 106)]
        with patch.object(next_meal, "_recipes", return_value=dishes):
            self.assertIn("番茄炒蛋", {row["name"] for row in self.suggest()["suggestions"]})
            self.assertIn("口水鸡", {row["name"] for row in self.suggest()["suggestions"]})
            next_meal.save_preferences(self.db, 2, {"dislikes": ["西红柿", "蕃茄", "鸡肉"]})
            next_meal.save_preferences(self.db, 2, {"addDislike": "青椒炒牛肉"})
            next_meal.save_preferences(self.db, 2, {"addDislike": "西红柿"})
            self.db.commit()
            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            with closing(self.store.connect()) as other:
                reopened = next_meal.recommend(other, 2, tomorrow, [])
            self.assertEqual(reopened["preferences"]["dislikes"], ["西红柿", "鸡肉", "青椒炒牛肉"])
            self.assertEqual([r["name"] for r in reopened["suggestions"]], ["葱花煎蛋"])
            self.assertEqual(self.suggest(uid=1)["preferences"]["dislikes"], [])
            next_meal.save_preferences(self.db, 2, {"dislikes": []})
            self.assertIn("番茄炒蛋", {row["name"] for row in self.suggest()["suggestions"]})

    def test_completed_day_stops_suggestions_until_new_meal_is_saved(self):
        payload = {"date": self.today, "name": "午餐", "items": [{"foodId": 3, "grams": 75}]}
        self.store.write(self.db, 2, "meals", "POST", None, payload)
        self.db.execute("INSERT INTO meal_days VALUES (?,?)", (2, self.today))
        completed = self.suggest()
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["suggestions"], [])
        self.store.write(self.db, 2, "meals", "POST", None, {**payload, "name": "晚餐"})
        reopened = self.suggest()
        self.assertEqual(reopened["status"], "ready")
        self.assertLess(reopened["remaining"]["protein"], completed["remaining"]["protein"])

    def test_reviewed_preparation_and_user_price_filtering(self):
        dishes = [self.recipes[k] for k in (38, 40, 66, 138)]
        with patch.object(next_meal, "_recipes", return_value=dishes):
            prefs = next_meal.save_preferences(self.db, 2, {
                "pantry": ["鸡蛋"], "equipment": ["stove"], "budget": 10, "maxMinutes": 15,
                "prices": {"2000000038": 8},
            })
            self.assertEqual(prefs["budget"], 10)
            options = self.suggest()["suggestions"]
            self.assertEqual([r["name"] for r in options], ["葱花煎蛋", "拍黄瓜"])
            egg, cucumber = options
            self.assertLessEqual(egg["price"], 10)
            self.assertTrue(egg["pantryMatches"])
            self.assertIsNone(cucumber["price"])
            next_meal.save_preferences(self.db, 2, {"priceUpdate": {"id": egg["id"], "value": 100}})
            options = self.suggest()["suggestions"]
            self.assertEqual([r["name"] for r in options], ["拍黄瓜"])

    def test_invalid_preferences_and_sources_leave_data_intact(self):
        baseline = next_meal.save_preferences(self.db, 2, {"dislikes": ["番茄"]})
        for invalid in ({"dislikes": "番茄"}, {"budget": True}, {"maxMinutes": "7"}, {"equipment": ["unknown"]},
                        {"prices": {"1": 4}}, {"addDislike": []}, {"priceUpdate": {"id": 1, "value": 4}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                next_meal.save_preferences(self.db, 2, invalid)
        self.assertEqual(next_meal.preferences(self.db, 2), baseline)
        with self.assertRaises(ValueError):
            self.store.write(self.db, 2, "meals", "POST", None, {
                "date": self.today, "name": "午餐", "dishes": [
                    {"name": "葱花煎蛋", "referenceDishId": 2_000_000_038, "portionGrams": 80, "amountSource": []}
            ]})
        self.assertEqual(self.store.records(self.db, 2, "meals"), [])
        self.assertEqual(next_meal.amount_source("weighed", reference=True), "recipe")
        self.assertEqual(next_meal.amount_source("photo", ratio=True), "photo")
