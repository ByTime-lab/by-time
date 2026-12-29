"""One ledger for meal planning, history and confirmed intake. Disposable data only."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from backend import activity_trends, daily_tasks, diary_records, diary_targets, journal, meal_changes, meal_plans, next_meal, nutrition_totals
from backend.store import Store


DAY = date.today().isoformat()
PAST = (date.today() - timedelta(days=1)).isoformat()
FUTURE = (date.today() + timedelta(days=1)).isoformat()
TARGET = dict(kcal=2200, protein=140, carbs=240, fat=80)
ACTUAL = dict(kcal=800, protein=50, carbs=105, fat=20)
ZERO = dict.fromkeys(TARGET, 0)
MISSING = dict.fromkeys(TARGET)


def fish(grams):
    return [dict(foodId=15, grams=grams)]


class MealBudgetTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(folder / "sample.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, dict(
                energyTarget=2200, proteinTarget=140, carbsTarget=240, fatTarget=80))

    def write(self, values=ACTUAL, *, day=DAY, slot="早餐", source="实测", rec=None):
        data = dict(name=slot, date=day, dishes=[dict(name="样例菜品", items=[])])
        if values is not None:
            data.update(labelValues=values, labelSource=source)
        with self.db:
            return self.store.write(self.db, 2, "meals", "PUT" if rec else "POST", rec, data)["id"]

    def change(self, action, key="dinner", **fields):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return meal_plans.change(self.store, self.db, 2, dict(
                date=DAY, key=key, action=action, confirm=True, **fields))

    def plan(self, key="dinner"):
        return next(row for row in meal_plans.display(self.db, 2)
                    if (row["date"], row["key"]) == (DAY, key))

    def meals(self, day=DAY):
        return self.store.records(self.db, 2, "meals", day, day)

    def advice(self, *, day=DAY, **options):
        return next_meal.recommend(self.db, 2, day, self.meals(day), **options)

    def ledger(self, day=DAY):
        daily = self.store.state(self.db, 2, day)["energyDay"]
        for days in (1, 7, 28):
            window = journal.energy_days(self.db, 2, self.meals(day), day, days)[-1]
            self.assertEqual(daily["budget"], window["budget"])
        self.assertEqual(daily["budget"], self.advice(day=day)["budget"])
        return daily["budget"]

    def test_reserve_then_eat_adjusted_portion_exactly_once(self):
        self.write()
        self.change("add", items=fish(560))
        plan = self.plan()
        advice = self.advice(slot="午餐")
        self.assertEqual(advice["remaining"]["kcal"], 1400)
        self.assertEqual(advice["available"]["kcal"], 700)
        self.assertTrue(advice["suggestions"])
        for suggestion in advice["suggestions"]:
            self.assertLessEqual(suggestion["nutrients"]["kcal"], 700)
        first = self.ledger()
        self.assertEqual(first["actual"], ACTUAL)
        self.assertEqual(first["targets"], TARGET)
        self.assertEqual(first["remaining"], nutrition_totals.balance(TARGET, ACTUAL))
        self.assertEqual(first["reserved"], {k: plan["totals"][k] for k in TARGET})
        self.assertEqual(first["available"], nutrition_totals.balance(first["remaining"], first["reserved"]))
        self.assertEqual([p["key"] for p in first["plans"]], ["dinner"])
        receipt = dict(token=plan["token"], items=fish(520))
        self.change("eat", **receipt)
        self.assertTrue(self.change("eat", **receipt)["replayed"])
        second = self.ledger()
        self.assertEqual(second["actual"]["kcal"], 1450)
        self.assertEqual(second["actual"], nutrition_totals.summarize(self.meals())["known"])
        self.assertEqual(second["reserved"], ZERO)
        self.assertEqual(second["remaining"], nutrition_totals.balance(TARGET, second["actual"]))
        self.assertEqual(second["available"], second["remaining"])
        self.assertEqual(second["available"]["kcal"], 750)

    def test_explicit_replacement_releases_only_its_slot(self):
        self.write()
        self.change("add", items=fish(560))
        self.change("add", "lunch", items=fish(560))
        ordinary = self.advice(slot="晚餐")
        self.assertFalse(ordinary["suggestions"])
        self.assertEqual(ordinary["status"], "reserved")
        preview = self.advice(slot="晚餐", replace="dinner")
        self.assertEqual(preview["remaining"]["kcal"], 1400)
        self.assertEqual(preview["available"]["kcal"], 700)
        self.assertEqual(preview["budget"]["released"]["totals"]["kcal"], 700)
        self.assertEqual([p["key"] for p in preview["budget"]["plans"]], ["lunch"])
        self.assertEqual(self.ledger()["available"]["kcal"], 0)
        request = dict(token=preview["replacementToken"], items=fish(400), requestId=str(uuid4()))
        self.change("replace", **request)
        self.assertTrue(self.change("replace", **request)["replayed"])
        self.assertEqual(self.ledger()["available"]["kcal"], 200)
        self.assertEqual(len(self.meals()), 1)
        with self.assertRaises(ValueError):
            self.change("replace", **{**request, "items": fish(410)})
        with self.assertRaises(ValueError):
            self.change("replace", **{**request, "requestId": str(uuid4())})

    def test_previews_are_read_only_and_never_reserved(self):
        self.write()
        with self.db:
            meal_plans.set_plan(self.db, 2, DAY, "breakfast", dict(status="done", items=fish(100)))
            meal_plans.set_plan(self.db, 2, DAY, "lunch", dict(status="skipped", items=fish(200)))
            meal_plans.set_plan(self.db, 2, PAST, "dinner", dict(status="planned", items=fish(300)))
            meal_plans.set_plan(self.db, 2, FUTURE, "dinner", dict(status="planned", items=fish(400)))
            meal_plans.set_plan(self.db, 1, DAY, "dinner", dict(status="planned", items=fish(500)))
        before = self.db.total_changes
        for slot in ("早餐", "午餐", "晚餐", "加餐"):
            draft = self.advice(slot=slot)
            self.assertTrue(draft["suggestions"])
            self.assertEqual(draft["reserved"], ZERO)
            self.assertEqual(draft["remaining"], draft["available"])
            self.assertEqual(draft, self.advice(slot=slot))
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(self.ledger(PAST)["reserved"]["kcal"], 375)
        self.assertEqual(self.ledger(FUTURE)["reserved"]["kcal"], 500)
        self.assertEqual(self.ledger()["plans"], [])
        self.assertEqual(self.db.total_changes, before)

    def test_empty_zero_unknown_partial_and_estimated_are_distinct(self):
        self.change("add", items=fish(560))
        empty = self.ledger()
        self.assertEqual(empty["status"], "empty")
        self.assertEqual(empty["actual"], MISSING)
        self.assertEqual(empty["remaining"], MISSING)
        self.assertEqual(empty["available"]["kcal"], 1500)
        rec = self.write(None)
        unknown = self.ledger()
        self.assertEqual(unknown["status"], "unknown")
        self.assertEqual(unknown["actual"], MISSING)
        self.assertEqual(unknown["available"], MISSING)
        self.assertFalse(self.advice()["suggestions"])
        self.write(dict(kcal=0, fat=0), rec=rec)
        partial = self.ledger()
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["actual"], dict(kcal=0, fat=0, protein=None, carbs=None))
        self.assertIsNone(partial["available"]["protein"])
        self.assertEqual(partial["available"]["kcal"], 1500)
        self.assertEqual(partial["available"]["fat"], 57.6)
        self.write(ZERO, rec=rec)
        exact = self.ledger()
        self.assertEqual(exact["status"], "complete")
        self.assertFalse(exact["completed"])
        self.assertEqual(exact["actual"], ZERO)
        self.assertEqual(exact["remaining"], TARGET)
        self.write(ACTUAL, rec=rec, source="估算")
        estimate = self.ledger()
        self.assertEqual(estimate["status"], "estimated")
        self.assertEqual(estimate["actual"], ACTUAL)
        self.write(dict(kcal=200), slot="午餐")
        mixed = self.ledger()
        self.assertTrue(mixed["estimated"])
        self.assertEqual(mixed["status"], "partial")
        self.assertEqual(mixed["actual"]["protein"], 50)
        self.assertIsNone(mixed["remaining"]["protein"])
        self.assertIsNone(mixed["available"]["protein"])
        self.assertEqual(mixed["knownRemaining"]["protein"], 90)
        self.assertEqual(mixed["knownAvailable"]["protein"], -33.2)
        self.assertEqual(mixed["available"]["kcal"], 500)

    def test_explicit_zero_and_excess_do_not_bypass_reservations(self):
        self.write(dict(kcal=2222.23, protein=140, fat=89.51, carbs=240))
        self.change("add", items=fish(40))
        budget = self.ledger()
        self.assertEqual(budget["remaining"], dict(kcal=-22.23, protein=0, fat=-9.51, carbs=0))
        self.assertEqual(budget["available"], dict(kcal=-72.23, protein=-8.8, fat=-11.11, carbs=0))
        self.assertFalse(self.advice()["suggestions"])
        self.assertEqual(self.advice()["status"], "target_reached")

    def test_discount_reservations_before_portion_ranking(self):
        self.write()
        self.change("add", items=[dict(foodId=1, grams=700), dict(foodId=2, grams=280)])
        preview = self.advice(slot="午餐")
        self.assertEqual(preview["available"]["kcal"], 126)
        self.assertEqual(preview["available"]["protein"], -15)
        for row in preview["suggestions"]:
            self.assertLessEqual(row["nutrients"]["kcal"], 126)
            self.assertEqual(row["covered"]["protein"], 0)
        self.change("skip", token=self.plan()["token"])
        again = self.advice(slot="午餐")
        self.assertEqual(again["available"]["kcal"], 1400)
        self.assertTrue(any(r["nutrients"]["kcal"] > 126 for r in again["suggestions"]))

    def test_undo_corrections_on_linked_meals_and_deletions(self):
        def edit(method, rec=None, **changes):
            with self.db:
                return meal_changes.change(self.store, self.db, 2, method, rec,
                                           dict(requestId=str(uuid4()), **changes))

        self.write()
        self.change("add", items=fish(560))
        self.change("eat", token=self.plan()["token"], items=fish(520))
        dinner = next(row for row in self.meals() if row["name"] == "晚餐")
        edit("PUT", dinner["id"], revision=dinner["revision"], date=DAY, name="晚餐",
             dishes=[dict(name="清蒸鱼", items=fish(480))])
        corrected = self.ledger()
        self.assertEqual(corrected["actual"]["kcal"], 1400)
        self.assertEqual(corrected["reserved"], ZERO)
        self.assertEqual(corrected["available"]["kcal"], 800)
        dinner = next(row for row in self.meals() if row["name"] == "晚餐")
        deleted = edit("DELETE", dinner["id"], revision=dinner["revision"])
        restored_plan = self.ledger()
        self.assertEqual(restored_plan["actual"], ACTUAL)
        self.assertEqual(restored_plan["reserved"]["kcal"], 700)
        self.assertEqual(restored_plan["available"]["kcal"], 700)
        edit("UNDO", confirm=True, undo=deleted["undo"])
        self.assertEqual(self.ledger(), corrected)

    def test_replayed_diary_apply_updates_one_meal_and_done_menu_once(self):
        self.write()
        def apply(status, value=None):
            plan = dict(status=status, items=fish(560))
            operations = [dict(kind="menu", id="dinner", value=plan)]
            if value is not None:
                operations.append(dict(kind="meal", id="sample-meal",
                                       value=dict(slot="晚餐", dishes=[dict(name="清蒸鱼", items=fish(value))])))
            with self.db:
                diary_records.apply_day(self.store, self.db, 2, DAY, operations, False)
        apply("planned")
        self.assertEqual(self.ledger()["available"]["kcal"], 700)
        for weight in (520, 520, 500):
            apply("done", weight)
            result = self.ledger()
            self.assertEqual(result["mealCount"], 2)
            self.assertEqual(result["actual"]["kcal"], 800 + weight * 1.25)
            self.assertEqual(result["reserved"], ZERO)
            self.assertEqual(result["available"], result["remaining"])
        exported, _ = diary_records.collect(self.store, self.db, 2, DAY, DAY, ["meals"], False)
        self.assertEqual(exported[DAY]["menu", "dinner"], dict(status="done", items=fish(560)))
        self.assertEqual(len(exported[DAY]), 3)

    def test_replace_preserves_time_and_rejects_other_slots_profiles_or_stale_inputs(self):
        values = dict(status="planned", items=fish(560), start="18:30", end="19:10")
        with self.db:
            for uid in (1, 2):
                meal_plans.set_plan(self.db, uid, DAY, "dinner", values)
        for invalid in (dict(slot="午餐", replace="dinner"), dict(slot="晚餐", replace="lunch"),
                        dict(slot="午餐", replace=True), dict(slot="晚餐", replace=[]),
                        dict(replace="dinner")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.advice(**invalid)
        def intent():
            return dict(action="replace", items=fish(400), requestId=str(uuid4()),
                        token=self.advice(slot="晚餐", replace="dinner")["replacementToken"])
        stale = intent()
        with self.assertRaises(ValueError):
            meal_plans.change(self.store, self.db, 1, dict(date=DAY, key="dinner", confirm=True, **stale))
        self.write()
        with self.assertRaises(ValueError):
            self.change(**stale)
        stale = intent()
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, dict(energyTarget=2350))
        with self.assertRaises(ValueError):
            self.change(**stale)
        stale = intent()
        with self.db:
            next_meal.save_preferences(self.db, 2, {"dislikes": ["白菜"]})
        with self.assertRaises(ValueError):
            self.change(**stale)
        self.change(**intent())
        adopted, = self.ledger()["plans"]
        self.assertEqual(adopted["totals"]["kcal"], 500)
        self.assertEqual((adopted["start"], adopted["end"]), ("18:30", "19:10"))
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (DAY,))
        self.assertEqual(self.advice()["status"], "completed")
        with self.assertRaises(ValueError):
            self.advice(slot="晚餐", replace="dinner")

    def test_moved_dinner_requires_fresh_confirmation_without_changing_food_or_export(self):
        menu = dict(status="planned", items=fish(560), start="18:30", end="19:10")
        with self.db:
            meal_plans.set_plan(self.db, 2, DAY, "dinner", menu)
        budget = self.ledger()
        plan = self.plan()
        photo = meal_plans.photo_candidate(self.db, 2, DAY, "晚餐")
        stale = dict(items=fish(400), requestId=str(uuid4()),
                     token=self.advice(slot="晚餐", replace="dinner")["replacementToken"])
        # A different profile, date or meal has no authority over this dinner.
        with self.db:
            for uid, day, key in ((1, DAY, "dinner"), (2, PAST, "dinner"), (2, DAY, "lunch")):
                daily_tasks.update(self.db, uid, day, dict(task=key, clock="19:15"))
        self.assertEqual(self.plan(), plan)
        self.assertEqual(self.advice(slot="晚餐", replace="dinner")["replacementToken"], stale["token"])
        with self.db:
            daily_tasks.update(self.db, 2, DAY, dict(task="dinner", clock="21:10"))
        self.assertEqual(self.ledger(), budget)
        held = self.store.state(self.db, 2, DAY)["energyDay"]
        self.assertNotIn("displayTimes", held)
        self.assertEqual(self.advice()["displayTimes"], {"dinner":"21:10"})
        self.assertNotIn("displayTimes", self.advice(day=PAST))
        self.assertEqual(meal_plans.photo_candidate(self.db, 2, DAY, "晚餐")["start"], "21:10")
        self.assertNotEqual(self.plan()["token"], plan["token"])
        self.assertNotEqual(meal_plans.photo_candidate(self.db, 2, DAY, "晚餐")["token"], photo["token"])
        exported, _ = diary_records.collect(self.store, self.db, 2, DAY, DAY, ["meals"], False)
        self.assertEqual(exported[DAY], {("menu", "dinner"): menu})
        for clock in ("21:10", None):
            with self.db:
                daily_tasks.update(self.db, 2, DAY, dict(task="dinner", clock=clock))
            with self.assertRaises(ValueError):
                self.change("replace", **stale)
            with self.assertRaises(ValueError):
                self.change("eat", token=plan["token"])
        self.assertFalse(self.meals())
        self.assertNotIn("displayTimes", self.advice())
        self.assertEqual(meal_plans.photo_candidate(self.db, 2, DAY, "晚餐")["start"], "18:30")
        again = self.advice(slot="晚餐", replace="dinner")
        self.change("replace", **{**stale, "token": again["replacementToken"]})
        current = self.plan()
        receipt = dict(token=current["token"], items=fish(400))
        result = self.change("eat", **receipt)
        with self.db:
            daily_tasks.update(self.db, 2, DAY, dict(task="dinner", clock="21:30"))
        self.assertEqual(self.change("eat", **receipt)["id"], result["id"])
        self.assertEqual(len(self.meals()), 1)

    def test_adoption_receipt_tracks_plan_revision_including_identical_replacement(self):
        self.write()
        add = dict(action="add", items=fish(560), requestId=str(uuid4()),
                   budgetVersion=self.advice(slot="晚餐")["budgetVersion"])
        receipt = self.change(**add)
        self.assertEqual(receipt["planToken"], self.plan()["token"])
        self.assertEqual(self.change(**add)["planToken"], receipt["planToken"])
        replace = dict(action="replace",items=fish(400),requestId=str(uuid4()),
                       token=self.advice(slot="晚餐",replace="dinner")["replacementToken"])
        swapped = self.change(**replace)
        self.assertNotEqual(swapped["planToken"],receipt["planToken"])
        self.assertEqual(swapped["planToken"], self.plan()["token"])
        self.assertEqual(self.change(**replace)["planToken"], swapped["planToken"])
        self.change("skip",token=swapped["planToken"])
        self.change("add",items=fish(400))
        self.assertNotEqual(self.plan()["token"],swapped["planToken"])
        with self.assertRaises(ValueError):
            self.change(**replace)
        self.assertEqual(len(self.meals()), 1)

    def test_concurrent_requests_and_newer_additions_do_not_overwrite_a_plan(self):
        draft = self.advice(slot="午餐")
        self.change("add", items=fish(560))
        with self.assertRaises(ValueError):
            self.change("add", "lunch", items=fish(100), budgetVersion=draft["budgetVersion"])
        token = self.advice(slot="晚餐", replace="dinner")["replacementToken"]
        barrier = Barrier(2)
        def swap(grams):
            with closing(self.store.connect()) as db, db:
                barrier.wait(timeout=10)
                db.execute("BEGIN IMMEDIATE")
                try:
                    meal_plans.change(self.store, db, 2, dict(date=DAY, key="dinner", action="replace",
                        requestId=str(uuid4()), confirm=True, token=token, items=fish(grams)))
                except ValueError:
                    return 0
                return grams
        with ThreadPoolExecutor(max_workers=2) as pool:
            committed = list(pool.map(swap, (200, 380)))
        self.assertEqual(committed.count(0), 1)
        self.assertEqual(self.ledger()["reserved"]["kcal"], sum(committed) * 1.25)

    def test_automatic_estimates_never_retroactively_grade_old_days(self):
        self.write(day=PAST)
        with self.db:
            diary_targets.set_mode(self.db, 2, PAST, "自动")
            self.store.write(self.db, 2, "profile", "PUT", None,
                             dict(height=172, age=30, sex="女", goals=["增肌"], trainingDays=3, nutritionMode="自动"))
            self.store.write(self.db, 2, "metrics", "POST", None, dict(date=DAY, weight=68))
        today = self.ledger()
        self.assertTrue(today["targets"]["kcal"])
        self.assertEqual(today["targets"], today["available"])
        self.assertIsNone(journal.energy_days(self.db, 2, [], DAY, 1)[0]["target"])
        self.assertEqual(self.ledger(PAST)["targets"], MISSING)
        self.assertEqual(self.ledger(PAST)["available"], MISSING)
        self.assertEqual(self.advice(day=PAST)["status"], "target_missing")

    def test_proposed_portion_shows_overage_after_reserved_food_without_counting_as_eaten(self):
        self.write()
        self.change("add", items=fish(560))
        advice = self.advice(slot="午餐")
        self.assertEqual(advice["remaining"]["protein"], 90)
        self.assertEqual(advice["available"]["protein"], -33.2)
        self.assertTrue(advice["suggestions"])
        for suggestion in advice["suggestions"]:
            self.assertEqual(suggestion["afterPortion"],
                             nutrition_totals.balance(advice["available"], suggestion["nutrients"]))
            self.assertLessEqual(suggestion["afterPortion"]["protein"], -33.2)

    def test_activity_windows_keep_exact_meals_and_waist_and_no_private_notes(self):
        self.write(dict(kcal=0, fat=0), day=PAST)
        self.write(source="估算")
        self.change("add", items=fish(560))
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (PAST,))
            self.store.write(self.db, 2, "metrics", "POST", None, dict(date=DAY, weight=70.2, waist=78.6))
        before = self.db.total_changes
        today = self.ledger()
        for span in (1, 7, 28):
            activity = activity_trends.report(self.store, self.db, 2, DAY, span)
            row = activity["rows"][-1]
            self.assertEqual(row["waist"], 78.6)
            self.assertEqual(activity["summary"]["waistDays"], 1)
            for field in ("actual", "remaining", "available", "reserved", "targets", "status"):
                self.assertEqual(row["nutrition"][field], today[field])
            self.assertNotIn("样例菜品", str(activity))
            self.assertNotIn("budgetVersion", str(activity))
            self.assertNotIn("revision", str(activity))
            self.assertEqual(activity["summary"]["intakeDays"], 1 if span == 1 else 2)
            self.assertEqual(activity["summary"]["validKcalDays"], 0 if span == 1 else 1)
            self.assertEqual(activity["summary"]["averageKcal"], None if span == 1 else 0)
        self.assertEqual(before, self.db.total_changes)
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (DAY,))
        week = activity_trends.report(self.store, self.db, 2, DAY)
        self.assertEqual(week["summary"]["averageKcal"], 400)
        self.assertEqual(week["summary"]["validKcalDays"], 2)

    def test_checked_task_is_not_a_meal_or_a_reservation(self):
        with self.db:
            meal_plans.set_plan(self.db, 2, DAY, "lunch", dict(status="done", items=fish(560)))
        empty = self.ledger()
        self.assertEqual(empty["mealCount"], 0)
        self.assertEqual(empty["actual"], MISSING)
        self.assertEqual(empty["remaining"], MISSING)
        self.assertEqual(empty["reserved"], ZERO)
        self.assertEqual(empty["available"], TARGET)
        self.assertEqual(empty["status"], "empty")
        self.assertFalse(empty["completed"])
        self.change("add", items=fish(560))
        self.assertEqual(self.ledger()["available"]["kcal"], 1500)
        self.assertFalse(self.meals())
