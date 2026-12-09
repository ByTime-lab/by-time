from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import performance
from backend.store import Store


class AthleticDimensionTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.db = self.enterContext(closing(Store(Path(temporary) / "dimension.sqlite3").connect()))
        self.today = date.today()

    def day(self, days_ago=0):
        return (self.today - timedelta(days=days_ago)).isoformat()

    def add(self, metric, value, days_ago=0, load=None, uid=2):
        return performance.write(self.db, uid, "POST", None, {
            "metric": metric, "date": self.day(days_ago), "value": value, "loadKg": load,
        })["id"]

    def report(self, workouts=(), uid=2):
        return performance.report(self.db, uid, self.day(), workouts, ())

    def dimension(self, identifier, workouts=(), uid=2):
        return next(dimension for dimension in self.report(workouts, uid)["dimensions"]
                    if dimension["id"] == identifier)

    @staticmethod
    def metric(dimension, identifier):
        return next(metric for metric in dimension["metrics"] if metric["key"] == identifier)

    def test_all_protocols_appear_once_and_empty_is_unmeasured(self):
        data = self.report()
        items = [item for dimension in data["dimensions"] for item in dimension["metrics"]]
        self.assertCountEqual([item["key"] for item in items], performance.METRICS.keys())
        self.assertEqual(len(data["dimensions"]), 6)
        for dimension in data["dimensions"]:
            self.assertEqual(dimension["status"], "empty")
            self.assertEqual(dimension["measured"], 0)
            self.assertEqual(dimension["comparable"], 0)
            self.assertIsNone(dimension["lastMeasuredDate"])
            self.assertTrue(all(item["latest"] is None for item in dimension["metrics"]))
        for program in ("strength", "hyrox", "combine"):
            self.assertEqual([item["key"] for item in data[program]],
                             [item["key"] for item in getattr(performance, program.upper())])

    def test_faster_times_improve_and_opposed_metrics_stay_mixed(self):
        self.add("combine-sprint", 3.6, 2)
        self.add("combine-sprint", 3.2)
        self.add("combine-agility", 5.4, 2)
        result_id = self.add("combine-agility", 5.8)
        speed = self.dimension("speed-agility")
        self.assertEqual((speed["measured"], speed["comparable"], speed["improved"], speed["declined"]), (2, 2, 1, 1))
        self.assertEqual(speed["status"], "mixed")
        self.assertEqual(speed["lastMeasuredDate"], self.day())
        sprint = self.metric(speed, "combine-sprint")
        self.assertEqual((sprint["trendState"], sprint["trendDelta"], sprint["comparisonDate"]),
                         ("improved", -0.4, self.day(2)))
        performance.write(self.db, 2, "DELETE", result_id, {})
        self.assertEqual(self.dimension("speed-agility")["status"], "improving")
        self.assertEqual(self.dimension("speed-agility", uid=1)["status"], "empty")

    def test_workout_estimates_do_not_compare_with_manual_lifts(self):
        workouts = [{"exerciseId": 1, "date": self.day(1), "sets": 1, "completedSets": 1,
                     "reps": 5, "weight": 120}]
        self.add("squat-max", 130)
        strength = self.dimension("strength", workouts)
        squat = self.metric(strength, "squat-max")
        self.assertEqual(squat["trendState"], "baseline")
        self.assertIsNone(squat["trendDelta"])
        self.assertEqual([point["value"] for point in squat["trendHistory"]], [130])
        self.assertEqual(squat["trendBest"]["value"], 130)
        self.assertEqual(len(squat["history"]), 2)
        self.add("squat-max", 125, 3)
        strength = self.dimension("strength", workouts)
        self.assertEqual(strength["status"], "improving")
        self.assertEqual(self.metric(strength, "squat-max")["trendDelta"], 5)

    def test_loaded_protocols_respect_load_and_zero_is_valid(self):
        self.add("hyrox-push", 60, 3, load=102)
        self.add("hyrox-push", 100, 2, load=152)
        self.add("hyrox-push", 60, load=102)
        loaded = self.dimension("loaded-endurance")
        push = self.metric(loaded, "hyrox-push")
        self.assertEqual((loaded["status"], push["trendDelta"], push["comparisonDate"]),
                         ("stable", 0.0, self.day(3)))
        self.add("hyrox-push", 95)
        push = self.metric(self.dimension("loaded-endurance"), "hyrox-push")
        self.assertIsNone(push["best"])
        self.assertEqual(push["trendState"], "baseline")
        self.add("combine-reaction", 0)
        reaction = self.dimension("reaction-coordination")
        self.assertEqual((reaction["status"], reaction["measured"]), ("baseline", 1))
        self.assertEqual(self.metric(reaction, "combine-reaction")["latest"]["value"], 0)

    def test_private_measurement_updates_own_dimension_without_changing_public_board(self):
        public = self.report()["leaderboards"]
        self.assertTrue(public.get("squat-max"))
        self.add("squat-max", 500)
        self.assertEqual(self.dimension("strength")["measured"], 1)
        self.assertEqual(self.dimension("strength", uid=1)["measured"], 0)
        self.assertEqual(self.report()["leaderboards"], public)
