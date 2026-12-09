from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import performance
from backend.store import Store


class PowerliftingDefaultsTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(directory) / "lifting.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    @staticmethod
    def day(days_ago=0):
        return (date.today() - timedelta(days=days_ago)).isoformat()

    def profile(self, sex, weight=74, uid=2):
        self.store.write(self.db, uid, "profile", "PUT", None, {"sex": sex, "weight": weight})

    def report(self, weights=(), workouts=(), uid=2):
        return performance.report(self.db, uid, self.day(), workouts, weights)

    def test_uses_dated_weight_and_explicit_sex(self):
        self.profile("女")
        self.assertIsNone(self.report()["powerlifting"]["automatic"])
        metrics = [{"date": self.day(), "weight": None}, {"date": self.day(2), "weight": 84},
                   {"date": self.day(3), "weight": 65}, {"date": self.day(-1), "weight": 95}]
        report = self.report(metrics)["powerlifting"]
        self.assertEqual((report["bodyWeight"], report["bodyWeightDate"]), (84, self.day(2)))
        self.assertEqual(report["automatic"], {"division": "women", "weightClassKg": 84, "weightClassOpen": False})
        self.profile("未填写")
        self.assertIsNone(self.report(metrics)["powerlifting"]["automatic"])

    def test_open_class_starts_above_the_limit(self):
        for sex, division, cutoff in (("女", "women", 84), ("男", "men", 120)):
            self.profile(sex)
            for weight, open_class in ((cutoff, False), (cutoff + .01, True)):
                with self.subTest(sex=sex, weight=weight):
                    result = self.report([{"date": self.day(), "weight": weight}])["powerlifting"]
                    self.assertEqual(result["automatic"], {"division": division, "weightClassKg": cutoff,
                                                             "weightClassOpen": open_class})

    def test_measured_gap_tracks_new_class_and_is_separate_from_estimates(self):
        self.profile("男")
        metrics = [{"date": self.day(1), "weight": 83}]
        workouts = [{"exerciseId": 1, "date": self.day(), "sets": 1, "completedSets": 1, "reps": 5, "weight": 150}]
        initial = self.report(metrics, workouts)
        self.assertEqual(initial["powerlifting"]["measured"], {})
        for days_ago, weight in ((3, 291), (2, 301.5)):
            performance.write(self.db, 2, "POST", None, {"metric": "squat-max", "value": weight,
                                                          "date": self.day(days_ago)})
        report = self.report(metrics, workouts)
        point = report["powerlifting"]["measured"]["squat-max"]
        matched = next(board for board in initial["leaderboards"]["squat-max"] if board["id"] == point["boardId"])
        self.assertEqual((point["date"], point["value"], point["gapKg"]), (self.day(2), 301.5, 8.5))
        self.assertEqual(matched["weightClassKg"], 83)
        self.assertEqual(report["leaderboards"], initial["leaderboards"])
        metrics.append({"date": self.day(), "weight": 84})
        new = self.report(metrics)["powerlifting"]
        self.assertEqual(new["automatic"]["weightClassKg"], 93)
        self.assertNotEqual(new["measured"]["squat-max"]["boardId"], point["boardId"])
        self.assertFalse(self.report(metrics, uid=1)["powerlifting"]["measured"])


if __name__ == "__main__":
    unittest.main()
