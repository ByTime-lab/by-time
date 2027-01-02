"""V3. Only synthetic sets in a temporary, profile-isolated diary."""

from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import next_training, strength_history, training_planner
from backend.store import Store


class StrengthHistoryTests(unittest.TestCase):
    def setUp(self):
        self.today = date.today()
        temp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(temp) / "strength.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "trainingDays": 3, "equipment": "杠铃", "experience": "进阶", "goals": ["提升力量"],
            "trainingPlanner": {"split": "custom", "customDays": [["quadriceps"]],
                                "goal": "max-strength"},
        })

    def day(self, offset=0):
        return (self.today + timedelta(days=offset)).isoformat()

    def workout(self, kg, count, offset=-2, uid=2, **fields):
        data = {"date": self.day(offset), "exerciseId": 1, "sets": count, "reps": 5, "weight": kg,
                "completedSets": count, **fields}
        return self.store.write(self.db, uid, "workouts", "POST", None, data)["id"]

    def next_squat(self, **preferences):
        return next(w for w in next_training.preview_for_db(
            self.db, 2, self.store, self.day(), preferences)["items"] if w["exerciseId"] == 1)

    def group(self, *identifiers, uid=2):
        group = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (?)", (uid,)).lastrowid
        self.db.executemany("INSERT INTO workout_set_members VALUES (?,?,?,?)",
                            [(row, group, index, "work") for index, row in enumerate(identifiers, 1)])
        return group

    def query(self, kind, **kwargs):
        return strength_history.query(self.db, 2, self.store, {"exerciseId": 1, "kind": kind, **kwargs})

    def test_mixed_weights_do_not_create_fictitious_four_heavy_sets(self):
        first = self.workout(105, 1)
        second = self.workout(95, 3)
        self.workout(105, 4, offset=1, completedSets=0)
        row = self.next_squat()
        actual = row["actual"]
        self.assertNotEqual((actual["weight"], actual["sets"]), (105, 4))
        self.assertEqual(actual["volume"], 1950)
        self.assertEqual([(b["weight"], b["sets"], b["reps"], b["recordIds"]) for b in actual["blocks"]],
                         [(105, 1, 5, [first]), (95, 3, 5, [second])])

    def test_inclusive_28_day_limit_only_applies_to_new_recommendations(self):
        old = self.workout(120, 4, -28)
        self.assertEqual(self.query("last")["session"]["recordIds"], [old])
        self.assertIsNone(self.next_squat()["actual"])
        edge = self.workout(95, 3, -27)
        self.assertEqual(self.next_squat()["actual"]["recordIds"], [edge])

    def test_generated_multi_set_load_does_not_borrow_the_heaviest_single_set(self):
        self.workout(105, 1)
        self.workout(95, 3)
        planned = training_planner.recommend(self.store.state(self.db, 2, self.day()), self.day())
        row = next(r for r in planned["draft"]["workouts"] if r["exerciseId"] == 1)
        self.assertEqual((row["weight"], row["sets"], row["reps"]), (95, 3, 5))

    def test_explicit_top_backoff_and_warmup_keep_roles_and_attempt_order(self):
        a = self.workout(95, 1, setRole="backoff", reserve=1)
        warm = self.workout(80, 1, phase="warmup")
        b = self.workout(95, 1, setRole="backoff", reserve=1)
        top = self.workout(105, 1, setRole="top", effort=7, effortMax=8)
        c = self.workout(95, 1, setRole="backoff", reserve=0)
        miss = self.workout(110, 1, completedSets=0, failed=True)
        waiting = self.workout(95, 1, completedSets=0)
        self.group(warm, top, a, b, c, miss, waiting)
        row = self.next_squat()
        self.assertEqual((row["proposal"]["weight"], row["proposal"]["sets"]), (95, 3))
        self.assertEqual(row["actual"]["reference"]["recordIds"], [a, b, c])
        result = self.query("last")["session"]
        self.assertEqual(result["recordIds"], [top, a, b, c, miss, waiting])
        self.assertEqual((result["sets"], result["volume"]), (4, 1950))
        blocks = result["blocks"]
        self.assertEqual([(block["setRole"], block["sets"], block["weight"]) for block in blocks],
                         [("top", 1, 105), ("backoff", 2, 95), ("backoff", 1, 95), (None, 0, 110), (None, 0, 95)])
        self.assertEqual(blocks[1]["recordIds"], [a, b])
        self.assertEqual([s["setIndex"] for s in blocks[1]["sources"]], [3, 4])
        self.assertEqual((blocks[0]["effort"], blocks[0]["effortMax"]), (7, 8))
        self.assertEqual((blocks[1]["reserve"], blocks[2]["reserve"]), (1, 0))
        self.assertEqual((blocks[3]["failedAttempts"], blocks[3]["successReps"]), (1, 0))
        self.assertFalse(blocks[-1]["failed"])

    def test_three_answers_with_one_time_range_and_explicit_shortfall(self):
        old = self.workout(150, 4, -19)
        same_weight = self.workout(150, 2, -12)
        nearest = self.workout(147.5, 4, -8)
        last = self.workout(150, 4, -3, completedSets=3)
        self.workout(150, 4, -2, completedSets=0)
        self.workout(150, 4, -1, uid=1)
        target = dict(weight=150, reps=5, sets=4)
        complete = self.query("complete", **target)
        self.assertEqual(complete["session"]["recordIds"], [old])
        self.assertTrue(complete["session"]["comparison"]["complete"])
        target["from"] = self.day(-14)
        no_exact = self.query("complete", **target)
        self.assertIsNone(no_exact["session"])
        self.assertEqual(no_exact["nearest"]["recordIds"], [nearest])
        self.assertEqual((no_exact["from"], no_exact["to"]), (self.day(-14), self.day()))
        result = self.query("closest", **target)
        self.assertEqual(result["session"]["comparison"]["weightDelta"], -2.5)
        self.assertEqual(result["session"]["recordIds"], [nearest])
        result = self.query("last", **target)
        self.assertEqual(result["session"]["comparison"]["setsDelta"], -1)
        self.assertEqual(result["session"]["recordIds"], [last])
        self.assertEqual(self.query("last", **target, to=self.day(-10))["session"]["recordIds"], [same_weight])

    def test_no_cross_day_cross_session_cross_side_or_estimated_success(self):
        self.workout(150, 2, -8)
        self.workout(150, 2, -7)
        for _ in range(2):
            self.group(self.workout(150, 2, -6))
        self.workout(150, 4, -5, perSide=True)
        self.workout(150, 4, -5, exerciseId=4)
        self.workout(150, 4, -4, phase="warmup")
        self.workout(150, 4, -4, reps=4)
        self.workout(150, 4, -3, completedSets=0, failed=True)
        self.workout(150, 4, -3, completedSets=0)
        self.workout(150, 4, -3, measure="seconds", durationSeconds=5)
        self.group(self.workout(150, 1, setRole="top"), self.workout(150, 3, setRole="backoff"))
        self.group(self.workout(160, 1, -1), self.workout(150, 3, -1))
        target = dict(weight=150, reps=5, sets=4)
        self.assertIsNone(self.query("complete", **target)["session"])
        paired = self.query("complete", perSide=True, **target)["session"]
        self.assertEqual((paired["date"], paired["volume"]), (self.day(-5), 6000))
        a = self.workout(150, 2, 0, setRole="backoff")
        b = self.workout(150, 2, 0, setRole="backoff")
        self.group(a, b)
        self.assertEqual(self.query("complete", **target)["session"]["recordIds"], [a, b])
        self.assertIsNone(self.query("complete", setRole="top", **target)["session"])

    def test_missing_weight_is_not_zero_and_attempts_are_not_successes(self):
        self.workout(0, 1, weightUnknown=True)
        self.workout(0, 1)
        self.workout(40, 2, reps=8, completedSets=1)
        miss = self.workout(55, 1, -1, failed=True, completedSets=0)
        latest = self.query("last")["session"]
        self.assertEqual(latest["recordIds"], [miss])
        self.assertEqual(latest["sets"], 0)
        session = self.query("last", to=self.day(-2))["session"]
        self.assertEqual((session["volume"], session["knownVolume"], session["unknownSets"]), (None, 320, 1))
        self.assertEqual([b["weight"] for b in session["blocks"]], [None, 0, 40])
        self.assertIsNone(self.query("complete", weight=0, reps=5, sets=2)["session"])
        self.assertIsNone(self.query("complete", weight=55, reps=5, sets=1)["session"])

    def test_query_redacts_private_text_and_recalculates_after_change(self):
        row = self.workout(130, 4, notes="private-test-note", pain="private-test-symptom")
        before = self.db.total_changes
        result = self.query("complete", weight=130, sets=4, reps=5)
        self.assertNotIn("private-test", json.dumps(result))
        self.assertNotIn("e1rm", json.dumps(result))
        self.assertEqual(before, self.db.total_changes)
        self.store.write(self.db, 2, "workouts", "PUT", row, {"completedSets": 3})
        after = self.query("complete", weight=130, sets=4, reps=5)
        self.assertNotEqual(result["workoutRevision"], after["workoutRevision"])
        self.assertIsNone(after["session"])
        self.store.write(self.db, 2, "workouts", "DELETE", row, {})
        self.assertIsNone(self.query("last")["session"])

    def test_no_invalid_or_cross_profile_query(self):
        self.workout(150, 4, uid=1)
        self.assertIsNone(self.query("last")["session"])
        for data in (None, [], {}, {"kind":"closest"}, {"kind":"other"}, {"user_id":1}, {"perSide":"true"},
                     {"weight":150}, {"weight":float("inf"), "reps":5, "sets":4}, {"setRole":{}},
                     {"exerciseId":True}, {"exerciseId":999999}, {"side":"left", "perSide":True},
                     {"from":self.day(-1), "to":self.day(-2)}, {"from":None}, {"to":self.day(1)}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                base = {"kind":"last", "exerciseId":1}
                strength_history.query(self.db, 2, self.store, {**base, **data} if data else data)

    def test_legacy_entries_cannot_establish_four_sets_without_a_session_key(self):
        for _ in range(2):
            self.workout(150, 2)
        target = dict(weight=150, sets=4, reps=5)
        result = self.query("complete", **target)
        self.assertIsNone(result["session"])
        self.assertEqual(result["nearest"]["comparison"]["sets"], 2)
        self.assertEqual(self.next_squat()["proposal"]["sets"], 2)

    def test_subjective_feedback_and_reassessment_are_bound_to_actual_rows(self):
        self.workout(105, 1, effort=7)
        work = self.workout(95, 3, effort=9, reserve=1)
        self.workout(105, 4, offset=1, completedSets=0)
        row = self.next_squat()
        self.assertEqual((row["proposal"]["weight"], row["proposal"]["sets"]), (85.5, 2))
        self.assertEqual(row["decision"]["action"], "reduce")
        self.assertEqual(row["decision"]["recordIds"], [work])
        self.assertEqual((row["decision"]["date"], row["decision"]["maxEffort"], row["decision"]["minReserve"]),
                         (self.day(-2), 9, 1))
        self.assertIn("完成", row["decision"]["recheck"])
        self.assertIn("强度", row["decision"]["recheck"])

    def test_no_feedback_and_no_automatic_progression_on_a_single(self):
        self.workout(105, 1)
        self.workout(95, 3)
        option = self.next_squat()
        self.assertEqual(option["proposal"]["weight"], 95)
        self.assertEqual(option["decision"]["action"], "hold")
        self.assertIsNone(option["decision"]["maxEffort"])
        self.assertIsNone(option["decision"]["minReserve"])
        self.assertIn("105", option["decision"]["reason"])
        self.assertIn("1 组", option["decision"]["reason"])

    def test_calendar_weight_that_exceeds_evidence_is_not_explained_as_identical(self):
        self.workout(105, 1)
        self.workout(95, 3)
        self.workout(105, 4, 1, completedSets=0)
        option = self.next_squat()
        self.assertEqual((option["proposal"]["weight"],option["proposal"]["sets"]), (95,3))
        self.assertEqual(option["decision"]["action"], "reduce")
        self.assertNotIn("原定负重与可比实绩一致", option["decision"]["reason"])

    def test_supported_dose_in_one_block_is_not_reduced_to_lighter_longer_block(self):
        first = self.workout(105, 2)
        self.workout(95, 3)
        self.workout(105, 2, 1, completedSets=0)
        option = self.next_squat()
        self.assertEqual((option["proposal"]["weight"],option["proposal"]["sets"]), (105,2))
        self.assertEqual(option["actual"]["reference"]["recordIds"], [first])
        self.assertFalse(option["canApply"])

    def test_same_role_mixed_reps_and_attempts_remain_separate(self):
        first = self.workout(105, 1, setRole="backoff")
        second = self.workout(95, 2, setRole="backoff", reps=6)
        third = self.workout(95, 1, setRole="backoff", reps=4)
        self.group(first, second, third)
        self.workout(105, 4, 1, setRole="backoff", completedSets=0)
        row=self.next_squat()
        self.assertEqual((row["actual"]["sets"], row["actual"]["weight"], row["actual"]["reps"]), (4,None,None))
        self.assertEqual((row["proposal"]["sets"], row["proposal"]["weight"]), (2,95))
        self.assertEqual([b["reps"] for b in row["actual"]["blocks"]], [5,6,4])
        self.assertEqual(row["actual"]["volume"], 2045)
        self.assertIsNone(self.query("complete", weight=95, reps=5, sets=3)["session"])

    def test_same_day_split_sessions_choose_latest_session_only(self):
        old = self.workout(135, 4)
        self.group(old)
        fresh = self.workout(85, 3)
        self.group(fresh)
        self.assertEqual(self.next_squat()["actual"]["recordIds"], [fresh])
        self.assertEqual(self.query("last")["session"]["recordIds"], [fresh])
        self.assertEqual(self.query("complete", weight=135, reps=5, sets=4)["session"]["recordIds"], [old])

    def test_failed_reps_and_sides_do_not_become_load_evidence(self):
        rows = [
            dict(id=1, date=self.day(-1), exerciseId=1, sets=1, completedSets=1, weight=60, reps=4,
                 side="right", failedReps=1, effort=9),
            dict(id=2, date=self.day(-1), exerciseId=1, sets=1, completedSets=1, weight=70, reps=6,
                 side="left", reserve=2),
        ]
        plan = dict(date=self.day(), exerciseId=1, reps=5)
        self.assertIsNone(next_training._latest_actual(rows, plan))
        self.assertIsNone(next_training._latest_actual(rows, {**plan,"perSide":True}))
        right = next_training._latest_actual(rows, {**plan,"side":"right"})
        self.assertFalse(right["comparable"])
        self.assertEqual((right["volume"], right["blocks"][0]["failedReps"], right["blocks"][0]["successReps"]),
                         (240, 1, 4))
        self.assertEqual(next_training._latest_actual(rows, {**plan,"side":"left"})["reference"]["recordIds"], [2])

    def test_partial_attempt_is_evidence_for_successes_only_not_a_loading_reference(self):
        support = self.workout(85, 3, -5)
        last = self.workout(105, 1, -1, reps=5, failedReps=1)
        result = self.query("last")["session"]
        self.assertEqual((result["volume"], result["sets"]), (525, 1))
        self.assertIsNone(self.query("complete", weight=105, sets=1, reps=6)["session"])
        self.assertEqual(self.query("complete", weight=105, sets=1, reps=5)["session"]["recordIds"], [last])
        item = self.next_squat()
        self.assertEqual(item["actual"]["reference"]["recordIds"], [support])
        self.assertEqual((item["proposal"]["weight"], item["proposal"]["sets"]), (76.5, 2))
        self.assertEqual(item["actual"]["newerAttempt"]["recordIds"], [last])
        self.assertEqual((result["failedAttempts"], result["failedReps"]), (1, 1))
        self.assertEqual(result["blocks"][0]["failureLabel"], "1 次未完成")
        self.assertIn("未完成", item["decision"]["reason"])
        self.assertNotIn("未达到本次每组次数", item["decision"]["reason"])
        state = self.store.state(self.db, 2, self.day())
        refs = training_planner.lift_references(state, self.day(), state["workouts"])
        self.assertEqual(refs[1]["id"], support)

    def test_full_failure_is_not_a_session_and_constrains_only_recent_work(self):
        self.workout(75, 3, -8)
        self.workout(85, 1, -7, failed=True, failedReps=1, completedSets=0)
        self.workout(88, 1, -3, failed=True, failedReps=1, completedSets=0, phase="warmup")
        self.workout(90, 1, -1, failed=True, failedReps=1, completedSets=0, uid=1)
        self.assertEqual(self.next_squat()["proposal"]["weight"], 75)
        self.workout(95, 1, -6, failed=True, failedReps=1, completedSets=0)
        review = next_training.preview_for_db(self.db, 2, self.store, self.day(), {})
        self.assertEqual(review["readiness"]["recentSessions"], 1)
        self.assertEqual(review["readiness"]["recentWorkingSets"], 3)
        self.assertEqual(review["readiness"]["status"], "cautious")
        self.assertIn(self.day(-6), " ".join(review["readiness"]["reasons"]))
        self.assertEqual(self.next_squat()["proposal"]["weight"], 67.5)

    def test_week_distinguishes_training_days_from_plans_and_warmups(self):
        rows = [
            dict(date="2026-12-27", sets=3, completedSets=3),
            dict(date="2026-12-28", sets=2, completedSets=2),
            dict(date="2026-12-28", sets=1, completedSets=1),
            dict(date="2026-12-29", phase="warmup", sets=4, completedSets=4),
            dict(date="2026-12-29", sets=1, completedSets=0, failed=True),
            dict(date="2026-12-30", sets=2, completedSets=0),
        ]
        week = strength_history.week_progress(rows, "2026-12-30", "2026-12-29", 3)
        self.assertEqual((week["start"], week["end"]), ("2026-12-28", "2027-01-03"))
        self.assertEqual((week["done"], week["goal"], week["dates"]), (1, 3, ["2026-12-28"]))
        self.assertEqual(week["pending"], ["2026-12-30"])
        self.workout(95, 3)
        draft = next_training.preview_for_db(self.db, 2, self.store, self.day())
        self.assertEqual(draft["context"]["mainExercise"]["exerciseId"], 1)
        self.assertEqual(draft["context"]["week"]["goal"], 1)
