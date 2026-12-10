from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import diet_patterns, next_meal
from backend.store import Store


class DietPatternTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "diet.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.today = date.today().isoformat()

    def test_library_explains_evidence_for_each_outcome(self):
        content = diet_patterns.library()
        self.assertIn("不构成正式", content["disclaimer"])
        self.assertGreaterEqual(len(content["patterns"]), 10)
        for pattern in content["patterns"]:
            with self.subTest(pattern=pattern["id"]):
                self.assertIn(pattern["recommendation_mode"], ("meal_filter", "education"))
                self.assertTrue(pattern["limits"])
                self.assertGreaterEqual(len(pattern["evidence"]), 2)
                for row in pattern["evidence"]:
                    self.assertTrue(row["outcome"] and row["finding"])
                    self.assertIn(row["level"], ("较强", "中等", "有限"))
                    self.assertTrue(row["source_url"].startswith("https://"))

    def test_filters_do_not_change_targets_or_bypass_preference(self):
        next_meal.save_preferences(self.db, 2, {"dislikes": ["小白菜"]})
        before = self.db.total_changes
        baseline = next_meal.recommend(self.db, 2, self.today, [])
        for mode in ("balanced", "mediterranean", "dash", "plant_based"):
            with self.subTest(mode=mode):
                preview = next_meal.recommend(self.db, 2, self.today, [], mode)
                self.assertEqual(preview, next_meal.recommend(self.db, 2, self.today, [], mode))
                self.assertEqual(preview["selected_pattern"]["id"], mode)
                self.assertEqual(preview["targets"], baseline["targets"])
                self.assertEqual(preview["remaining"], baseline["remaining"])
                self.assertTrue(preview["suggestions"])
                for dish in preview["suggestions"]:
                    self.assertTrue(dish["patternFocus"])
                    self.assertNotIn("水煮小白菜", dish["ingredients"])
                    self.assertTrue(dish["allergen_info"]["unknown"])
                    if mode == "dash":
                        self.assertNotIn("低钠", dish["patternFocus"])
                    if mode == "plant_based":
                        self.assertTrue(set(dish["ingredients"]) <= diet_patterns.PLANT_RECIPE_FOODS)
        self.assertEqual(self.db.total_changes, before)

    def test_education_modes_cannot_change_meal_preview_or_write(self):
        before = self.db.total_changes
        baseline = next_meal.recommend(self.db, 2, self.today, [])
        for mode in ("ketogenic", "carb_cycling", "time_restricted"):
            preview = next_meal.recommend(self.db, 2, self.today, [], mode)
            self.assertEqual(preview["selected_pattern"]["recommendation_mode"], "education")
            self.assertEqual(preview["suggestions"], baseline["suggestions"])
            self.assertEqual(preview["targets"], baseline["targets"])
        with self.assertRaisesRegex(ValueError, "饮食模式"):
            next_meal.recommend(self.db, 2, self.today, [], "unknown")
        self.assertEqual(self.db.total_changes, before)

    def test_plant_preview_excludes_unknown_sauce_even_with_a_vegetable(self):
        ingredients = [{"name": "水煮西兰花", "grams": 100}]
        plant = diet_patterns.select("plant_based")
        self.assertTrue(diet_patterns.recipe_focus(plant, {"ingredients": ingredients}))
        ingredients.append({"name": "不明酱料", "grams": 5})
        self.assertFalse(diet_patterns.recipe_focus(plant, {"ingredients": ingredients}))
