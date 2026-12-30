"""Cross-check the same synthetic records through history, reports and coaching."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import activity_trends, coach, diary_records, exercise_catalog, journal, meal_changes
from backend import next_meal, next_training, reports
from backend.store import EXERCISES, Store
from backend.workout_import import ALIAS_KEYS


class SummaryRecheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        cache.mkdir(parents=True, exist_ok=True)
        folder = cls.enterClassContext(TemporaryDirectory(dir=cache))
        cls.store = Store(Path(folder) / "synthetic.sqlite3")
        cls.template = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.template.backup(self.db)
        self.day = date.today().isoformat()
        self.prior = (date.today()-timedelta(days=1)).isoformat()
        self.first = (date.today()-timedelta(days=6)).isoformat()

    def lift(self, when=None, uid=2, **changes):
        row = dict(date=when or self.day, exerciseId=4, sets=1, completedSets=1, reps=5, weight=48)
        return self.store.write(self.db, uid, "workouts", "POST", None, {**row, **changes})["id"]

    def state(self, when=None, uid=2):
        return self.store.state(self.db, uid, when or self.day)

    def chart(self, days=7):
        return activity_trends.report(self.store, self.db, 2, self.day, days)

    @staticmethod
    def load(result):
        return result["volume"], result.get("knownVolume"), result.get("unknownSets")

    def test_external_review_keeps_custom_names_and_free_text_on_device(self):
        names = ["合成动作甲" + "member" + "@" + "sample.invalid", "合成动作乙"]
        for name in names:
            eid = exercise_catalog.register(self.db, 2, {"name":name, "confirm":True}, EXERCISES, ALIAS_KEYS)
            self.lift(exerciseId=eid, notes="合成私人备注", pain="合成不适记录", fatigue=9)
        self.lift()
        state = self.state()
        # Old databases may contain a free-form label on an otherwise built-in exercise.
        state["workouts"][-1]["name"] = "合成旧动作标签"
        review = journal.review(state)
        self.assertEqual([r["name"] for r in review["comparisons"]], [*names, "合成旧动作标签"])
        self.assertTrue(review["items"])
        summary = review["outboundSummary"]
        for value in ("自定义动作 1", "自定义动作 2", "平板卧推", "48 公斤"):
            self.assertIn(value, summary)
        for value in ("sample.invalid", "合成", "不适", "疲劳"):
            self.assertNotIn(value, summary)
        for row in state["workouts"]:
            row.update(name="合成替代名称", notes="", pain="", fatigue=None)
        self.assertEqual(journal.review(state)["previewToken"], review["previewToken"])

    def test_missing_weight_never_becomes_a_false_regression_in_recap_or_share(self):
        self.lift(self.prior, sets=2, completedSets=2)
        self.lift()
        missing = self.lift(weight=0, weightUnknown=True)
        activity = self.chart()["rows"][-1]
        today = self.state()
        recap = journal.review(today)
        week = reports.build_report(today, self.first, self.day, "week")
        from backend.workout_summary import calendar_totals
        self.assertEqual(self.load(calendar_totals(today)["days"][self.day]), self.load(activity))
        before = self.db.total_changes
        self.assertEqual(self.load(activity), (None, 240, 1))
        for value in (today["summary"], recap, recap["comparisons"][0], week["trend"][-1]):
            self.assertEqual(self.load(value), self.load(activity))
        for value in (coach.weekly(today), week["summary"], week["movements"][0]):
            self.assertEqual(self.load(value), (None, 720, 1))
        self.assertIsNone(recap["comparisons"][0]["change"])
        self.assertNotIn("减少", recap["outboundSummary"])
        self.assertIn("未填", recap["outboundSummary"])
        raw = week["days"][-1]["workouts"][-1]
        self.assertTrue(raw["weightUnknown"])
        self.assertIsNone(raw["weight"])
        self.assertIsNone(raw["volume"])
        self.assertEqual(self.db.total_changes, before)
        self.store.write(self.db, 2, "workouts", "PUT", missing, {"weight":52})
        updated = journal.review(self.state())
        self.assertEqual(self.load(updated), (500, 500, 0))
        self.assertEqual(updated["comparisons"][0]["change"]["delta"], 20)

    def test_report_does_not_treat_a_partial_maximum_as_a_real_decline(self):
        self.lift(self.prior, weight=61)
        self.lift(weight=28)
        missing = self.lift(weight=0, weightUnknown=True)
        state = self.state()
        report = reports.build_report(state, self.first, self.day, "week")
        self.assertEqual(report["loadChanges"], [])
        self.assertIsNone(report["movements"][0]["peak"])
        self.store.write(self.db, 2, "workouts", "PUT", missing, {"weight":67})
        reported = reports.build_report(self.state(), self.first, self.day, "week")
        self.assertEqual(reported["loadChanges"][0]["delta"], 6)
        self.assertEqual(reported["improvements"][0]["delta"], 6)

    def test_known_heavy_set_on_partial_day_remains_a_floor_for_personal_records(self):
        self.lift(self.first, weight=40)
        self.lift(self.prior, weight=64)
        self.lift(self.prior, weight=0, weightUnknown=True)
        self.lift(weight=45)
        report = reports.build_report(self.state(), self.day, self.day)
        self.assertEqual(report["improvements"], [])
        self.assertEqual(report["loadChanges"], [])

    def test_per_side_and_bilateral_have_separate_pairs_and_recap(self):
        self.lift(self.prior, weight=18, perSide=True)
        self.lift(weight=40)
        state = self.state()
        report = reports.build_report(state, self.first, self.day, "week")
        self.assertIsNone(self.chart()["rows"][-1]["moves"][0]["rows"][0]["previous"])
        self.assertEqual(report["improvements"], [])
        self.assertEqual(report["loadChanges"], [])
        self.assertIsNone(journal.review(state)["comparisons"][0]["change"])
        self.lift(weight=20, perSide=True)
        self.lift(self.prior, weight=37)
        state = self.state()
        report = reports.build_report(state, self.first, self.day, "week")
        for field in ("improvements", "loadChanges"):
            changes = {w.get("perSide", False):w["delta"] for w in report[field]}
            self.assertEqual(changes, {False:3, True:2})
            self.assertTrue(any("每侧" in w["name"] for w in report[field] if w.get("perSide")))
        self.assertIsNone(journal.review(state)["comparisons"][0]["change"])

    def test_same_side_progress_and_legacy_missing_completion_count(self):
        prior = self.lift(self.prior, weight=16, perSide=True)
        current = self.lift(weight=20, perSide=True)
        self.db.execute("UPDATE workouts SET data=json_remove(data,'$.completedSets') WHERE id IN (?,?)",
                        (prior, current))
        today = self.state()
        report = reports.build_report(today, self.day, self.day)
        self.assertEqual(self.load(report["summary"]), (200, 200, 0))
        self.assertTrue(report["loadChanges"][0]["perSide"])
        self.assertEqual(report["improvements"][0]["delta"], 4)
        self.assertEqual(journal.review(today)["comparisons"][0]["change"]["delta"], 40)

    def test_unknown_prior_load_does_not_inflate_progress_or_mix_with_real_zero(self):
        self.lift(self.prior, weight=0, weightUnknown=True)
        self.lift(self.prior, weight=0)
        self.lift()
        previous = journal.review(self.state(self.prior))
        self.assertEqual(self.load(previous), (None, 0, 1))
        first, second = previous["comparisons"][0]["runs"]
        self.assertIsNone(first["weight"])
        self.assertTrue(first["weightUnknown"])
        self.assertEqual(second["weight"], 0)
        self.assertFalse(second["weightUnknown"])
        self.assertIsNone(journal.review(self.state())["comparisons"][0]["change"])

    def test_timed_failed_warmup_and_plan_only_do_not_count_as_loaded_sets(self):
        self.lift(phase="warmup", weight=0, weightUnknown=True)
        self.lift(measure="seconds", durationSeconds=12, weight=0, reps=1)
        self.lift(weight=0, weightUnknown=True, completedSets=0)
        self.lift(weight=0, weightUnknown=True, completedSets=0, failed=True)
        today = self.state()
        day = self.chart()["rows"][-1]
        for value in (day, coach.weekly(today), journal.review(today),
                      reports.build_report(today, self.day, self.day)["summary"]):
            self.assertEqual(self.load(value), (None, None, 0))
        self.assertEqual(day["formalSets"], 1)
        self.lift(weight=0)
        self.assertEqual(self.load(journal.review(self.state())), (0, 0, 0))

    def test_calendar_counts_actions_not_rows_and_distinguishes_attempts(self):
        from backend.workout_summary import calendar_totals
        self.lift(weight=55,phase="warmup",sets=3,completedSets=3)
        self.lift(weight=95,reps=5)
        self.lift(weight=95,reps=4,failedReps=1)
        self.lift(weight=95,reps=5)
        self.lift(weight=40,reps=10,exerciseId=7)
        self.lift(weight=20,completedSets=0,exerciseId=1)
        self.lift(weight=20,completedSets=0,exerciseId=1)
        self.lift(when=self.prior,weight=90,completedSets=0,failed=True)
        self.lift(weight=115,uid=1)
        days=calendar_totals(self.state())["days"]
        self.assertEqual(days[self.day],dict(exerciseCount=2,completedSets=7,attempts=0,pendingExercises=1,
                                             volume=1730,knownVolume=1730,unknownSets=0))
        self.assertEqual(days[self.prior],dict(exerciseCount=0,completedSets=0,attempts=1,pendingExercises=0,
                                               volume=None,knownVolume=None,unknownSets=0))
        self.lift(exerciseId=1,sets=2,completedSets=1,weight=0,weightUnknown=True)
        updated=calendar_totals(self.state())["days"][self.day]
        self.assertEqual([updated[k] for k in ("exerciseCount","completedSets","pendingExercises")],[3,8,1])
        self.assertEqual(self.load(updated),(None,1730,1))

    def test_week_preserves_decimal_precision_and_counts_real_sets_across_profiles(self):
        self.lift(sets=3, completedSets=2, reps=3, weight=10.11, perSide=True)
        self.lift(phase="warmup", weight=16)
        self.lift(weight=88, completedSets=0, failed=True)
        self.lift(when=self.first, completedSets=0)
        self.lift(when=(date.today()-timedelta(days=7)).isoformat(), weight=95)
        self.lift(uid=1, weight=98)
        state = self.state()
        weekly = coach.weekly(state)
        chart = self.chart()["summary"]
        self.assertEqual((weekly["plannedSets"], weekly["completedSets"], weekly["formalSets"], weekly["trainingDays"]),
                         (chart["totalSets"], chart["completedSets"], chart["formalSets"], chart["workDays"]))
        report = reports.build_report(state, self.first, self.day, "week")
        for value in (weekly, report["summary"], report["trend"][-1], journal.review(state)):
            self.assertEqual(self.load(value), (121.32, 121.32, 0))

    def meal(self, method="POST", rid=None, **data):
        return meal_changes.change(self.store, self.db, 2, method, rid, {"requestId":uuid4().hex, **data})

    def label(self, **values):
        return self.meal(date=self.day, name="加餐", dishes=[dict(name="合成饮品", items=[])],
                         labelValues=values, labelSource="实测")

    def test_real_zero_complete_meal_and_unmeasured_day_are_distinct_in_summary(self):
        empty = reports.build_report(self.state(), self.day, self.day)
        self.assertIsNone(empty["summary"]["kcal"])
        self.label(kcal=0, protein=0, fat=0, carbs=0)
        self.db.execute("INSERT INTO meal_days VALUES(2,?)", (self.day,))
        today = self.state()
        report = reports.build_report(today, self.day, self.day)
        self.assertEqual(report["summary"]["kcal"], 0)
        self.assertEqual(report["summary"]["averageKcal"], 0)
        self.assertIn("0 千卡", today["coach"]["items"][0])
        self.assertEqual(coach.weekly(today)["averageKcal"], 0)

    def test_partial_label_does_not_publish_unconfirmed_macro_allowance(self):
        self.meal(date=self.day, name="早餐", items=[dict(foodId=1, grams=130)])
        self.label(kcal=86, fat=1.3)
        state = self.state()
        recommendation = next_meal.recommend(self.db, 2, self.day, state["meals"])
        context = next_training._nutrition(state)
        for days in (1, 7, 28):
            latest = journal.energy_days(self.db, 2, state["meals"], self.day, days)[-1]
            self.assertEqual(latest["remaining"], recommendation["remaining"])
            self.assertEqual(latest["known"]["fat"], context["fat"])
            self.assertIsNone(latest["remaining"]["carbs"])
            self.assertIsNone(context["carbs"])
            self.assertGreater(latest["known"]["carbs"], 0)

    def test_moving_meal_and_undo_restores_history_without_retroactive_targets(self):
        diary_records.apply_targets(self.store, self.db, 2, self.prior,
                                    dict(kcal=1870, protein=85, carbs=220, fat=62))
        diary_records.apply_targets(self.store, self.db, 2, self.day,
                                    dict(kcal=2270, protein=125, carbs=270, fat=72))
        original = self.meal(date=self.prior, name="早餐", items=[dict(foodId=1, grams=124)])
        self.db.execute("INSERT INTO meal_days VALUES(2,?)", (self.prior,))
        self.meal(date=self.day, name="午餐", items=[dict(foodId=1, grams=85)])

        def snapshot():
            before = self.db.total_changes
            state = self.state()
            report = reports.build_report(state, self.first, self.day, "week")
            weekly = coach.weekly(state)
            self.assertEqual(weekly["validDays"], report["summary"]["validDays"])
            self.assertEqual(weekly["averageKcal"], report["summary"]["averageKcal"])
            series = journal.energy_days(self.db, 2, state["meals"], self.day, 28)[-2:]
            self.assertEqual([v["target"] for v in series], [1870, 2270])
            for item in series:
                daily = self.state(item["date"])
                self.assertEqual(item["known"], daily["summary"]["known"])
                self.assertEqual(item["mealCount"], daily["summary"]["mealCount"])
                self.assertEqual(item["targets"], daily["dailyTargets"])
                if item["mealCount"]:
                    rec = next_meal.recommend(self.db, 2, item["date"], state["meals"])
                    self.assertEqual(item["remaining"], rec["remaining"])
            self.assertEqual(self.db.total_changes, before)
            return [(r["mealCount"], r["known"], r["completed"]) for r in series], weekly

        old = snapshot()
        moved = self.meal("PUT", original["id"], revision=original["revision"], date=self.day,
                          name="早餐", items=[dict(foodId=1, grams=182)])
        changed, week = snapshot()
        self.assertEqual([item[0] for item in changed], [0, 2])
        self.assertEqual(week["validDays"], 0)
        self.meal("UNDO", confirm=True, undo=moved["undo"])
        self.assertEqual(snapshot(), old)

    def test_changing_one_macro_after_partial_exchange_never_sends_unconfirmed_defaults(self):
        diary_records.apply_targets(self.store, self.db, 2, self.prior, dict(kcal=1870, protein=80))
        old = dict(kcal=1870, protein=80, carbs=None, fat=None)
        demo = self.state(uid=1)["dailyTargets"]
        self.assertEqual(self.state()["dailyTargets"], old)
        self.store.write(self.db, 2, "profile", "PUT", None,
                         dict(proteinTarget=110, carbsTarget=250, fatTarget=65, name="合成档案"))
        expected = dict(old, protein=110)
        self.assertEqual(self.state()["dailyTargets"], expected)
        self.assertEqual(self.state(self.prior)["dailyTargets"], old)
        self.assertEqual(self.state(uid=1)["dailyTargets"], demo)
        self.assertEqual(next_meal.recommend(self.db, 2, self.day, [])["status"], "target_missing")
        rows, _ = diary_records.collect(self.store, self.db, 2, self.day, self.day, ["goals"], False)
        actual = {k:v for (kind,k),v in rows[self.day].items() if kind == "target"}
        self.assertEqual(actual, {"protein":110})
        self.store.write(self.db, 2, "profile", "PUT", None, {"fatTarget":63})
        self.assertEqual(self.state()["dailyTargets"], dict(expected, fat=63))
        self.store.write(self.db, 2, "profile", "PUT", None,
                         dict(nutritionMode="固定", proteinTarget=110, carbsTarget=250, fatTarget=63, energyTarget=1870))
        self.assertEqual(self.state()["dailyTargets"], dict(expected, fat=63, carbs=250))
        self.assertEqual(self.state(self.prior)["dailyTargets"], old)

    def test_partial_edits_preserve_previous_explicit_meals_and_later_unknowns(self):
        diary_records.apply_targets(self.store, self.db, 2, self.prior, dict(kcal=1930, carbs=200))
        diary_records.apply_targets(self.store, self.db, 2, self.day, dict(protein=90))
        self.store.write(self.db, 2, "profile", "PUT", None, {"proteinTarget":112})
        current = dict(kcal=1930, protein=112, carbs=200, fat=None)
        self.assertEqual(self.state()["dailyTargets"], current)
        diary_records.apply_targets(self.store, self.db, 2, self.day, dict(protein=None))
        self.assertEqual(self.state()["dailyTargets"], dict(current, protein=None))
        self.assertEqual(self.state(self.prior)["dailyTargets"], dict(current, protein=None))
