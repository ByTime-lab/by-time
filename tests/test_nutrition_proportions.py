"""从食材比例到当日能量的本地存储回归。"""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.store import Store


class NutritionProportionsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "journal.sqlite3"
        self.store = Store(self.path)
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.day = date.today().isoformat()
        self.user = 2

    def state(self):
        return self.store.state(self.db, self.user, self.day)

    def save(self, dish, *, change_id=None, day=None):
        payload = {"name":"午餐","date":day or self.day,"dishes":[dish]}
        method = "POST" if change_id is None else "PUT"
        with self.db:
            return self.store.write(self.db, self.user, "meals", method, change_id, payload)["id"]

    def test_full_ingredients_calculate_day_energy_without_trusting_client_kcal(self):
        dish = {
            "name":"鸡肉盖饭","portionGrams":250,"kcal":9000,
            "ingredients":[{"name":"米饭","ratio":60,"foodId":1,"grams":999},
                           {"name":"鸡胸肉","ratio":40,"foodId":2,"kcal":999}],
            "items":[{"foodId":8,"grams":800}],
        }
        identifier = self.save(dish)
        state = self.state()
        saved = state["meals"][0]
        self.assertEqual([item["grams"] for item in saved["items"]], [150, 100])
        self.assertEqual(state["summary"]["kcal"], 339)
        self.assertEqual(state["energyDay"]["kcal"], 339)
        self.assertTrue(saved["totalsKnown"])
        self.assertTrue(state["energyDay"]["nutritionComplete"])
        dish["portionGrams"] = 300
        self.save(dish, change_id=identifier)
        self.assertEqual(self.state()["summary"]["kcal"], 406.8)
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.save(dish, day=yesterday)
        self.assertEqual(self.state()["summary"]["kcal"], 406.8)

    def test_partial_ingredients_and_unallocated_portion_remain_unknown(self):
        dish = {
            "name":"鸡肉盖饭","portionGrams":250,
            "ingredients":[{"name":"米饭","ratio":60,"foodId":1},
                           {"name":"鸡肉","ratio":30,"foodId":None},
                           {"name":"调味料","ratio":None,"foodId":None}],
        }
        self.save(dish)
        state = self.state()
        saved = state["meals"][0]
        parts = saved["dishes"][0]["ingredients"]
        self.assertEqual([i["grams"] for i in parts], [150, 75, None])
        self.assertEqual(saved["totals"]["kcal"], 174)
        self.assertEqual(state["energyDay"]["kcal"], 174)
        self.assertFalse(saved["totalsKnown"])
        self.assertFalse(state["energyDay"]["nutritionComplete"])
        self.db.execute("INSERT INTO meal_days VALUES (?,?)", (self.user,self.day))
        self.assertEqual(self.state()["energyDay"]["status"], "unknown")

    def test_unknown_portion_is_not_counted_as_zero_known_energy(self):
        self.save({"name":"米饭","portionGrams":None,
                   "ingredients":[{"name":"米饭","ratio":100,"foodId":1}]})
        state = self.state()
        self.assertIsNone(state["energyDay"]["kcal"])
        self.assertFalse(state["energyDay"]["nutritionComplete"])
        self.assertEqual(state["summary"]["mealCount"], 1)

    def test_invalid_ratios_do_not_overwrite_previous_meal(self):
        identifier = self.save({"name":"米饭","portionGrams":100,"items":[{"foodId":1,"grams":100}]})
        for first, second in [(90,11),(True,10),(0,100),(100,-1),(1e309,0)]:
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                self.save({"name":"不应保存","portionGrams":100,
                           "ingredients":[{"name":"米饭","ratio":first,"foodId":1},
                                          {"name":"鸡肉","ratio":second,"foodId":2}]},
                          change_id=identifier)
        state = self.state()
        self.assertEqual(state["energyDay"]["kcal"], 116)
        self.assertIsNone(state["meals"][0]["dishes"][0]["ingredients"])
        self.assertEqual(state["meals"][0]["dishNames"], ["米饭"])

    def test_schema_migration_preserves_dishes_from_older_versions(self):
        identifier = self.save({"name":"原有早餐","items":[{"foodId":3,"grams":100}]})
        with self.db:
            self.db.execute("ALTER TABLE meal_dishes DROP COLUMN ingredients_json")
        reopened = Store(self.path)
        with closing(reopened.connect()) as connection:
            state = reopened.state(connection, self.user, self.day)
            self.assertEqual(state["energyDay"]["kcal"], 143)
            self.assertEqual(state["meals"][0]["id"], identifier)
            self.assertIsNone(state["meals"][0]["dishes"][0]["ingredients"])
