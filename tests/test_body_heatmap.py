from datetime import date, timedelta
import unittest

from backend.body_heatmap import exercise_regions, report


class BodyHeatmapTests(unittest.TestCase):
    end = date(2026, 3, 10)

    def record(self, exercise_id, offset=0, **fields):
        return {"date": (self.end - timedelta(days=offset)).isoformat(), "exerciseId": exercise_id,
                "sets": 4, "completedSets": 3, **fields}

    def heatmap(self, workouts, days=7):
        return report(workouts, self.end.isoformat(), days)

    def test_overlapping_body_parts_and_repeated_dates(self):
        summary = self.heatmap([self.record(4), self.record(6), self.record(4, completedSets=1),
                                self.record(1, 1, completedSets=2, perSide=True)])
        areas = {part["id"]: part for part in summary["regions"]}
        self.assertEqual((summary["completedSets"], summary["mappedSets"], summary["trainingDays"]), (9, 9, 2))
        self.assertEqual((areas["chest"]["sets"], areas["chest"]["days"], areas["chest"]["level"]), (4, 1, 4))
        self.assertEqual(areas["triceps"]["sets"], 4)
        self.assertEqual(areas["back"]["sets"], 3)
        self.assertEqual(areas["quadriceps"]["sets"], 2)
        self.assertEqual(areas["glutes"]["latest"], "2026-03-09")
        self.assertEqual(areas["calves"]["level"], 0)

    def test_date_windows_warmup_plan_and_failed_exclusion(self):
        records = [self.record(1, 6), self.record(1, 7), self.record(1, 27), self.record(1, 28),
                   self.record(1, -1), self.record(1, phase="warmup"), self.record(1, failed=True),
                   self.record(1, completedSets=0)]
        seven = self.heatmap(records)
        longer = self.heatmap(records, 28)
        self.assertEqual((seven["start"], seven["mappedSets"]), ("2026-03-04", 3))
        self.assertEqual((longer["start"], longer["mappedSets"]), ("2026-02-11", 9))
        with self.assertRaisesRegex(ValueError, '最近七天'):
            self.heatmap(records, 14)

    def test_context_for_no_records_and_unmapped_aerobic_records(self):
        empty, unmapped = self.heatmap([]), self.heatmap([self.record(10, measure="seconds")])
        self.assertEqual((empty["completedSets"], empty["mappedSets"]), (0, 0))
        self.assertEqual((unmapped["completedSets"], unmapped["mappedSets"]), (3, 0))
        self.assertTrue(all(area["sets"] == 0 and area["latest"] is None for area in unmapped["regions"]))
        self.assertEqual(exercise_regions(4)[0], "chest")
        self.assertEqual(exercise_regions(8)[0], "back")
        self.assertEqual(exercise_regions(79)[0], "forearms")
        self.assertEqual(exercise_regions(100000), ())

    def test_muscle_assignments_distinguish_primary_and_secondary_work(self):
        rows = [self.record(4, name="平板卧推"), self.record(15, 2, completedSets=1, name="跪姿俯卧撑"),
                self.record(22, completedSets=4), self.record(66, completedSets=2),
                self.record(67), self.record(60, completedSets=1)]
        summary = self.heatmap(rows)
        self.assertEqual(summary["muscleMappedSets"], 14)
        muscles = {muscle["id"]: muscle for muscle in summary["muscles"]}
        pecs = muscles["pectoralis-major"]
        self.assertEqual((pecs["primarySets"], pecs["secondarySets"], pecs["equivalentSets"]), (4, 0, 4))
        self.assertEqual((pecs["days"], pecs["latest"]), (2, "2026-03-10"))
        self.assertEqual([(row["name"], row["equivalentSets"]) for row in pecs["exercises"]],
                         [("平板卧推", 3), ("跪姿俯卧撑", 1)])
        self.assertEqual(muscles["triceps-brachii"]["equivalentSets"], 2)
        self.assertEqual(muscles["gastrocnemius"]["equivalentSets"], 5)
        # 直膝和屈膝提踵都直接训练比目鱼肌，屈膝时减少腓肠肌折算。
        self.assertEqual(muscles["soleus"]["equivalentSets"], 6)
        self.assertEqual(muscles["tibialis-anterior"]["primarySets"], 3)
        self.assertEqual(muscles["serratus-anterior"]["primarySets"], 1)
        self.assertEqual(muscles["quadriceps"]["volumeLevel"], 0)

    def test_load_uses_seven_days_and_adjusts_only_known_effort(self):
        rows = [self.record(4, completedSets=4, effort=10),
                self.record(4, 2, completedSets=4, fatigue=10, pain="膝盖"),
                self.record(4, 6, completedSets=4, effort=1),
                self.record(4, 7, completedSets=20, effort=10),
                self.record(22, 4, completedSets=4, effort=7),
                self.record(10, measure="seconds", effort=10),
                self.record(1, phase="warmup", effort=10),
                self.record(1, effort=10, completedSets=0),
                self.record(1, -1, effort=10)]
        short = self.heatmap(rows)
        long = self.heatmap(rows, 28)
        self.assertEqual(short["recent"], {"days": 7, "start": "2026-03-04", "end": "2026-03-10",
                                           "completedSets": 19, "mappedSets": 16, "ratedSets": 12})
        self.assertEqual(short["recent"], long["recent"])
        short_muscles = {muscle["id"]: muscle for muscle in short["muscles"]}
        long_muscles = {muscle["id"]: muscle for muscle in long["muscles"]}
        pecs = long_muscles["pectoralis-major"]
        self.assertEqual((pecs["equivalentSets"], short_muscles["pectoralis-major"]["equivalentSets"]), (32, 12))
        self.assertEqual((pecs["recentSets"], pecs["recentRatedSets"], pecs["loadStatus"]), (12, 8, "partial"))
        self.assertEqual((pecs["loadScore"], pecs["loadLevel"]), (7.8, 4))
        self.assertEqual(pecs["loadScore"], short_muscles["pectoralis-major"]["loadScore"])
        self.assertEqual(long_muscles["gastrocnemius"]["loadStatus"], "estimated")
        self.assertEqual(long_muscles["gastrocnemius"]["loadScore"], 1)
        self.assertEqual(long_muscles["quadriceps"]["loadStatus"], "none")
        self.assertEqual(long_muscles["quadriceps"]["loadScore"], 0)

    def test_unknown_recent_data_and_unrated_sets_have_distinct_states(self):
        no_recent = self.heatmap([self.record(1, 10)], 28)
        unmapped = self.heatmap([self.record(10)], 28)
        for summary, completed in ((no_recent, 0), (unmapped, 3)):
            self.assertEqual(summary["recent"]["completedSets"], completed)
            self.assertEqual(summary["recent"]["mappedSets"], 0)
            self.assertTrue(all(muscle["loadStatus"] == "unknown" and
                                muscle["loadScore"] is None and muscle["loadLevel"] is None
                                for muscle in summary["muscles"]))

        unrated = self.heatmap([self.record(1, effort=True), self.record(1, 2, effort=11),
                               self.record(1, 4, effort=float("nan"))])
        quads = next(muscle for muscle in unrated["muscles"] if muscle["id"] == "quadriceps")
        self.assertEqual((quads["loadStatus"], quads["recentSets"], quads["recentRatedSets"]), ("volume-only", 9, 0))
        self.assertEqual(quads["loadScore"], 5.2)


if __name__ == "__main__":
    unittest.main()
