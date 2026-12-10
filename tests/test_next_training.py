from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import next_training
from backend.store import Store


class NextTrainingTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "next-training-test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "trainingDays": 3, "equipment": "杠铃、徒手", "experience": "进阶", "goals": ["提升力量"],
            "trainingPlanner": {"split": "custom", "customDays": [["quadriceps"], ["quadriceps"], ["quadriceps"]],
                                "goal": "movement-specialty", "specialtyExerciseId": 1},
        })

    def day(self, offset=0):
        return (date.today() + timedelta(days=offset)).isoformat()

    def write_workout(self, offset, completed=0, **values):
        workout = {"date": self.day(offset), "exerciseId": 1, "sets": 4, "reps": 5, "weight": 60,
                   "completedSets": completed, **values}
        return self.store.write(self.db, 2, "workouts", "POST", None, workout)["id"]

    def read(self, uid=2):
        return next_training.preview(self.store.state(self.db, uid, self.day()), self.day())

    def remember_sleep(self, hours=5.2):
        self.store.write(self.db, 2, "metrics", "POST", None, {"date": self.day(), "sleep": hours})

    def payload(self, draft, request_id="session-unique", **values):
        return {"confirm": True, "token": draft["token"],
                "items": [item["key"] for item in draft["items"] if item["canApply"]],
                "requestId": request_id, **values}

    def test_upcoming_plan_distinguishes_actual_and_reuses_fixed_cautious_dose(self):
        actual = self.write_workout(-2, completed=3, effort=9)
        self.write_workout(-1, completed=2, phase="warmup", weight=105)
        self.write_workout(-1, failed=True, weight=140)
        planned = self.write_workout(1, weight=75)
        snapshot = self.store.records(self.db, 2, "workouts")
        self.remember_sleep()

        draft = self.read()
        self.assertEqual(draft, self.read())
        self.assertEqual(snapshot, self.store.records(self.db, 2, "workouts"))
        self.assertEqual(draft["date"], self.day(1))
        self.assertEqual(draft["readiness"]["recentWorkingSets"], 3)
        self.assertEqual(draft["readiness"]["evidence"]["sessions"],
                         [{"date": self.day(-2), "completedSets": 3, "effort": 9, "fatigue": None}])
        self.assertEqual(draft["readiness"]["evidence"]["sleep"][0]["date"], self.day())
        item = draft["items"][0]
        self.assertEqual((item["planned"]["sets"], item["actual"]["sets"], item["proposal"]["sets"]), (4, 3, 2))
        self.assertEqual(item["proposal"]["weight"], 54)

        payload = self.payload(draft)
        applied = next_training.apply(self.db, 2, self.store, self.day(), payload)
        repeated = next_training.apply(self.db, 2, self.store, self.day(), payload)
        self.assertEqual(applied["ids"], [planned])
        self.assertFalse(applied["repeated"])
        self.assertTrue(repeated["repeated"])
        rows = {row["id"]: row for row in self.store.records(self.db, 2, "workouts")}
        self.assertEqual(rows[actual]["completedSets"], 3)
        self.assertEqual(rows[planned]["completedSets"], 0)
        self.assertEqual(rows[planned]["sets"], 2)
        self.assertFalse(self.read()["items"][0]["canApply"])
        self.assertEqual(self.read()["items"][0]["proposal"]["weight"], 54)

    def test_generated_schedule_stays_pending_and_reopen_does_not_reduce_again(self):
        self.write_workout(-2, completed=3, effort=9)
        self.remember_sleep()
        draft = self.read()
        self.assertIsNone(draft["items"][0]["planned"])
        self.assertEqual(draft["date"], self.day())
        self.assertEqual(draft["items"][0]["exerciseId"], 1)
        response = next_training.apply(self.db, 2, self.store, self.day(), self.payload(draft))
        planned = next(row for row in self.store.records(self.db, 2, "workouts") if row["id"] in response["ids"])
        self.assertEqual(planned["completedSets"], 0)
        item = self.read()["items"][0]
        self.assertEqual((item["proposal"]["sets"], item["proposal"]["weight"]), (planned["sets"], planned["weight"]))
        self.assertFalse(item["canApply"])

    def test_invalid_and_outdated_drafts_never_write(self):
        self.write_workout(-1, completed=3)
        self.write_workout(1, weight=72)
        draft = self.read()
        before = self.store.records(self.db, 2, "workouts")
        for payload in (self.payload(draft, confirm=False), self.payload(draft, items=["p999999"]),
                        self.payload(draft, items=[draft["items"][0]["key"]] * 2)):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                next_training.apply(self.db, 2, self.store, self.day(), payload)
        with self.assertRaises(ValueError):
            next_training.apply(self.db, 1, self.store, self.day(), self.payload(draft))
        self.remember_sleep()
        with self.assertRaisesRegex(ValueError, "已更新"):
            next_training.apply(self.db, 2, self.store, self.day(), self.payload(draft))
        self.assertEqual(before, self.store.records(self.db, 2, "workouts"))

    def test_squat_confirmation_persists_corrected_steps_rpe_and_retries(self):
        timings = [{"descent": 1.237, "hold": 0.2, "ascent": 1.0},
                   {"descent": None, "hold": 0, "ascent": 0.9}]
        payload = {"confirm": True, "date": self.day(), "exerciseId": 1, "reps": 2,
                   "weight": 65, "effort": 7.5, "fatigue": 6, "requestId": "squat-unique",
                   "videoTiming": {"source": "video", "segments": timings}}
        demo_before = self.store.records(self.db, 1, "workouts")
        for changed in ({"confirm": False}, {"date": self.day(1)}, {"exerciseId": 12}, {"reps": 3},
                        {"videoTiming": {"source": "video", "segments": [{"descent": -1, "hold": 0, "ascent": 1}, timings[1]]}},
                        {"fatigue": 6.5}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                next_training.confirm_squat(self.db, 2, self.store, {**payload, **changed})
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])
        saved = next_training.confirm_squat(self.db, 2, self.store, payload)
        repeated = next_training.confirm_squat(self.db, 2, self.store, payload)
        self.assertEqual(len(saved["ids"]), 1)
        self.assertEqual(repeated["ids"], saved["ids"])
        self.assertTrue(repeated["repeated"])
        self.assertEqual(self.store.records(self.db, 1, "workouts"), demo_before)
        actual, = self.store.records(self.db, 2, "workouts")
        self.assertEqual((actual["completedSets"], actual["volume"], actual["effort"], actual["fatigue"]), (1, 130, 7.5, 6))
        self.assertEqual(actual["videoTiming"]["segments"], [{**timings[0], "descent": 1.24}, timings[1]])
        with self.assertRaises(ValueError):
            next_training.confirm_squat(self.db, 2, self.store, {**payload, "effort": 8})
        reopened = self.read()["items"][0]["actual"]
        self.assertEqual((reopened["date"], reopened["sets"], reopened["reps"]), (self.day(), 1, 2))

    def test_pending_workouts_cannot_be_written_with_new_video_timing(self):
        timing = {"source": "manual", "segments": [{"descent": 1, "hold": 0, "ascent": 1}]}
        for change in ({"completedSets": 0}, {"sets": 2}, {"phase": "warmup"}, {"exerciseId": 4}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.write(self.db, 2, "workouts", "POST", None, {
                    "date": self.day(), "exerciseId": 1, "sets": 1, "reps": 1, "completedSets": 1,
                    "videoTiming": timing, **change,
                })


if __name__ == "__main__":
    unittest.main()
