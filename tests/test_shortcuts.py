"""Hints require repeated, still-present evidence on different days of a disposable diary."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import canteen, diary_guard, meal_changes, shortcuts, workout_import
from backend.store import EXERCISES, Store, day


TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
OLDER = (date.today() - timedelta(days=2)).isoformat()
PRICE = dict(yuanPerUnit=2, unitGrams=50)


class Shortcuts(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "isolated.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def read(self, uid=2):
        return shortcuts.read(self.db, uid)

    def item(self, key):
        return next(i for i in self.read()["items"] if i["key"] == key)

    def act(self, key, action="accept", uid=2, **extra):
        payload = dict(key=key, action=action, confirm=True, revision=self.read(uid)["revision"])
        with self.db:
            return shortcuts.change(self.db, uid, {**payload, **extra})

    def intake(self, when, amount=6, *, protein=17, price=PRICE, rice=False):
        pricing = {**price, **(dict(riceGramsPerBowl=160) if rice else {})}
        body = dict(date=when, name="午餐", requestId=str(uuid4()), journalVersion=diary_guard.journal_version(self.db, 2),
                    shortcutHints=dict(pricing=pricing, amounts=[amount], reportedProtein=protein),
                    dishes=[dict(name="豆腐", items=[dict(foodId=9, grams=150)], portionGrams=150, amountSource="estimate")])
        if rice:
            body["shortcutHints"]["riceBowls"] = .5
            body["dishes"].append(dict(name="米饭", items=[dict(foodId=1, grams=80)], portionGrams=80, amountSource="estimate"))
        with self.db:
            return meal_changes.change(self.store, self.db, 2, "POST", None, body), body

    def preview(self, text, **kwargs):
        return workout_import.preview_request(dict(kind="actual", text=text, **kwargs), EXERCISES)

    def workout(self, when, text="卧推 135磅 5次×3组", kind="actual"):
        preview = workout_import.preview_request(dict(kind=kind, text=text), EXERCISES)
        data = dict(kind=kind, date=when, rows=preview["rows"], confirm=True, requestId=str(uuid4()),
                    shortcutHints=preview.get("shortcutHints", []))
        with self.db:
            return workout_import.apply_batch(self.db, 2, data, self.store, day), data

    def test_price_and_protein_have_different_units_and_only_repeated_days_propose(self):
        result = canteen.weigh(dict(pricing=PRICE, dishes=[dict(yuan=6)], reportedProtein=17))
        self.assertEqual((result["dishGrams"], result["reportedProtein"]), (150, 17))
        first, body = self.intake(YESTERDAY, rice=True)
        with self.db:
            again = meal_changes.change(self.store, self.db, 2, "POST", None, body)
        self.assertTrue(again["replayed"])
        self.intake(YESTERDAY, rice=True)
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.assertIsNone(self.item("rice")["suggestion"])
        self.assertIsNone(self.item("canteen")["saved"])
        with self.assertRaises(ValueError):
            self.act("canteen")
        second, _ = self.intake(TODAY, rice=True)
        pricing = self.item("canteen")["suggestion"]
        self.assertEqual(pricing["value"], PRICE)
        self.assertEqual(pricing["dates"], [TODAY, YESTERDAY])
        self.assertEqual(self.item("rice")["suggestion"]["value"], 160)
        self.assertNotIn("reportedProtein", str(self.read()))
        self.assertIsNone(self.item("canteen")["saved"])
        self.assertNotIn("canteenPrice", self.store.read_profile(self.db, 2))
        self.assertEqual(shortcuts.comparison(self.db, 2, second["id"])["reportedProtein"], 17)
        self.assertIsNone(shortcuts.comparison(self.db, 1, first["id"]))
        actual = self.store.records(self.db, 2, "meals", TODAY, TODAY)[0]
        self.assertEqual(actual["totals"]["protein"], 14.23)
        self.assertNotIn("reportedProtein", str(actual))

    def test_confirm_only_after_repetition_restore_or_edit_separately_and_block_old_forms(self):
        self.intake(YESTERDAY)
        self.intake(TODAY)
        original = self.read()
        version = original["revision"]
        changes = self.db.total_changes
        self.assertEqual(original, self.read())
        self.assertEqual(self.db.total_changes, changes)
        with self.assertRaises(ValueError):
            self.act("canteen", confirm=False)
        with self.assertRaises(ValueError):
            self.act("canteen", uid=1, revision=version)
        self.act("canteen")
        saved = self.item("canteen")["saved"]
        self.assertEqual(saved["value"], PRICE)
        self.assertEqual(saved["updated"], TODAY)
        self.assertTrue(saved["source"])
        self.assertIsNone(self.item("canteen")["suggestion"])
        with self.assertRaises(ValueError):
            self.act("canteen", "reset", revision=version)
        self.act("canteen", "edit", value=dict(yuanPerUnit=2.5, unitGrams=100))
        self.assertEqual(self.item("canteen")["saved"]["value"]["unitGrams"], 100)
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.act("canteen", "reset")
        self.assertIsNone(self.item("canteen")["saved"])
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.assertNotIn("canteenPrice", self.store.read_profile(self.db, 2))

    def test_invalid_protein_or_price_rolls_back_entire_meal_and_retry(self):
        for bad in (None, True, -1, "15", 9.001, 2010):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                self.intake(TODAY, protein=bad)
        with self.assertRaises(ValueError):
            self.intake(TODAY, amount=8)
        self.assertEqual(self.store.records(self.db, 2, "meals", TODAY, TODAY), [])
        self.assertIsNone(self.db.execute("SELECT 1 FROM shortcut_prices").fetchone())
        result, body = self.intake(TODAY, protein=0)
        self.assertEqual(shortcuts.comparison(self.db, 2, result["id"])["reportedProtein"], 0)
        body["shortcutHints"]["reportedProtein"] = 17
        with self.assertRaises(ValueError), self.db:
            meal_changes.change(self.store, self.db, 2, "POST", None, body)
        self.assertEqual(len(self.store.records(self.db, 2, "meals", TODAY, TODAY)), 1)

    def test_only_standard_single_dish_gets_a_portion_and_price_preview_never_records_payment(self):
        self.intake(YESTERDAY, rice=True)
        self.assertIsNone(self.item("portion")["suggestion"])
        self.intake(TODAY)
        proposed = self.item("portion")["suggestion"]["value"]
        self.assertEqual(proposed, dict(foodId=9, grams=150, name="豆腐"))
        self.act("portion")
        before = self.db.total_changes
        value = canteen.weigh(dict(pricing=PRICE, usualGrams=proposed["grams"]))
        self.assertEqual(value, dict(estimatedYuan=6, usualGrams=150))
        self.assertEqual(self.db.total_changes, before)
        value = canteen.weigh(dict(pricing=dict(yuanPerUnit=2.5, unitGrams=100), usualGrams=125))
        self.assertEqual(value, dict(estimatedYuan=3.13, usualGrams=125))
        for invalid in (dict(dishes=[]), dict(riceBowls=1), dict(reportedProtein=7), dict(usualGrams=True)):
            with self.assertRaises(ValueError):
                canteen.weigh({**dict(pricing=PRICE, usualGrams=125), **invalid})
        self.act("portion", "edit", value={**proposed, "grams":125})
        self.assertEqual(self.item("portion")["saved"]["value"]["grams"], 125)
        for invalid in (dict(name="任意输入"), dict(name="米饭",foodId=1), dict(grams=0), dict(grams=True)):
            with self.assertRaises(ValueError):
                self.act("portion", "edit", value={**proposed,**invalid})

    def test_unrelated_same_weight_dishes_or_arbitrary_text_never_generate_portion(self):
        self.intake(YESTERDAY)
        def other(name, food_id):
            body = dict(date=TODAY, name="晚餐", requestId=str(uuid4()),
                        journalVersion=diary_guard.journal_version(self.db, 2),
                        shortcutHints=dict(pricing=PRICE, amounts=[6]),
                        dishes=[dict(name=name, items=[dict(foodId=food_id, grams=150)],
                                     portionGrams=150, amountSource="estimate")])
            with self.db:
                return meal_changes.change(self.store, self.db, 2, "POST", None, body)
        other("临时标记", 9)
        self.assertIsNone(self.item("portion")["suggestion"])
        self.assertNotIn("临时标记", str(self.read()))
        other("米饭", 1)
        self.assertIsNone(self.item("portion")["suggestion"])
        self.assertEqual(self.item("canteen")["suggestion"]["value"], PRICE)

    def test_undo_restores_local_comparison_and_prevents_stale_acceptance(self):
        m, _ = self.intake(YESTERDAY, rice=True)
        self.intake(TODAY, rice=True)
        revision = self.read()["revision"]
        def write(method, rec, **extra):
            with self.db:
                data = dict(requestId=str(uuid4()), journalVersion=diary_guard.journal_version(self.db, 2), **extra)
                return meal_changes.change(self.store, self.db, 2, method, rec, data)
        removed = write("DELETE", m["id"], revision=m["revision"])
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.assertIsNone(shortcuts.comparison(self.db, 2, m["id"]))
        restored = write("UNDO", None, confirm=True, undo=removed["undo"])
        compare = shortcuts.comparison(self.db, 2, restored["id"])
        self.assertEqual((compare["reportedProtein"], compare["dishGrams"], compare["riceGrams"]), (17, 150, 80))
        self.assertEqual(self.item("canteen")["suggestion"]["value"], PRICE)
        with self.assertRaises(ValueError):
            self.act("canteen", revision=revision)
        changed = write("PUT", restored["id"], date=YESTERDAY, name="午餐", revision=restored["revision"],
                        dishes=[dict(name="豆腐", items=[dict(foodId=9, grams=100)], portionGrams=100)])
        self.assertIsNone(shortcuts.comparison(self.db, 2, changed["id"]))
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.assertIsNotNone(write("UNDO", None, confirm=True, undo=changed["undo"])["revision"])
        self.assertEqual(shortcuts.comparison(self.db, 2, changed["id"])["reportedProtein"], 17)

    def test_contradictory_or_expired_evidence_is_not_reused(self):
        self.intake((date.today()-timedelta(days=56)).isoformat())
        self.intake(YESTERDAY)
        self.assertIsNone(self.item("canteen")["suggestion"])
        self.intake(TODAY)
        stale = self.read()["revision"]
        self.intake(TODAY, amount=9, price=dict(yuanPerUnit=3, unitGrams=50))
        self.assertIsNone(self.item("canteen")["suggestion"])
        with self.assertRaises(ValueError):
            self.act("canteen", revision=stale)
        self.workout(YESTERDAY)
        self.workout(TODAY, text="卧推 50公斤 3组×8次")
        self.assertIsNone(self.item("unit")["suggestion"])
        self.assertIsNone(self.item("notation")["suggestion"])
        self.assertEqual(self.item("equipment")["suggestion"]["value"], "杠铃")
        self.act("equipment")
        for invalid in ("任意自由文字", None, "未知", ["杠铃"]):
            with self.assertRaises(ValueError):
                self.act("equipment", "edit", value=invalid)
        self.act("equipment", "edit", value="哑铃")
        self.assertEqual(self.item("equipment")["saved"]["value"], "哑铃")

    def test_import_previews_plans_and_retries_do_not_count_as_training_days(self):
        before = self.db.total_changes
        for _ in range(3):
            self.preview("卧推 135磅 5次×3组")
        self.assertEqual(before, self.db.total_changes)
        self.workout(OLDER, kind="plan")
        saved, data = self.workout(YESTERDAY)
        with self.db:
            self.assertTrue(workout_import.apply_batch(self.db, 2, data, self.store, day)["alreadyImported"])
        for key in ("unit", "notation", "equipment"):
            self.assertIsNone(self.item(key)["suggestion"])
        self.workout(TODAY)
        for key, v in (("unit","lb"), ("notation","reps"), ("equipment","杠铃")):
            self.assertEqual(self.item(key)["suggestion"]["value"], v)
        with self.db:
            self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (saved["ids"][0],))
        for key in ("unit", "notation", "equipment"):
            self.assertIsNone(self.item(key)["suggestion"])

    def test_shorthand_respects_explicit_units_and_does_not_reinterpret_standard_text(self):
        shortcut = {"unit":"lb", "notation":"reps"}
        result = self.preview("卧推 135 / 5 / 3", shortcut=shortcut)
        row, = result["rows"]
        self.assertEqual((row["weight"], row["sets"], row["reps"]), (61.23, 3, 5))
        self.assertTrue(result["shortcutLines"])
        row, = self.preview("卧推 60公斤 3×5", shortcut=shortcut)["rows"]
        self.assertEqual((row["weight"], row["sets"], row["reps"]), (60, 3, 5))
        for invalid in (None, {}, {"unit":"lb"}, {"notation":"reps","unit":"公斤"}, {"unit":"kg","notation":"sets","x":3}):
            with self.assertRaises(ValueError):
                self.preview("卧推 135 / 5 / 3", shortcut=invalid)
        for invalid in ("卧推 135 / 5 / 3", "卧推 135 / 0 / 3", "卧推 135 / 5 / 0", "未知 135 / 5 / 3"):
            with self.assertRaises(ValueError):
                self.preview(invalid)
        for text in ("90/90转髋", "卧推 60公斤 5/5/4", "窄距卧推 45公斤 3×6（90秒）"):
            self.assertEqual(self.preview(text)["rows"], self.preview(text, shortcut=shortcut)["rows"])
        first = self.preview("卧推 135 / 3 / 5", shortcut=dict(unit="lb", notation="sets"))
        self.assertEqual((first["rows"][0]["weight"], first["shortcutHints"][0]["notation"]), (61.23, "sets"))

    def test_split_sets_require_multiple_actual_days_and_hints_are_guarded(self):
        preview = self.preview("卧推 60公斤 3组×5次")
        data = dict(kind="actual", date=YESTERDAY, rows=preview["rows"], confirm=True, requestId=str(uuid4()),
                    shortcutHints=preview["shortcutHints"], individualSets=True)
        with self.db:
            first = workout_import.apply_batch(self.db, 2, data, self.store, day)
        self.assertEqual(first["created"], 3)
        self.assertIsNone(self.item("unit")["suggestion"])
        with self.assertRaises(ValueError), self.db:
            workout_import.apply_batch(self.db, 2, dict(data, shortcutHints=[]), self.store, day)
        data["date"] = TODAY
        data["requestId"] = str(uuid4())
        for invalid in ({"raw":"不应保存"}, ["公斤"], [True], [dict(preview["shortcutHints"][0], unit="文字")]):
            with self.assertRaises(ValueError), self.db:
                workout_import.apply_batch(self.db, 2, dict(data, shortcutHints=invalid), self.store, day)
        data["rows"][0]["weight"] = 65
        with self.db:
            workout_import.apply_batch(self.db, 2, data, self.store, day)
        self.assertIsNone(self.item("unit")["suggestion"])
        self.workout(TODAY, text="卧推 65公斤 3×5")
        self.assertEqual(self.item("notation")["suggestion"]["value"], "sets")
        self.assertEqual(self.item("unit")["suggestion"]["value"], "kg")
