"""手动餐食使用固定菜品参考的本地存储回归。"""

from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.dish_reference import DISH_REFERENCE_ID_BASE, RESEARCH_ID_BASE
from backend.store import DISH_REFERENCES, Store


class DishReferenceTests(unittest.TestCase):
    beef_reference = DISH_REFERENCE_ID_BASE + 1

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "journal.sqlite3"
        self.store = Store(self.path)
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.day = date.today().isoformat()

    def state(self):
        return self.store.state(self.db, 2, self.day)

    def save(self, *dishes, meal_id=None):
        payload = {"date": self.day, "name": "午餐", "dishes": list(dishes)}
        method = "POST" if meal_id is None else "PUT"
        with self.db:
            return self.store.write(self.db, 2, "meals", method, meal_id, payload)["id"]

    def test_reference_updates_energy_and_reopens_with_same_source(self):
        meal_id = self.save({"name": "红烧牛肉", "portionGrams": 150,
                             "referenceDishId": self.beef_reference, "kcal": 9000,
                             "totals": {"kcal": 9000, "protein": 9000}})

        state = self.state()
        self.assertEqual(state["summary"]["kcal"], 274.8)
        self.assertEqual(state["energyDay"]["kcal"], 275)
        self.assertTrue(state["energyDay"]["nutritionComplete"])
        reference = next(row for row in state["dishReferences"] if row["id"] == self.beef_reference)
        self.assertEqual(reference["source"]["kind"], "dish-recipe")
        self.assertEqual(reference["kcal"], 183.2)
        self.assertIn("大豆", reference["allergen_info"]["possible"])
        self.assertIn("麸质谷物", reference["allergen_info"]["possible"])
        self.assertEqual(reference["allergen_info"]["contains"], [])
        self.assertTrue(reference["allergen_info"]["unknown"])
        self.assertNotIn(self.beef_reference, {row["id"] for row in state["foods"]})

        reopened = Store(self.path)
        with closing(reopened.connect()) as connection:
            meal, = reopened.records(connection, 2, "meals")
        dish, = meal["dishes"]
        self.assertEqual(meal["id"], meal_id)
        self.assertEqual(dish["referenceDishId"], self.beef_reference)
        self.assertEqual(dish["portionGrams"], 150)
        self.assertTrue(dish["totalsKnown"])
        self.assertEqual(dish["totals"]["kcal"], 274.8)
        self.assertEqual(dish["allergen_info"], reference["allergen_info"])

    def test_invalid_reference_cannot_overwrite_existing_meal(self):
        valid = {"name": "红烧牛肉", "portionGrams": 150, "referenceDishId": self.beef_reference}
        meal_id = self.save(valid)
        cases = ({"name": "红烧牛肉面"}, {"portionGrams": None}, {"portionGrams": 0},
                 {"referenceDishId": 1})

        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save({**valid, **changes}, meal_id=meal_id)

        state = self.state()
        self.assertEqual(state["summary"]["kcal"], 274.8)
        self.assertEqual(state["meals"][0]["dishes"][0]["name"], "红烧牛肉")

    def test_reference_cannot_be_combined_with_or_used_as_ingredients(self):
        valid = {"name": "红烧牛肉", "portionGrams": 150}
        item = {"foodId": self.beef_reference, "grams": 150}
        ingredient = {"name": valid["name"], "ratio": 100, "foodId": self.beef_reference}
        cases = ({"items": [item]}, {"ingredients": [ingredient]},
                 {"referenceDishId": self.beef_reference, "items": [{"foodId": 1, "grams": 30}]},
                 {"referenceDishId": self.beef_reference,
                  "ingredients": [{"name": "米饭", "ratio": 100, "foodId": 1}]})

        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save({**valid, **changes})

        self.assertEqual(self.state()["summary"]["mealCount"], 0)

    def test_same_name_can_select_an_explicit_source_and_alias_remains_exact(self):
        modeled = next(ref for ref in DISH_REFERENCES.values()
                       if ref["name"] == "麻婆豆腐" and ref["source"]["kind"] == "dish-recipe")
        research = DISH_REFERENCES[RESEARCH_ID_BASE + 3]
        self.assertEqual(research["name"], modeled["name"])
        self.assertNotEqual(research["kcal"], modeled["kcal"])
        self.save({"name": "麻婆豆腐", "portionGrams": 100, "referenceDishId": modeled["id"]},
                  {"name": "麻婆豆腐", "portionGrams": 100, "referenceDishId": research["id"]},
                  {"name": "家常红烧 牛肉", "portionGrams": 100, "referenceDishId": self.beef_reference})

        dishes = self.state()["meals"][0]["dishes"]
        self.assertEqual([dish["referenceDishId"] for dish in dishes],
                         [modeled["id"], research["id"], self.beef_reference])
        self.assertEqual([dish["totals"]["kcal"] for dish in dishes], [modeled["kcal"], research["kcal"], 183.2])

        with self.assertRaises(ValueError):
            self.save({"name": "麻婆豆腐加肉", "portionGrams": 100, "referenceDishId": research["id"]})


if __name__ == "__main__":
    unittest.main()
