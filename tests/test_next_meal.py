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

    def test_exclude_possible_or_known_allergens_and_keep_it_local(self):
        labels = self.suggest()['allergenOptions']
        self.assertIn('蛋类', labels)
        next_meal.save_preferences(self.db,2,{'allergens':['蛋类','大豆']})
        next_meal.save_preferences(self.db,2,{'budget':20})
        results = self.suggest()
        self.assertEqual(results['preferences']['allergens'],['蛋类','大豆'])
        for item in results['suggestions']:
            info = item['allergen_info']
            self.assertFalse({'蛋类','大豆'}.intersection(info['contains']+info['possible']))
        self.assertEqual(self.suggest(uid=1)['preferences']['allergens'],[])
        with self.assertRaises(ValueError):
            next_meal.save_preferences(self.db,2,{'allergens':['不存在']})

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
        self.assertTrue(draft["provisional"])
        self.assertEqual(len(draft["incompleteIds"]), 1)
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

    def test_high_fat_recipe_is_available_to_record_but_unsuitable_for_suggestion(self):
        fatty_dish, mixed_dish = self.recipes[17], self.recipes[5]
        targets = {"kcal": 2800, "protein": 180, "carbs": 320, "fat": 80}
        # Fat is still below target, but the remaining meal should not be built around it.
        remaining = {"kcal": 1150, "protein": 75, "carbs": 110, "fat": 77}
        prefs = next_meal.preferences(self.db, 2)
        with patch.object(next_meal, "_recipes", return_value=[fatty_dish, mixed_dish]):
            options = next_meal._suggestions(prefs, targets, remaining)
        self.assertEqual([row["name"] for row in options], ["青椒炒牛肉"])
        self.assertLessEqual(options[0]["grams"], 250)

        saved = self.store.write(self.db, 2, "meals", "POST", None, {
            "date": self.today, "name": "晚餐", "dishes": [
                {"name": fatty_dish["name"], "referenceDishId": fatty_dish["id"], "portionGrams": 75},
            ],
        })
        self.assertEqual(self.store.records(self.db, 2, "meals")[0]["id"], saved["id"])

    def test_ratio_fit_changes_recipe_order_and_portion_guards_keep_small_gaps(self):
        targets = {"kcal": 2000, "protein": 100, "carbs": 250, "fat": 65}
        prefs = next_meal.preferences(self.db, 2)
        template = {**self.recipes[5], "kcal": 150, "yieldGrams": 200}
        carb_base = {**template, "id": 101, "name": "主食样例", "protein": 2, "carbs": 34, "fat": 1}
        protein_base = {**template, "id": 102, "name": "蛋白菜样例", "protein": 23, "carbs": 12, "fat": 1}
        with patch.object(next_meal, "_recipes", return_value=[carb_base, protein_base]):
            carbs_low = next_meal._suggestions(prefs, targets, {"kcal": 700, "protein": 55, "carbs": 15, "fat": 2})
            protein_low = next_meal._suggestions(prefs, targets, {"kcal": 700, "protein": 8, "carbs": 115, "fat": 2})
            fraction_fit = next_meal._suggestions(prefs, targets, {"kcal": 135, "protein": 18, "carbs": 20, "fat": 0})
        self.assertEqual(carbs_low[0]["id"], 102)
        self.assertEqual(protein_low[0]["id"], 101)
        self.assertGreater(carbs_low[0]["macroShares"]["protein"], 50)
        self.assertGreater(protein_low[0]["macroShares"]["carbs"], 85)
        self.assertTrue(fraction_fit)
        for row in fraction_fit:
            self.assertLessEqual(row["nutrients"]["kcal"], 135)
            self.assertLessEqual(row["nutrients"]["fat"], 2.6)
            self.assertEqual(row["covered"]["fat"], 0)

    def test_dinner_keeps_suitable_dishes_ahead_of_snacks(self):
        targets = {"kcal": 2800, "protein": 180, "carbs": 320, "fat": 80}
        remaining = {"kcal": 1150, "protein": 75, "carbs": 110, "fat": 77}
        prefs = next_meal.preferences(self.db, 2)
        template = self.recipes[5]
        snack = {**template, "id": template["id"] - 1, "name": "点心样例", "category": "中式点心"}
        with patch.object(next_meal, "_recipes", return_value=[snack, template]):
            self.assertEqual(next_meal._suggestions(prefs, targets, remaining, meal_name="晚餐")[0]["id"], template["id"])
            self.assertEqual(next_meal._suggestions(prefs, targets, remaining, meal_name="加餐")[0]["id"], snack["id"])

    def test_micronutrient_helper_receives_ingredients_scaled_to_the_chosen_portion(self):
        dish = self.recipes[5]
        targets = {"kcal": 2000, "protein": 100, "carbs": 250, "fat": 65}
        remaining = {**targets, "kcal": 170}
        prefs = next_meal.preferences(self.db, 2)
        micro_preview = {"sources": [{"name": "样例", "nutrients": []}]}
        with (patch.object(next_meal, "_recipes", return_value=[dish]),
              patch.object(next_meal.meal_micronutrients, "variety_score", return_value=0) as score,
              patch.object(next_meal.meal_micronutrients, "options", return_value=micro_preview) as preview):
            option, = next_meal._suggestions(prefs, targets, remaining)

        self.assertLess(option["grams"], dish["yieldGrams"])
        self.assertEqual(option["micronutrients"], micro_preview)
        selected_ingredients, = preview.call_args.args
        self.assertEqual(score.call_args.args, (selected_ingredients,))
        for selected, reference in zip(selected_ingredients, dish["ingredients"], strict=True):
            self.assertEqual(selected["name"], reference["name"])
            self.assertEqual(selected["fdcId"], reference["fdcId"])
            self.assertAlmostEqual(selected["grams"], reference["grams"] * option["grams"] / dish["yieldGrams"])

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
