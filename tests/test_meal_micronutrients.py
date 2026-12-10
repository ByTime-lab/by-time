from unittest import TestCase

from backend import meal_micronutrients


class MealMicronutrientsTests(TestCase):
    def test_scaling_follows_exact_preparation_and_merges_repeated_ingredient(self):
        portions = [
            {"fdcId": 169967, "name": "水煮西兰花", "grams": 20},
            {"fdcId": 169967, "name": "水煮西兰花", "grams": 30},
            {"fdcId": 170379, "name": "生西兰花", "grams": 50},
        ]
        sources = {source["name"]: source["nutrients"] for source in meal_micronutrients.options(portions)["sources"]}
        cooked = next(row for row in sources["水煮西兰花"] if row["label"] == "维生素C")
        raw = next(row for row in sources["生西兰花"] if row["label"] == "维生素C")
        self.assertEqual((cooked["amount"], cooked["unit"]), (32.45, "毫克"))
        self.assertEqual(raw["amount"], 44.6)
        self.assertEqual(cooked["sourceUrl"], "https://fdc.nal.usda.gov/food-details/169967/nutrients")

    def test_unknown_ingredients_stay_unknown_and_reference_bonus_is_bounded(self):
        unknown = [{"fdcId": 999999999, "name": "水煮西兰花", "grams": 250}]
        known = [{"fdcId": 169967, "name": "水煮西兰花", "grams": 250}]
        self.assertEqual(meal_micronutrients.options(unknown), {"sources": []})
        self.assertEqual(meal_micronutrients.variety_score(unknown), 0)
        self.assertGreater(meal_micronutrients.variety_score(known), 0)
        self.assertLessEqual(meal_micronutrients.variety_score(known * 5), 1)
