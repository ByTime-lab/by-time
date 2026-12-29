"""Daily, calendar and activity views must agree after a correction or undo."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import activity_trends, diary_guard, diary_records, diary_targets, journal, meal_changes, meal_plans
from backend.store import Store


def ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


class NutritionTrace(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder / "test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def change(self, method, ident=None, **fields):
        data = dict(requestId=str(uuid4()), journalVersion=diary_guard.journal_version(self.db, 2), **fields)
        with self.db:
            return meal_changes.change(self.store, self.db, 2, method, ident, data)

    def rice(self, day, grams):
        return dict(date=day, name="午餐", dishes=[dict(name="米饭", amountSource="weighed",
                    portionGrams=grams, items=[dict(foodId=1, grams=grams)])])

    def mark(self, *days):
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO meal_days VALUES(2,?)", [(d,) for d in days])

    def window(self, end, days):
        meals = self.store.records(self.db, 2, "meals")
        return journal.energy_days(self.db, 2, meals, end, days)

    def check(self, anchor):
        before = self.db.total_changes
        whole = self.window(ago(0), 85)
        windows = journal.nutrition_trends(whole)
        same = next(d for d in whole if d["date"] == anchor)
        for span in (1, 7, 14, 28):
            entries = self.window(anchor, span)
            self.assertEqual(same, entries[-1])
            stats = windows[anchor][str(span)]
            self.assertEqual(stats, journal.nutrition_trends(entries)[anchor][str(span)])
            if span == 14:
                continue
            report = activity_trends.report(self.store, self.db, 2, anchor, span)
            self.assertEqual(stats["valid"]["kcal"], report["summary"]["validKcalDays"])
            self.assertEqual(stats["mean"]["kcal"], report["summary"]["averageKcal"])
            for field in ("actual", "targets", "remaining", "reserved", "available", "targetMode"):
                self.assertEqual(report["rows"][-1]["nutrition"][field], same["budget"][field])
            self.assertNotIn("米饭", str(report))
            self.assertNotIn("mealId", str(report))
            self.assertNotIn("米饭", str(stats))
        self.assertEqual(self.db.total_changes, before)
        return same

    def test_historical_targets_receipt_and_reserved_meal_survive_edit_and_undo(self):
        anchor = ago(5)
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, ago(42), dict(kcal=2000, protein=115, carbs=280, fat=70))
            diary_records.apply_targets(self.store, self.db, 2, ago(7), dict(kcal=2200, protein=138))
            diary_records.apply_targets(self.store, self.db, 2, ago(4), dict(kcal=2400, fat=85))
            self.store.write(self.db, 2, "profile", "PUT", None, dict(energyTarget=2600, fatTarget=90))
            meal_plans.set_plan(self.db, 2, anchor, "dinner", dict(status="planned", items=[dict(foodId=15, grams=560)]))
        original = self.change("POST", **self.rice(anchor, 200))
        self.mark(anchor)
        first = self.check(anchor)
        self.assertEqual(first["targets"], dict(kcal=2200, protein=138, carbs=280, fat=70))
        self.assertEqual({k:v["date"] for k,v in first["targetEvidence"].items()},
                         dict(kcal=ago(7), protein=ago(7), carbs=ago(42), fat=ago(42)))
        self.assertEqual((first["known"]["kcal"], first["budget"]["reserved"]["kcal"],
                          first["budget"]["available"]["kcal"]), (232,700,1268))
        corrected = self.change("PUT", original["id"], revision=original["revision"], **self.rice(anchor, 150))
        second = self.check(anchor)
        self.assertFalse(second["completed"])
        self.assertEqual(second["targetEvidence"], first["targetEvidence"])
        self.assertEqual(second["known"]["kcal"], 174)
        self.assertEqual(second["budget"]["remaining"]["kcal"], 2026)
        self.assertEqual(second["budget"]["available"]["kcal"], 1326)
        self.change("UNDO", confirm=True, undo=corrected["undo"])
        restored = self.check(anchor)
        self.assertNotEqual(restored["revision"], first["revision"])
        self.assertEqual(restored["budget"], first["budget"])
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, ago(7), dict(kcal=2180, fat=75))
        changed = self.check(anchor)
        self.assertEqual(changed["targets"], dict(kcal=2180, protein=138, carbs=280, fat=75))
        self.assertEqual(changed["targetEvidence"]["fat"]["date"], ago(7))
        self.assertEqual(changed["budget"]["available"]["kcal"], 1248)
        self.assertEqual(self.window(ago(0), 1)[-1]["target"], 2600)

    def test_zero_and_partial_labels_have_per_nutrient_denominators(self):
        for index, label in enumerate([dict(kcal=0, fat=0), dict(kcal=31.43, protein=1.1, fat=.8), dict(kcal=120.34, fat=1)]):
            self.change("POST", date=ago(index), name="加餐", labelValues=label, labelSource="标签",
                        dishes=[dict(name="样例饮料", items=[])])
        self.change("POST", date=ago(3), name="晚餐", dishes=[dict(name="样例待补", items=[])])
        self.change("POST", **self.rice(ago(5), 100))
        self.mark(*[ago(n) for n in range(4)])
        self.check(ago(0))
        window = self.window(ago(0), 28)
        stats = journal.nutrition_trends(window)[ago(0)]
        self.assertEqual(stats["7"]["recordedDays"], 5)
        self.assertEqual(stats["7"]["valid"], dict(kcal=3, protein=1, fat=3, carbs=0))
        self.assertEqual(stats["7"]["mean"], dict(kcal=50.59, protein=1.1, fat=.6, carbs=None))
        self.assertEqual(stats["1"]["mean"], dict(kcal=0, protein=None, fat=0, carbs=None))
        self.assertEqual(stats["28"], stats["7"])
        self.assertIsNone(window[-2]["targetEvidence"]["kcal"])
        self.assertEqual(window[-2]["nutrientStatus"]["kcal"], "unknown")
        self.assertEqual(window[-3]["nutrientStatus"]["protein"], "unknown")

    def test_no_historical_targets_in_automatic_mode_and_no_free_text_source(self):
        with self.db:
            journal.write_target(self.db, 2, ago(22), 2090, "合成内部注解")
            journal.write_target(self.db, 1, ago(22), 2230, "演示目标")
            diary_targets.set_mode(self.db, 2, ago(20), "自动")
        self.change("POST", **self.rice(ago(3), 120))
        self.mark(ago(3))
        row = self.check(ago(3))
        self.assertEqual(row["targetMode"], "自动")
        self.assertEqual(row["targetEvidence"], dict.fromkeys(("kcal","protein","carbs","fat")))
        self.assertIsNone(row["budget"]["available"]["kcal"])
        before = self.window(ago(21), 1)[0]
        self.assertEqual(before["targetEvidence"]["kcal"]["date"], ago(22))
        self.assertNotIn("合成内部注解", str(before))
        self.assertEqual(before["targets"]["kcal"], 2090)
        self.assertEqual(before["targetEvidence"]["kcal"]["source"], "已保存目标")

    def test_upper_limit_delta_needs_complete_energy_and_historical_evidence(self):
        with self.db:
            diary_records.apply_targets(self.store, self.db, 2, ago(2), dict(kcal=2000))
        self.change("POST", date=ago(1), name="午餐", labelValues=dict(kcal=2200.01),
                    labelSource="标签", dishes=[dict(name="样例午餐", items=[])])
        self.change("POST", **self.rice(ago(0), 150))
        rows = self.window(ago(0), 4)
        self.assertEqual([item["aboveKcal"] for item in rows], [None, None, .01, 0])
        self.change("POST", date=ago(1), name="晚餐", dishes=[dict(name="待补晚餐", items=[])])
        self.assertIsNone(self.window(ago(1), 1)[0]["aboveKcal"])

    def test_original_meal_links_report_known_fields_only_and_no_user_text(self):
        label = self.change("POST", date=ago(3), name="早餐", labelValues=dict(kcal=0,fat=0),
                            labelSource="标签", dishes=[dict(name="测试样例饮料", items=[])])
        rice = self.change("POST", **self.rice(ago(3), 100))
        missing = self.change("POST", date=ago(3), name="早餐", dishes=[dict(name="测试菜品名称", items=[])])
        self.change("POST", **self.rice(ago(8), 200))
        history = self.window(ago(0), 7)
        result = journal.nutrition_chart(history, self.store.records(self.db, 2, "meals"))
        self.assertEqual(result["trends"], journal.nutrition_trends(history))
        sources = result["sources"]
        self.assertEqual(set(sources), {str(m["id"]) for m in (label, rice, missing)})
        self.assertEqual(sources[str(label["id"])]["actual"], dict(kcal=0, fat=0, protein=None, carbs=None))
        self.assertTrue(sources[str(label["id"])]["complete"]["kcal"])
        self.assertFalse(sources[str(label["id"])]["complete"]["carbs"])
        self.assertFalse(any(v is not None for v in sources[str(missing["id"])]["actual"].values()))
        self.assertEqual(sources[str(rice["id"])]["actual"]["kcal"], 116)
        self.assertNotIn("测试", str(result))
        self.assertNotIn("米饭", str(result))
