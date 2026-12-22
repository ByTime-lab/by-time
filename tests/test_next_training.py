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

    def read(self, uid=2, preferences=None):
        return next_training.preview(self.store.state(self.db, uid, self.day()), self.day(), preferences)

    def test_calendar_keeps_independent_warmups_and_original_targets(self):
        self.write_workout(-1, completed=1, exerciseId=83, weight=5)
        self.write_workout(1, sets=2, exerciseId=83, phase="warmup", weight=0, reps=12)
        self.write_workout(1, sets=1, exerciseId=4, phase="warmup", weight=20)
        self.write_workout(1, sets=1, exerciseId=4, phase="work", weight=70, reps=1, setRole="top",
                           targets={"weight":[70, 75], "effort":[7, 8]})
        first, ramp, working = self.read()["items"]
        self.assertEqual(first["exerciseId"], 83)
        self.assertEqual((first["proposal"]["sets"], first["actual"], first["canApply"]), (2, None, False))
        self.assertEqual((ramp["exerciseId"], ramp["proposal"]["phase"]), (4, "warmup"))
        self.assertEqual((working["setRole"], working["targets"]["weight"]), ("top", [70, 75]))

    def test_grouped_plan_counts_rest_between_sets_and_transitions_between_movements(self):
        from backend import workout_import
        from backend.store import day
        text = ("肩袖外旋 2×10（休息30秒）\n卧推 20kg×5（休息4分钟）\n"
                "顶单 60kg×1（休息4–5分钟）\n回退组 45kg 2×5（休息2分钟）")
        preview = workout_import.parse_preview(text, "plan", self.store.exercises(self.db, 2))
        workout_import.apply_batch(self.db, 2, {"date": self.day(), "kind": "plan", "confirm": True,
                                               "rows": preview["rows"]}, self.store, day)
        draft = self.read()
        # 60 + 2×50 + 30 = 190 s. 60 + 4×30 + 240 + 240 + 120 = 780 s.
        self.assertEqual(draft["estimatedMinutes"], 4 + 13)
        self.assertEqual([w["estimatedMinutes"] for w in draft["items"]], [2, 2, 2, 4, 5, 2])
        limit = self.read(preferences={"minutes": 9})
        self.assertEqual([w["exerciseId"] for w in limit["items"]], [83, 83, 4])
        self.assertEqual(limit["estimatedMinutes"], 6)
        self.assertEqual(self.read(), draft)

    def test_resume_today_keeps_partial_row_read_only(self):
        ident = self.write_workout(0, 1, sets=3)
        self.write_workout(1,0)
        draft = self.read()
        self.assertEqual(draft['date'],self.day())
        self.assertTrue(draft['canStart'] and draft['inProgress'])
        item = draft['items'][0]
        self.assertEqual((item['recordId'],item['proposal']['sets'],item['canApply']), (ident,2,False))
        self.assertEqual(self.store.records(self.db,2,'workouts')[0]['completedSets'],1)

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

    def test_local_text_parser_keeps_duration_and_fatigue_separate(self):
        examples = (
            ("今天想练胸肩，疲劳 4 分，有 40 分钟", ["chest", "shoulders"], 4, 40, False),
            ("想练背，疲劳7级，只有一个半小时", ["back"], 7, 90, False),
            ("练胸，不累，四十五分钟", ["chest"], 1, 45, False),
            ("不练腿和臀，肩疼，想练背，没有很累，半小时", ["back"], 3, 30, True),
            ("想练二头，疲劳三到五级，可用 20 到 30 分钟", ["biceps"], None, None, True),
            ("左手不舒服，疲劳 99，只有 4 分钟", [], None, None, True),
            ("没觉得太累，今天有四五十分钟", [], None, None, True),
        )
        for text, parts, fatigue, minutes, uncertain in examples:
            with self.subTest(text=text):
                self.assertEqual(next_training.parse_preferences(text), {
                    "preferences": {"parts": parts, "fatigue": fatigue, "minutes": minutes}, "unparsed": uncertain,
                })
        with self.assertRaises(ValueError):
            next_training.parse_preferences("胸" * 301)

    def test_selected_parts_are_local_and_leave_other_plans_intact(self):
        recent = self.write_workout(-2, completed=3, effort=7)
        self.write_workout(-2, completed=2, exerciseId=4)
        other = self.write_workout(1, weight=75)
        chest = self.write_workout(1, exerciseId=4, weight=40)
        state_before = self.store.records(self.db, 2, "workouts")
        profile_before = self.store.read_profile(self.db, 2)
        prefs = {"parts": ["chest", "back"], "fatigue": 9, "minutes": 7}
        draft = self.read(preferences=prefs)
        self.assertEqual(draft, self.read(preferences=prefs))
        self.assertEqual(state_before, self.store.records(self.db, 2, "workouts"))
        self.assertEqual(draft["date"], self.day(1))
        self.assertEqual(draft["preferences"], prefs)
        self.assertEqual(draft["context"]["goalSource"], "planner")
        self.assertEqual(draft["context"]["goal"]["specialtyExerciseName"], "杠铃深蹲")
        self.assertEqual(draft["context"]["goals"], ["提升力量"])
        self.assertEqual(draft["context"]["recentSessions"][0]["completedSets"], 5)
        self.assertCountEqual(draft["context"]["recentSessions"][0]["exercises"], ["杠铃深蹲", "平板卧推"])
        self.assertEqual(draft["estimatedMinutes"], sum(row["estimatedMinutes"] for row in draft["items"]))
        self.assertLessEqual(draft["estimatedMinutes"], 7)
        self.assertEqual(len(draft["items"]), 2)
        self.assertEqual(draft["items"][0]["recordId"], chest)
        self.assertIsNone(draft["items"][1]["recordId"])

        accepted = self.payload(draft, preferences=prefs)
        with self.assertRaisesRegex(ValueError, "已更新"):
            next_training.apply(self.db, 2, self.store, self.day(), {**accepted, "preferences": {**prefs, "minutes": 6}})
        self.assertEqual(state_before, self.store.records(self.db, 2, "workouts"))
        saved = next_training.apply(self.db, 2, self.store, self.day(), accepted)
        self.assertEqual(saved["ids"][0], chest)
        self.assertTrue(next_training.apply(self.db, 2, self.store, self.day(), accepted)["repeated"])
        after = {row["id"]: row for row in self.store.records(self.db, 2, "workouts")}
        self.assertEqual(after[other], next(row for row in state_before if row["id"] == other))
        self.assertEqual(after[recent]["completedSets"], 3)
        self.assertTrue(all(after[key]["completedSets"] == 0 and after[key]["fatigue"] is None for key in saved["ids"]))
        self.assertEqual(self.store.read_profile(self.db, 2), profile_before)

    def test_duration_caps_the_dose_using_recorded_rest_and_fatigue_cannot_erase_risk(self):
        self.write_workout(1, rest=180)
        default = self.read()
        limited = self.read(preferences={"minutes": 5})
        self.assertEqual((default["estimatedMinutes"], limited["estimatedMinutes"]), (12, 5))
        self.assertEqual(limited["items"][0]["proposal"]["sets"], 2)
        self.assertEqual(limited["items"][0]["proposal"]["rest"], 180)
        self.remember_sleep()
        cautious = self.read()
        fresh = self.read(preferences={"fatigue": 1})
        self.assertEqual(fresh["readiness"], cautious["readiness"])
        self.assertEqual(fresh["items"][0]["proposal"], cautious["items"][0]["proposal"])

    def test_fresh_profile_can_choose_parts_without_inventing_a_personal_goal(self):
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "goals": [], "equipment": "", "trainingDays": None,
            "trainingPlanner": {"split": "legacy", "goal": None, "specialtyExerciseId": None},
        })
        default = self.read()
        self.assertIsNone(default["context"]["goal"])
        self.assertEqual(default["items"], [])
        draft = self.read(preferences={"parts": ["chest"], "minutes": 10})
        self.assertIsNone(draft["context"]["goal"])
        self.assertIsNone(draft["context"]["goalSource"])
        self.assertTrue(draft["items"])
        exercises = {row["id"]: row for row in self.store.state(self.db, 2, self.day())["exercises"]}
        self.assertTrue(all(exercises[row["exerciseId"]]["equipment"] == "徒手" for row in draft["items"]))
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])
        for preferences in ({"parts": ["chest", "chest"]}, {"parts": ["nonsense"]}, {"fatigue": True},
                            {"fatigue": 0}, {"minutes": 4}, {"minutes": 40.5}, {"text": "胸"}):
            with self.subTest(preferences=preferences), self.assertRaises(ValueError):
                self.read(preferences=preferences)
        self.store.write(self.db, 2, "profile", "PUT", None, {"goals": ["增肌", "提升力量"]})
        profile_goal = self.read()["context"]
        self.assertEqual(profile_goal["goalSource"], "profile")
        self.assertEqual(profile_goal["goal"]["id"], "muscle-gain")
        self.assertEqual(profile_goal["goals"], ["增肌", "提升力量"])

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
