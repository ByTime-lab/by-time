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


if __name__ == "__main__":
    unittest.main()
