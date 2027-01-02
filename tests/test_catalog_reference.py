"""公用参考值、匹配规则与既有餐食记录的回归。"""

import json
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from backend import foodvision
from backend.catalog_reference import REFERENCE_ID_BASE, load_reference_foods, photo_reference_lookup
from backend.store import FOOD_MAP, REFERENCE_FOODS, Store


class CatalogReferenceTests(unittest.TestCase):
    def test_chat_index_preserves_every_reference_id_preparation_and_nutrient(self):
        root=Path(__file__).resolve().parents[1]
        rows=json.loads((root/"integrations/chatgpt/ingredients.json").read_text(encoding="utf-8"))
        expected=[[r["id"],r["name"],r["kcal"],r["protein"],r["carbs"],r["fat"],r["fiber"],
                   r["source"]["preparation"]] for r in load_reference_foods(root/"data/nutrition_reference.csv")]
        self.assertEqual(rows,expected)

    def test_source_ids_and_preparation_are_distinct_from_legacy_foods(self):
        rice = FOOD_MAP[REFERENCE_ID_BASE + 168878]
        self.assertEqual(FOOD_MAP[1]["kcal"], 116)
        self.assertEqual(rice["name"], "熟长粒白米饭")
        self.assertEqual(rice["kcal"], 130)
        self.assertEqual(rice["source"]["kind"], "nutrition-data")
        self.assertEqual(rice["source"]["url"], "https://fdc.nal.usda.gov/food-details/168878/nutrients")
        lookup = photo_reference_lookup(REFERENCE_FOODS)
        self.assertEqual(lookup["生鸡胸肉"], REFERENCE_ID_BASE + 171077)
        self.assertEqual(lookup["烤鸡胸肉"], REFERENCE_ID_BASE + 171477)
        self.assertNotIn("鸡胸肉", lookup)
        self.assertNotIn("西兰花", lookup)

    def test_unmatched_ingredient_and_model_ids_remain_untrusted(self):
        payload = {"dishes": [{"name": "盖饭", "ingredients": [
            {"name": "白米饭", "ratio": 65, "foodId": 1, "kcal": 999},
            {"name": "熟面条", "ratio": 20, "foodId": REFERENCE_ID_BASE + 168878},
            {"name": "熟鸡胸肉", "ratio": 15, "foodId": REFERENCE_ID_BASE + 171477},
        ]}]}
        ingredients = foodvision._decode(json.dumps(payload))[0]["ingredients"]
        self.assertEqual(ingredients, [
            {"name": "白米饭", "ratio": 65, "foodId": REFERENCE_ID_BASE + 168878},
            {"name": "熟面条", "ratio": 20, "foodId": None},
            {"name": "熟鸡胸肉", "ratio": 15, "foodId": None},
        ])

    def test_confirmed_reference_recipe_and_existing_food_both_keep_expected_energy(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "test.sqlite3")
            with closing(store.connect()) as db, db:
                today = date.today().isoformat()
                store.write(db, 2, "meals", "POST", None, {
                    "date": today, "name": "临时测试", "dishes": [
                        {"name": "旧目录记录", "items": [{"foodId": 1, "grams": 100}]},
                        {"name": "资料库记录", "portionGrams": 230, "ingredients": [
                            {"name": "米饭", "ratio": 70, "foodId": REFERENCE_ID_BASE + 168878},
                            {"name": "烤鸡胸肉", "ratio": 30, "foodId": REFERENCE_ID_BASE + 171477},
                        ]},
                    ],
                })
                result = store.state(db, 2, today)
                dishes = result["meals"][0]["dishes"]
                self.assertEqual(dishes[0]["totals"]["kcal"], 116)
                self.assertEqual(dishes[1]["totals"]["kcal"], 323.15)
                self.assertEqual(result["summary"]["kcal"], 439.15)
                self.assertTrue(result["energyDay"]["nutritionComplete"])

    def test_catalog_rejects_wrong_url_and_nonfinite_values(self):
        header = ("fdc_id,name_zh,preparation,source_url,kcal_per_100g,protein_g_per_100g,"
                  "carbs_g_per_100g,fat_g_per_100g,fiber_g_per_100g\n")
        with tempfile.TemporaryDirectory() as folder:
            sample = Path(folder) / "sample.csv"
            for url, kcal in [("https://example.com", "130"),
                              ("https://fdc.nal.usda.gov/food-details/168878/nutrients", "nan")]:
                with self.subTest(url=url, kcal=kcal):
                    sample.write_text(header + f"168878,测试,熟,{url},{kcal},0,0,0,0\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "第 2 行"):
                        load_reference_foods(sample)
