import math
import unittest

from backend.formulas import meal_totals, number, parse_meal, training_stats
from backend.store import FOODS, FOOD_MAP


class Calculations(unittest.TestCase):
    def test_partial_chinese_meal_flags_unmatched_food(self):
        result = parse_meal('150克米饭和未知菜肴', FOODS)
        self.assertEqual([(i['name'],i['grams']) for i in result['items']], [('米饭',150)])
        self.assertIn('未匹配', result['message'])

    def test_household_measure_is_explicit_estimate(self):
        result = parse_meal('鸡蛋2个', FOODS)
        self.assertEqual(result['items'][0]['grams'], 100)
        self.assertIn('估算', result['message'])

    def test_unknown_food_returns_no_data(self):
        self.assertEqual(parse_meal('黑椒菌菇拼盘', FOODS)['items'], [])

    def test_mixed_meal_aggregates_all_items(self):
        rice = next(f for f in FOODS if f['name']=='米饭')
        egg = next(f for f in FOODS if f['name']=='鸡蛋')
        totals = meal_totals([{'foodId':rice['id'],'grams':200},{'foodId':egg['id'],'grams':50}], FOOD_MAP)
        self.assertEqual(totals['kcal'], 303.5)
        self.assertEqual(totals['protein'], 11.5)

    def test_strength_estimate_has_defined_domain(self):
        self.assertEqual(training_stats(80,3,1,True), (240,80))
        self.assertEqual(training_stats(80,3,11,True), (2640,None))
        self.assertEqual(training_stats(80,3,5,False), (0,None))
        self.assertEqual(training_stats(0,3,5,True), (0,None))

    def test_invalid_numbers_are_rejected(self):
        for v in (math.nan,math.inf,True,0,-1,'无'):
            with self.subTest(v=v), self.assertRaises(ValueError):
                number(v,'数值',1,10)


if __name__=='__main__':
    unittest.main()
