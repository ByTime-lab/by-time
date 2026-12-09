from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import performance
from backend.store import Missing, Store


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.db = self.enterContext(closing(Store(Path(temporary) / "test.sqlite3").connect()))
        self.today = date.today()

    def day(self, days=0):
        return (self.today - timedelta(days=days)).isoformat()

    def workout(self, exercise, day=0, **values):
        return {"exerciseId": exercise, "date": self.day(day), "sets": 1, "completedSets": 1,
                "reps": 5, "weight": 100, **values}

    def get(self, group, metric, workouts=(), body=(), uid=2):
        return next(row for row in performance.report(self.db, uid, self.day(), workouts, body)[group]
                    if row["key"] == metric)

    def add(self, metric, value, **values):
        return performance.write(self.db, 2, "POST", None, {"metric": metric, "value": value, "date": self.day(), **values})["id"]

    def test_completed_working_sets_and_dated_bodyweight(self):
        rows = [self.workout(1, 2, weight=80), self.workout(1, weight=100, sets=4, completedSets=1),
                self.workout(1, weight=200, phase="warmup"), self.workout(1, weight=200, failed=True),
                self.workout(1, weight=210, completedSets=0), self.workout(1, weight=220, measure="seconds"),
                self.workout(1, weight=230, reps=11), self.workout(1, -1, weight=240)]
        body = [{"date": self.day(31), "weight": 100}, {"date": self.day(), "weight": 80}]
        squat = self.get("strength", "squat-max", rows, body)
        self.assertEqual(squat["latest"]["value"], 116.7)
        self.assertEqual(squat["latest"]["ratio"], 1.46)
        self.assertEqual(squat["history"][0]["ratio"], .93)
        self.assertEqual(squat["delta"], 23.4)
        self.assertIsNone(self.get("strength", "bench-max")["latest"])
        body[0]["date"] = self.day(35)
        self.assertIsNone(self.get("strength", "squat-max", rows, body)["history"][0]["ratio"])

    def test_exact_distance_and_loaded_station_histories(self):
        rows = [self.workout(10, durationSeconds=150, distanceMeters=900),
                self.workout(10, durationSeconds=180, distanceMeters=1000, sets=2),
                self.workout(10, durationSeconds=270, distanceMeters=1000),
                self.workout(76, 3, weight=60, durationSeconds=20, distanceMeters=20),
                self.workout(76, 2, weight=40, durationSeconds=15, distanceMeters=20),
                self.workout(76, weight=60, durationSeconds=18, distanceMeters=20),
                self.workout(76, weight=30, durationSeconds=12, distanceMeters=20),
                self.workout(81, weight=6, durationSeconds=155, reps=100)]
        self.assertEqual(self.get("hyrox", "hyrox-1k-run", rows)["latest"]["value"], 270)
        sled = self.get("combine", "combine-sled", rows)
        self.assertEqual([point["value"] for point in sled["history"]], [20, 18])
        self.assertEqual(sled["delta"], -2)
        self.assertIsNone(self.get("hyrox", "hyrox-push", rows)["latest"])
        self.assertEqual(self.get("hyrox", "hyrox-wallballs", rows)["latest"]["value"], 155)

    def test_manual_measurements_update_delete_and_stay_in_profile(self):
        rid = self.add("squat-max", 121, note="暂停深蹲")
        self.assertEqual(self.get("strength", "squat-max", [self.workout(1)])["latest"]["source"], "manual")
        self.assertEqual(self.get("strength", "squat-max")["latest"]["value"], 121)
        self.assertIsNone(self.get("strength", "squat-max", uid=1)["latest"])
        with self.assertRaises(Missing):
            performance.write(self.db, 1, "DELETE", rid, {})
        performance.write(self.db, 2, "PUT", rid, {"date": self.day(1), "metric": "squat-max", "value": 125})
        self.assertEqual(self.get("strength", "squat-max")["latest"]["value"], 125)
        performance.write(self.db, 2, "DELETE", rid, {})
        self.assertEqual(performance.records(self.db, 2), [])

    def test_rejects_bad_units_invalid_numbers_future_and_protocol_load(self):
        for key, value, extras in [("unknown", 10, {}), ("combine-beep", 30.5, {}),
                                   ("combine-sled", 18, {"loadKg": 35}), ("squat-max", float("inf"), {}),
                                   ("combine-grip", 300, {"date": self.day(-1)})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.add(key, value, **extras)
        self.assertEqual(performance.records(self.db, 2), [])
        rid = self.add("combine-reaction", 0)
        self.assertEqual(self.get("combine", "combine-reaction")["best"]["value"], 0)
        self.assertEqual(performance.records(self.db, 2)[0]["id"], rid)
