"""All media tests use synthetic inputs or packaged public catalog metadata."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import diary_records, foodvision, meal_preview, modelservice
from backend.next_meal import _recipes
from backend.store import Store


class LocalPhoto(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.tmp/"isolated.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def test_all_standard_servings_use_cooked_weight(self):
        for recipe in _recipes():
            with self.subTest(dish=recipe["name"]):
                half = recipe["yieldGrams"]/2
                p = meal_preview.photo_draft(dict(name=recipe["name"],referenceId=recipe["id"],grams=half,basis="portion"))
                self.assertEqual(p["draft"]["yieldGrams"], recipe["yieldGrams"])
                self.assertEqual(len(p["parts"]), len(recipe["ingredients"]))
                for part, expected in zip(p["parts"],recipe["ingredients"]):
                    self.assertAlmostEqual(part["grams"],expected["grams"]/2,places=3)
                full = meal_preview.photo_draft(dict(name=recipe["name"],referenceId=recipe["id"],
                                                       grams=recipe["yieldGrams"]*2,basis="weighed"))
                self.assertEqual(full["draft"]["yieldGrams"],2*recipe["yieldGrams"])
                self.assertLessEqual(abs(full["totals"]["kcal"]-p["totals"]["kcal"]*4),.04)
        self.assertEqual(self.store.records(self.db,2,"meals"),[])

    def test_ambiguity_and_no_guessing(self):
        variants=meal_preview.photo_draft(dict(name="宫保鸡丁"))["matches"]
        self.assertGreater(len(variants),1)
        self.assertGreater(len({v["kcal"] for v in variants}),1)
        self.assertEqual(meal_preview.photo_draft(dict(name="没有这种菜"))["matches"],[])
        self.assertNotIn("draft", meal_preview.photo_draft(dict(name="红烧牛肉")))
        for bad in [dict(name="红烧牛肉",grams=0),dict(name="米饭",grams=10,basis="recipe"),
                    dict(name="米饭",grams=10,basis="external"),dict(name="米饭",image="file")]:
            with self.assertRaises(ValueError):
                meal_preview.photo_draft(bad)

    def test_weight_basis_is_local_and_totals_equal_verified_draft(self):
        date="2025-09-21"
        p=meal_preview.photo_draft(dict(name="红烧牛肉",grams=180,basis="weighed"))
        entry=dict(date=date,name="午餐",dishes=[p["draft"]])
        with self.db:
            self.store.write(self.db,2,"meals","POST",None,entry)
        saved,=self.store.records(self.db,2,"meals")
        self.assertEqual(saved["totals"],p["totals"])
        self.assertEqual(saved["dishes"][0]["weightBasis"],"weighed")
        rows,hidden=diary_records.collect(self.store,self.db,2,date,date,["meals"],False)
        self.assertFalse(rows)
        self.assertTrue(hidden)
        rows,_=diary_records.collect(self.store,self.db,2,date,date,["meals"],True)
        self.assertNotIn("weightBasis",str(rows))
        self.assertIn("photo",str(rows))

    def test_no_personal_or_nonlocal_image_inference_egress(self):
        for uid,base in [(1,"https://unavailable.invalid/v1"),(2,"http://127.0.0.1:9181/v1")]:
            modelservice.update(self.db,uid,dict(baseUrl=base,visionModel="测试模型"))
            settings=foodvision.settings(self.db,uid)
            self.assertFalse(settings["configured"])
            with patch.object(modelservice,"complete_vision") as api:
                with self.assertRaises(ValueError):
                    foodvision.recognize(self.db,uid,"image/png",b"synthetic",True,settings["previewToken"])
                api.assert_not_called()
