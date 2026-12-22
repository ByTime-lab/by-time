import json
import unittest

from backend.journal import review
from backend.reports import build_report
from backend.workout_summary import movements

TODAY = "2026-04-10"


def entry(eid, weight, reps, sets, **extra):
    data = dict(date=TODAY, exerciseId=eid, name=f"动作{eid}", weight=weight, reps=reps, sets=sets,
                done=True, completedSets=sets, phase="work", measure="reps")
    data.update(extra)
    data["volume"] = (weight * data["completedSets"] * reps * (2 if data.get("perSide") else 1)
                      if data["measure"] == "reps" and data["phase"] == "work" and not data.get("failed") else 0)
    return data


class WorkoutSummaryTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(selectedDate=TODAY, mode="personal", workouts=[
            entry(83, 0, 12, 2, phase="warmup"),
            entry(4, 12, 8, 1, phase="warmup"),
            entry(4, 30, 3, 1, phase="warmup"),
            entry(4, 65, 1, 1, setRole="top", notes="个人备注", targets={"weight": [65, 68], "effort": [8, 9]}),
            *[entry(4, 52.5, 4, 1, setRole="backoff") for _ in range(3)],
            entry(9, 18, 7, 4, done=False, completedSets=2, perSide=True, effort=7.5),
            entry(9, 23, 1, 1, done=False, completedSets=0, failed=True),
            entry(40, 99, 10, 5, completedSets=0, done=False),
        ], metrics=[], meals=[])

    def test_card_review_and_text_share_actual_totals(self):
        report = build_report(self.state, TODAY, TODAY)
        recap = review(self.state)
        summary = report["summary"]
        self.assertEqual([m["exerciseId"] for m in report["movements"]], [83, 4, 9])
        self.assertEqual((recap["logged"], recap["total"], recap["done"]), (3, 4, 2))
        self.assertEqual(summary["workoutCount"], 3)
        for key, value in (("sets", 10), ("volume", 1199), ("warmup", 4), ("work", 6)):
            self.assertEqual(recap[key], value)
            self.assertEqual(summary[key], value)
        for key in ("mealDays", "energyDays", "trainingDays"):
            self.assertIs(type(summary[key]), int)
        self.assertEqual(summary["trainingDays"], 1)
        self.assertEqual(len(report["days"][0]["workouts"]), 10)
        self.assertEqual(summary["sets"], sum(m["sets"] for m in report["movements"]))

    def test_warmups_roles_unknown_effort_and_private_fields(self):
        result = review(self.state)
        warmup, bench, row = result["comparisons"]
        self.assertEqual((warmup["work"], warmup["reps"], warmup["phase"]), (0, 24, "warmup"))
        self.assertEqual([r["phase"] for r in bench["runs"]], ["warmup", "warmup", "top", "backoff"])
        self.assertEqual((bench["peak"], bench["effort"], bench["reps"]), (65, None, 13))
        self.assertIn("回退 52.5 公斤 · 3 组 × 4 次", bench["text"])
        self.assertEqual((row["reps"], row["effort"], row["sets"], row["planned"]), (28, 7.5, 2, 5))
        self.assertFalse(result["items"])
        for data in (result, build_report(self.state, TODAY, TODAY)):
            exported = json.dumps(data, ensure_ascii=False)
            for hidden in ["个人备注", "targets", "这次记录会成为", "没有更早", "暂不比较"]:
                self.assertNotIn(hidden, exported)

    def test_warmup_only_day_cannot_replace_previous_working_day(self):
        self.state["workouts"].extend([
            entry(4, 50, 4, 3, date="2026-04-06"), entry(4, 22, 5, 4, date="2026-04-08", phase="warmup")
        ])
        result = review(self.state)["comparisons"][1]
        self.assertEqual(result["change"]["date"], "2026-04-06")
        self.assertEqual(result["change"]["delta"], 95)
        week = build_report(self.state, "2026-04-04", TODAY, "week")
        self.assertEqual(week["summary"]["trainingDays"], 3)
        self.assertEqual(week["movements"][0]["count"], 3)

    def test_mixed_timing_and_distance_compare_like_with_like(self):
        self.state["workouts"] = [
            entry(9, 0, 1, 3, measure="seconds", durationSeconds=20, distanceMeters=70),
            entry(9, 0, 1, 1, measure="seconds", durationSeconds=35, distanceMeters=180, date="2026-04-09"),
            entry(8, 0, 1, 3, measure="seconds", durationSeconds=30, perSide=True),
            entry(8, 0, 4, 2, date="2026-04-09")
        ]
        row, timed = review(self.state)["comparisons"]
        self.assertEqual((row["change"]["delta"], row["change"]["unit"]), (30, "米"))
        self.assertEqual((timed["seconds"], timed["reps"]), (180, 0))
        self.assertIsNone(timed["change"])

    def test_legacy_completed_rows_and_split_exercise_blocks(self):
        a, b = entry(4, 42.5, 6, 3), entry(4, 18, 6, 1)
        del a["completedSets"]
        m = movements([a, b, a])[0]
        self.assertEqual(m["sets"], 7)
        self.assertEqual([r["sets"] for r in m["runs"]], [3, 1, 3])
        self.assertEqual(m["count"], 1)
        self.assertFalse(movements([dict(a, done=False)]))
