"""Regression tests for the evidence used in food allergen flags."""

import unittest

from backend.allergens import classify_allergens


class AllergenTests(unittest.TestCase):
    def test_plain_food_and_confirmed_ingredient_names(self):
        self.assertEqual(classify_allergens("鸡蛋")["contains"], ["蛋类"])
        recipe = classify_allergens("早餐", [
            {"name": "芝麻油", "grams": 2},
            {"food": {"name": "虾仁"}},
            {"name": "酱油（大豆与小麦）"},
            "无乳糖牛奶",
        ])
        self.assertEqual(recipe["contains"], ["麸质谷物", "甲壳类", "大豆", "乳及乳制品", "芝麻"])
        self.assertEqual(recipe["possible"], [])
        self.assertTrue(recipe["unknown"])

    def test_named_recipe_and_reference_do_not_confirm_the_actual_dish(self):
        title_only = classify_allergens("宫保鸡丁")
        actual = classify_allergens("宫保鸡丁", [{"name": "干烘花生仁", "ratio": 9}])
        template = classify_allergens("宫保鸡丁", [{"name": "干烘花生仁", "ratio": 9}], recipe_reference=True)
        self.assertEqual(title_only["contains"], [])
        self.assertEqual(title_only["possible"], ["花生"])
        self.assertEqual(actual["contains"], ["花生"])
        self.assertEqual(actual["possible"], [])
        self.assertEqual(template, title_only)

    def test_packaging_declaration_distinguishes_contents_from_shared_equipment(self):
        for label in (
            "配料表：鸡蛋、牛奶。可能含有花生、芝麻及乳；与含有鱼类的产品共用设备。",
            "本产品含有鸡蛋、牛奶；可能含花生、芝麻。与鱼类共用生产线。",
        ):
            with self.subTest(label=label):
                result = classify_allergens("", [label])
                self.assertEqual(result["contains"], ["蛋类", "乳及乳制品"])
                self.assertEqual(result["possible"], ["鱼类", "花生", "芝麻"])
                self.assertTrue(result["unknown"])
        english = classify_allergens("Ingredients: wheat, milk. May contain peanuts; Contains: eggs")
        self.assertEqual(english["contains"], ["麸质谷物", "蛋类", "乳及乳制品"])
        self.assertEqual(english["possible"], ["花生"])

    def test_preparation_words_and_misleading_names_do_not_create_allergens(self):
        for name in ("鱼香茄子", "蟹味菇", "海鲜菇", "鸡蛋果", "土豆皮", "米豆腐", "乳化剂"):
            with self.subTest(name=name):
                result = classify_allergens(name, [name])
                self.assertEqual(result["contains"], [])
                self.assertEqual(result["possible"], [])
                self.assertTrue(result["unknown"])
        shellfish = classify_allergens("拼盘", ["虾夷扇贝", "鱿鱼圈", "鲍鱼"])
        self.assertEqual(shellfish["contains"], ["软体动物"])
        self.assertEqual(shellfish["possible"], [])
        soy = classify_allergens("豆奶", ["大豆卵磷脂", "大豆酸奶"])
        self.assertEqual(soy["contains"], ["大豆"])
        self.assertEqual(soy["possible"], [])

    def test_generic_sauces_flavors_and_flour_remain_possible(self):
        label = classify_allergens("牛奶味饮料", ["蒸鱼豉油", "蚝油", "面粉"])
        self.assertEqual(label["contains"], [])
        self.assertEqual(label["possible"], ["麸质谷物", "大豆", "乳及乳制品", "软体动物"])
        self.assertTrue(label["unknown"])

    def test_unverified_or_negative_label_is_never_an_absence_claim(self):
        for result in (classify_allergens("", []), classify_allergens("无花生", ["不含有鸡蛋"])):
            self.assertEqual(result["contains"], [])
            self.assertEqual(result["possible"], [])
            self.assertTrue(result["unknown"])
            self.assertIn("交叉接触情况未核实", result["note"])


if __name__ == "__main__":
    unittest.main()
