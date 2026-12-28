import json
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from backend import training_planner
from backend.store import Store


class TrainingPlannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(self.tmp) / "planner.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.today = date.today()
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "trainingDays": 3, "equipment": "杠铃、徒手", "experience": "进阶", "goals": ["提升力量", "改善运动技术"],
        })

    def day(self, offset=0):
        return (self.today+timedelta(days=offset)).isoformat()

    def setting(self, values, uid=2):
        return self.store.write(self.db, uid, "profile", "PUT", None, {"trainingPlanner":values})

    def recommendation(self, uid=2, offset=0):
        day = self.day(offset)
        return training_planner.recommend(self.store.state(self.db, uid, day), day)

    def workout(self, exercise, offset, weight, **fields):
        return self.store.write(self.db, 2, "workouts", "POST", None, {
            "date":self.day(offset),"exerciseId":exercise,"weight":weight,
            "sets":3,"completedSets":3,"reps":5,**fields,
        })

    def test_catalog_custom_days_and_profile_isolation(self):
        original = self.recommendation(1)["settings"]
        self.setting({"split":"custom","customDays":[["chest"],["quadriceps"]],"goal":"bench","specialtyExerciseId":4})
        payload = self.recommendation()
        self.assertEqual(payload["settings"]["specialtyExerciseId"],4)
        self.assertGreaterEqual(len(payload["catalog"]["goals"]),20)
        self.assertEqual([day["bodyPartIds"] for day in payload["draft"]["days"]],
                         [["chest"],["quadriceps"]])
        self.assertEqual(payload["draft"]["workouts"][0]["exerciseId"],4)
        self.assertEqual(self.recommendation(1)["settings"],original)
        self.assertEqual(self.store.records(self.db,2,"workouts"),[])

    def test_custom_and_specialty_validation_leave_settings_unchanged(self):
        self.setting({"split":"upper-lower","goal":"max-strength"})
        good = self.recommendation()["settings"]
        for values in (
            {"split":"invalid"},
            {"split":"custom","customDays":[]},
            {"split":"custom","customDays":[["chest","chest"]]},
            {"split":"custom","customDays":[["unknown"]]},
            {"goal":"movement-specialty"},
            {"specialtyExerciseId":True},
            {"specialtyExerciseId":10000},
            {"goals":["unchecked"]},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.setting(values)
        self.assertEqual(self.recommendation()["settings"],good)

    def test_dated_recovery_changes_dose_excluding_attempts_and_future_inputs(self):
        self.today -= timedelta(days=2)  # 分析日后的记录也必须已经实际发生。
        self.setting({"split":"custom","customDays":[["chest"],["chest"],["chest"]],"goal":"bench","specialtyExerciseId":4})
        for offset, load in ((-8,80),(-6,90),(-4,100)):
            self.workout(4,offset,load,effort=6)
        self.workout(4,-1,150,phase="warmup")
        self.workout(4,-1,180,completedSets=0,failed=True)
        self.workout(4,1,220,effort=10)
        baseline = self.recommendation()["draft"]
        self.assertEqual(baseline["readiness"]["recentWorkingSets"],9)
        self.assertEqual(baseline["readiness"]["avgEffort"],6)
        self.assertEqual(baseline["workouts"][0]["weight"],90)
        self.assertEqual(baseline["workouts"][0]["sets"],3)
        self.store.write(self.db,2,"metrics","POST",None,{"date":self.day(),"sleep":5,"sleepQuality":3})
        revised = self.recommendation()["draft"]
        self.assertEqual(revised["readiness"]["status"],"cautious")
        self.assertEqual(revised["readiness"]["avgSleepHours"],5)
        self.assertEqual(revised["workouts"][0]["weight"],81)
        self.assertEqual(revised["workouts"][0]["sets"],2)
        self.assertEqual(revised["workouts"][-1]["sets"],3)

    def test_preset_rotation_follows_latest_matching_region(self):
        self.setting({"split":"upper-lower","goal":"bench"})
        self.workout(4,-1,70)
        draft = self.recommendation()["draft"]
        self.assertIn("quadriceps",draft["days"][0]["bodyPartIds"])
        self.assertIn("chest",draft["days"][1]["bodyPartIds"])
        self.assertEqual([day["splitDay"] for day in draft["days"]], [2, 1, 2])
        self.assertTrue(any("下一组" in note for note in draft["notes"]))

    def test_chest_back_legs_start_with_main_patterns_and_keep_load_specific(self):
        self.store.write(self.db, 2, "profile", "PUT", None, {
            "equipment": "杠铃、哑铃、拉力器、固定器械、单杠", "trainingDays": 3,
        })
        chest_back_legs = [["chest","triceps"], ["back","biceps"], ["quadriceps","hamstrings","glutes","calves"]]
        self.setting({"split":"push-pull-legs", "goal":"max-strength",
                      "splitDays":{"push-pull-legs":chest_back_legs}})
        self.workout(15, -10, 40)
        draft = self.recommendation()["draft"]
        self.assertEqual([day["bodyPartIds"] for day in draft["days"]], chest_back_legs)
        sessions = [[row for row in draft["workouts"] if row["date"] == day["date"]] for day in draft["days"]]
        self.assertEqual([(row["exerciseId"], row["role"]) for row in sessions[0]][0], (4, "主项"))
        self.assertEqual(sessions[0][0]["weight"], 0)
        self.assertEqual([row["exerciseId"] for row in sessions[1][:2]], [6, 8])
        self.assertEqual([row["exerciseId"] for row in sessions[2][:2]], [1, 2])
        self.assertNotIn(5, [row["exerciseId"] for row in sessions[2]])

    def test_main_patterns_respect_equipment_and_put_explicit_specialty_first(self):
        self.setting({"split":"custom", "customDays":[["quadriceps","hamstrings"]], "goal":"deadlift"})
        session = self.recommendation()["draft"]["workouts"]
        self.assertEqual([(row["exerciseId"], row["role"]) for row in session], [(5, "专项"), (1, "主项")])
        self.store.write(self.db, 2, "profile", "PUT", None, {"equipment":"徒手"})
        self.setting({"customDays":[["chest"],["back"],["quadriceps"]], "goal":"muscle-gain"})
        draft = self.recommendation()["draft"]
        self.assertEqual([row["exerciseId"] for row in draft["workouts"]], [16, 13])
        self.assertEqual(draft["days"][1]["missingBodyParts"], ["背部"])

    def test_preset_body_part_overrides_preserve_order_and_survive_switching(self):
        three = [["chest","triceps"],["shoulders"],["back","biceps"]]
        two = [["back"],["quadriceps"]]
        self.setting({"split":"push-pull-legs","splitDays":{"push-pull-legs":three,"upper-lower":two},
                      "goal":"aerobic"})
        first = self.recommendation()
        self.assertEqual([row["bodyPartIds"] for row in first["draft"]["days"]],three)
        preset = next(row for row in first["catalog"]["splits"] if row["id"]=="push-pull-legs")
        self.assertEqual(preset["name"],"三分化")
        self.assertIn("胸／肩／背",[row["name"] for row in preset["presets"]])
        self.setting({"split":"upper-lower"})
        self.assertEqual([row["bodyPartIds"] for row in self.recommendation()["draft"]["days"]],two+two[:1])
        self.setting({"split":"push-pull-legs"})
        self.assertEqual(self.recommendation()["settings"]["splitDays"]["push-pull-legs"],three)
        for overrides in ({"push-pull-legs":[["chest"]]}, {"push-pull-legs":[["chest"],[],["back"]]},
                           {"legacy":[["core"]]}, {"upper-lower":[["core","core"],["chest"]]}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.setting({"splitDays":overrides})
        self.setting({"splitDays":{"upper-lower":two}})
        self.assertNotIn("push-pull-legs",self.recommendation()["settings"]["splitDays"])
        self.assertEqual(self.recommendation(1)["settings"]["splitDays"],{})

    def test_preset_primary_parts_are_unique_and_helpers_can_overlap(self):
        valid = [["chest", "back"], ["back", "chest"], ["shoulders", "back"]]
        self.setting({"split": "push-pull-legs", "splitDays": {"push-pull-legs": valid}})
        invalid = [["chest", "back"], ["chest", "triceps"], ["shoulders"]]
        with self.assertRaisesRegex(ValueError, "三分化的主要部位不能重复"):
            self.setting({"splitDays": {"push-pull-legs": invalid}})
        self.assertEqual(self.recommendation()["settings"]["splitDays"]["push-pull-legs"], valid)

    def test_legacy_duplicate_primary_parts_can_be_saved_unchanged_or_reassigned(self):
        legacy = [["chest", "triceps"], ["chest", "back"]]
        profile = self.store.read_profile(self.db, 2)
        profile["trainingPlanner"] = {"split": "upper-lower", "splitDays": {"upper-lower": legacy}}
        self.db.execute("UPDATE user_profiles SET data=? WHERE user_id=?", (json.dumps(profile), 2))
        self.db.commit()
        original = self.recommendation()["settings"]
        self.assertEqual(original["splitDays"]["upper-lower"], legacy)
        self.setting({**original, "goal": "relative-strength"})
        revised = [["chest", "triceps"], ["quadriceps", "back"]]
        self.setting({"splitDays": {"upper-lower": revised}})
        self.assertEqual(self.recommendation()["settings"]["splitDays"]["upper-lower"], revised)

    def test_no_frequency_requires_preset_setup_but_custom_days_are_explicit(self):
        self.setting({"split":"push-pull-legs","goal":"powerlifting"})
        self.store.write(self.db,2,"profile","PUT",None,{"trainingDays":None})
        draft = self.recommendation()["draft"]
        self.assertEqual(draft["workouts"],[])
        self.assertEqual(draft["days"],[])
        self.assertIn("每周训练天数",draft["missing"])
        custom = [["chest"],["mobility"],["back"],["aerobic"],["core"],["hamstrings"],["calves"]]
        self.setting({"split":"custom","customDays":custom,"goal":"recomposition"})
        draft = self.recommendation()["draft"]
        self.assertEqual([day["date"] for day in draft["days"]],[self.day(offset) for offset in range(7)])
        self.assertEqual([day["bodyPartIds"] for day in draft["days"]],custom)
        self.assertNotIn("每周训练天数",draft["missing"])
        self.assertEqual(self.store.records(self.db,2,"workouts"),[])


if __name__ == "__main__":
    unittest.main()
