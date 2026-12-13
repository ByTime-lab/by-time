import tempfile
import unittest
from pathlib import Path

from backend import meal_preview, recipe_text
from backend.formulas import meal_totals
from backend.store import DISH_REFERENCES, FOOD_MAP, FOODS, Store


def parse(text):
    return recipe_text.parse_recipe(text, FOODS, DISH_REFERENCES.values())


BATCH = "番茄炒蛋：鸡蛋100克，西红柿200克，食用油10克；成品重250克，吃了125克"


class RecipeTests(unittest.TestCase):
    def test_complete_name_first_and_no_guessed_substrings(self):
        draft = parse("晚饭吃了 紅燒牛肉150克，半碗米饭，水煮蛋一个")
        self.assertEqual(draft["mealName"], "晚餐")
        self.assertEqual([d["portionGrams"] for d in draft["dishes"]], [150,75,50])
        self.assertIn(draft["dishes"][0]["referenceDishId"], DISH_REFERENCES)
        self.assertEqual(draft["dishes"][1]["amountSource"], "estimate")
        self.assertTrue(meal_preview.estimate(draft)["complete"])
        custom = parse("祖传秘制牛肉150克，米饭")
        self.assertEqual(custom["dishes"][0]["match"], "unknown")
        self.assertIsNone(custom["dishes"][1]["portionGrams"])
        self.assertIsNone(meal_preview.estimate(custom)["totals"])

    def test_units_spacing_and_conflicts(self):
        for text in ("米饭：150克", "米饭 一百五十克", "0.15kg 米饭", "三两米饭", "１５０ 克 米飯"):
            self.assertEqual(parse(text)["dishes"][0]["items"], [{"foodId":1,"grams":150}], text)
        rows = parse("早餐 一碗米饭 100g烤鸡胸肉 一根香蕉")["dishes"]
        self.assertEqual([r["portionGrams"] for r in rows],[150,100,100])
        self.assertEqual(len(parse("100 克 米饭 和 50 克 鸡蛋")["dishes"]),2)
        self.assertEqual(parse("配料：未知果酱30克")["dishes"][0]["items"][0]["foodId"], None)
        refs = [{"id":i,"aliases":["同名菜"],"name":str(i)} for i in (1,2)]
        row = recipe_text.parse_recipe("同名菜150克",FOODS,refs)["dishes"][0]
        self.assertEqual(row["match"],"multiple")
        self.assertNotIn("referenceDishId", row)

    def test_not_a_weight(self):
        for bad in ("", None, False,"米饭1-2克","1/2碗米饭","米饭-50克","100克","红烧肉一碗",
                    "面条100盎司","鸡蛋两百五克","番茄炒蛋：鸡蛋两个，吃了100克",
                    "排骨：肉500克，成品200克，吃了300克", "米饭100克，"*31):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_batch_is_apportioned_once_and_preserved_on_edit(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root)/"recipe.sqlite3")
            db = store.connect()
            try:
                data = dict(parse(BATCH), date="2026-01-08", name="午餐")
                raw = data["dishes"][0]
                expected = meal_preview.estimate(data)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM meals WHERE user_id=2").fetchone()[0],0)
                self.assertEqual(expected["dishes"][0]["sharePercent"], 50)
                self.assertEqual(expected["dishes"][0]["potKcal"],meal_totals(raw["items"],FOOD_MAP)["kcal"])
                mid = store.write(db,2,"meals","POST",None,data)["id"]
                saved = store.records(db,2,"meals")[0]
                self.assertEqual(saved["totals"],expected["totals"])
                self.assertEqual([i["grams"] for i in saved["items"]],[50,100,5])
                original = saved["dishes"][0]["batch"]
                self.assertEqual([i["grams"] for i in original["items"]],[100,200,10])
                raw.update(original,portionGrams=100)
                store.write(db,2,"meals","PUT",mid,data)
                self.assertEqual(store.state(db,2,data["date"])["summary"]["kcal"],
                                 meal_preview.estimate(data)["totals"]["kcal"])
                self.assertEqual([i["grams"] for i in store.records(db,2,"meals")[0]["items"]],[40,80,4])
            finally:
                db.close()

    def test_recipe_bounds_and_untrusted_values(self):
        raw = parse(BATCH)["dishes"][0]
        for changes in ({"portionGrams":None},{"yieldGrams":True},{"portionGrams":251},
                        {"items":[]},{"ingredients":[]},{"referenceDishId":2000000001}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                meal_preview.estimate({"dishes":[{**raw,**changes}]})
        self.assertEqual(meal_preview.estimate({"dishes":[dict(raw,kcal=99999)]}),
                         meal_preview.estimate({"dishes":[raw]}))

    def test_photo_weight_interval_preserves_unknown_food(self):
        data={"name":"拼盘","portionGrams":100,"amountSource":"photo","photoRange":{"minGrams":50,"maxGrams":150},
              "ingredients":[dict(name="米饭",ratio=60,foodId=1),dict(name="配菜",ratio=40,foodId=None)]}
        def preview():
            return meal_preview.estimate({"dishes":[data]})["dishes"][0]
        partial=preview()
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["matchedPercent"],60)
        self.assertNotIn("kcalRange",partial)
        self.assertIsNone(partial["parts"][1]["kcal"])
        data["ingredients"][1].update(name="米饭",foodId=1)
        self.assertEqual(preview()["kcalRange"],[58,174])
        data["photoRange"]["maxGrams"]=99
        with self.assertRaises(ValueError):
            preview()
