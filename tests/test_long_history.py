"""Real temporary SQLite histories. Count reads instead of timing the CI machine."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import diary_targets, journal, meal_changes, next_meal
from backend.store import Store, classify_allergens


class LongHistory(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "history.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.days = [(date.today() - timedelta(days=n)).isoformat() for n in reversed(range(1, 91))]

    def add(self, index, food=1, photo=False):
        item = dict(name="合成拼盘", items=[dict(foodId=food, grams=85 + index)])
        if photo:
            item = dict(name=item["name"], portionGrams=85 + index, amountSource="photo", weightBasis="estimate",
                        ingredients=[dict(name="牛奶", foodId=4, ratio=100)])
        self.store.write(self.db, 2, "meals", "POST", None,
                         dict(date=self.days[index], name="早餐", dishes=[item]))

    def test_effective_dates_and_preview_tokens_stay_exact(self):
        db, days = self.db, self.days
        for i in (2, 7, 15, 16, 20, 39, 57, 81, 87):
            self.add(i)
            self.add(i, 3)
            db.execute("INSERT INTO meal_days VALUES(2,?)", (days[i],))
        journal.write_target(db, 2, days[3], 1700, "升级时的目标")
        journal.write_target(db, 2, days[25], 2123, "手动")
        journal.write_target(db, 1, days[50], 1996, "手动")
        db.execute("INSERT INTO meal_macro_targets VALUES(2,?,100,250,65)", (days[6],))
        db.execute("INSERT INTO meal_macro_targets VALUES(2,?,100,250,65)", (days[31],))
        db.execute("INSERT INTO meal_macro_confirmations VALUES(2,?)", (days[31],))
        db.execute("INSERT INTO meal_macro_targets VALUES(2,?,140,235,71)", (days[83],))
        db.executemany("INSERT INTO diary_target_coverage VALUES(2,?)", [(d,) for d in days[15:]])
        db.executemany("INSERT INTO diary_macro_changes VALUES(2,?,?,?)",
                       [(days[16], "carbs", 200), (days[56], "fat", 82), (days[83], "carbs", 233)])
        diary_targets.set_mode(db, 2, days[37], "自动")
        diary_targets.set_mode(db, 2, days[48], "固定")
        meals = self.store.records(db, 2, "meals")
        for stamp in (None, "test-authorization-change"):
            if stamp:
                db.execute("INSERT OR REPLACE INTO diary_grant_stamps VALUES(2,?)", (stamp,))
            expected = [journal.energy_days(db, 2, meals, d, 1)[0] for d in days]
            self.assertIsNone(expected[15]["target"])
            self.assertEqual(expected[48]["targets"]["carbs"], 250)
            self.assertEqual(expected[57]["targets"]["fat"], 82)
            self.assertEqual(expected[-1]["targets"]["carbs"], 233)
            count = 0

            def trace(sql):
                nonlocal count
                if sql.lstrip().upper().startswith(("SELECT", "WITH")):
                    count += 1

            db.set_trace_callback(trace)
            try:
                observed = journal.energy_days(db, 2, meals, days[-1], len(days))
            finally:
                db.set_trace_callback(None)
            self.assertEqual(expected, observed)
            self.assertLessEqual(count, 90)  # One window with ten distinct configuration changes.
            self.assertEqual(journal.energy_days(db, 2, meals, days[-1], 28), observed[-28:])
            self.assertEqual(meal_changes.day_revision(db, 2, days[21]), observed[21]["revision"])
        self.assertIsNot(observed[-1]["targets"], observed[-2]["targets"])

    def test_one_window_does_not_read_every_day_separately(self):
        db, days = self.db, self.days
        count = 0

        def trace(sql):
            nonlocal count
            if sql.lstrip().upper().startswith(("SELECT", "WITH")):
                count += 1

        db.set_trace_callback(trace)
        try:
            result = journal.energy_days(db, 2, [], days[-1], 28)
        finally:
            db.set_trace_callback(None)
        self.assertEqual(len(result), 28)
        self.assertLessEqual(count, 15)

    def test_repeat_ingredients_do_not_mix_sources_or_mutable_results(self):
        for i in range(15):
            self.add(i, 4)
        self.add(15, 3)
        self.add(16, 4, photo=True)
        with patch("backend.store.classify_allergens", wraps=classify_allergens) as classify:
            meals = self.store.records(self.db, 2, "meals")
            dishes = [meal["dishes"][0] for meal in meals]
            hints = [dish["allergen_info"] for dish in dishes]
            self.assertTrue(hints[0]["contains"])
            self.assertNotEqual(hints[0], hints[15])
            self.assertFalse(hints[16]["contains"])
            self.assertEqual(hints[0]["contains"], hints[16]["possible"])
            self.assertNotEqual(dishes[0]["totals"], dishes[1]["totals"])
            self.assertIsNot(dishes[0]["totals"], meals[0]["totals"])
            hints[0]["contains"].clear()
            self.assertTrue(hints[1]["contains"])
            self.assertEqual(classify.call_count, 3)
            self.store.records(self.db, 2, "meals")
            self.assertEqual(classify.call_count, 6)
