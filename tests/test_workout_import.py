"""Local training-text parsing and atomic storage tests."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.journal import review
from backend.store import EXERCISES, Store, day
from backend.workout_import import apply_batch, parse_preview


DATE = "2026-01-08"
SAMPLE = """实际
90/90转髋
踝关节靠墙活动
步频
Pogo Jumps 3×8（50s）
Lateral Line Hops 4×5s（70s）
深蹲热身组
18kg ×8（50s）46kg ×6（85s）72kg ×4（115s）84kg ×2（135s）96-108-121kg ×1 最后一次失败
正式组：
96kg 3×6
空杆保加利亚分腿蹲 4×5/侧（75s）
坐姿腿弯举28kg 4×8（65s）
坐姿提踵 3×15（75s）
胫骨前肌提踝 3×22（45s）"""


class WorkoutImportTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "bytime-test.sqlite3")

    def preview(self, text=SAMPLE, kind="actual"):
        return parse_preview(text, kind, EXERCISES)

    def apply(self, data, uid=2):
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return apply_batch(db, uid, data, self.store, day)

    def records(self):
        with closing(self.store.connect()) as db:
            return self.store.records(db, 2, "workouts")

    def test_example_preserves_stage_attempt_and_units(self):
        preview = self.preview()
        rows = preview["rows"]
        self.assertEqual(len(rows), 16)
        self.assertEqual([r["phase"] for r in rows[:2]], ["mobility", "mobility"])
        self.assertEqual([r["measure"] for r in rows[:2]], ["activity", "activity"])
        self.assertEqual([r["name"] for r in rows[2:4]], ["快速踝跳", "侧向跨线跳"])
        self.assertEqual((rows[3]["durationSeconds"], rows[3]["rest"]), (5, 70))
        self.assertEqual([r["weight"] for r in rows[4:11]], [18, 46, 72, 84, 96, 108, 121])
        self.assertTrue(all(r["phase"] == "warmup" for r in rows[4:11]))
        self.assertEqual((rows[10]["completedSets"], rows[10]["failed"], rows[10]["notes"]), (0, True, "最后一次失败"))
        self.assertEqual((rows[11]["phase"], rows[11]["sets"], rows[11]["reps"]), ("work", 3, 6))
        self.assertEqual((rows[12]["weight"], rows[12]["perSide"], rows[12]["rest"]), (0, True, 75))
        self.assertIn("重量未注明", rows[12]["notes"])
        self.assertEqual([w["text"] for w in preview["warnings"]], ["步频"])

    def test_unmatched_distances_and_repetition_stopwatch(self):
        preview = self.preview("划船机1000米 3分42秒\n实心球投墙 1×100 4:30\n新动作 2×6\n深蹲 4×5 135lb\n卧推 3×5 最后一组失败")
        row, walls, unknown, pounds, finished, failed = preview["rows"]
        self.assertEqual((row["distanceMeters"],row["durationSeconds"],row["measure"]), (1000,222,"seconds"))
        self.assertEqual((walls["reps"],walls["durationSeconds"],walls["measure"]), (100,270,"reps"))
        self.assertIsNone(unknown["exerciseId"])
        self.assertIn("未匹配", preview["warnings"][0]["message"])
        self.assertEqual((pounds["sets"],pounds["reps"],pounds["weight"]), (4,5,61.23))
        self.assertEqual((finished["sets"],finished["completedSets"],failed["sets"],failed["failed"]), (2,2,1,True))
        row=self.preview("杠铃卧推 47公斤 4×6（休息90秒）")["rows"][0]
        self.assertEqual((row["name"],row["weight"],row["rest"]), ("平板卧推",47,90))
        row=self.preview("深蹲 5 组×3 次 @ 82.5kg")["rows"][0]
        self.assertEqual((row["weight"],row["sets"],row["reps"]),(82.5,5,3))

    def test_confirmed_actual_is_idempotent_and_keeps_analytics_honest(self):
        payload = {"date":DATE,"kind":"actual","confirm":True,"rows":self.preview()["rows"],"requestId":"same-batch-01"}
        self.assertFalse(self.records())
        created = self.apply(payload)
        self.assertEqual(created["created"], 16)
        self.assertEqual(self.apply(payload)["ids"], created["ids"])
        self.assertEqual(self.apply(payload)["created"], 0)
        current = self.records()
        self.assertEqual(len(current), 16)
        squats = [r for r in current if r["exerciseId"] == 1]
        self.assertEqual(sum(r["volume"] for r in squats), 1728)
        self.assertEqual([r["e1rm"] for r in squats if r["e1rm"] is not None], [115.2])
        self.assertTrue(any(r["failed"] and r["notes"] == "最后一次失败" for r in squats))
        with closing(self.store.connect()) as db:
            summary = review(self.store.state(db,2,DATE))["outboundSummary"]
        self.assertIn("4 组 × 5 秒", summary)
        self.assertNotIn("最后一次失败", summary)
        with self.assertRaises(ValueError):
            self.apply({**payload,"rows":payload["rows"][:1]})
        self.assertEqual(len(self.records()), 16)

    def test_plans_and_invalid_batches_leave_existing_records_consistent(self):
        plan = self.preview("卧推 2×8\n深蹲 30kg 3×6", "plan")["rows"]
        payload = {"date":DATE,"kind":"plan","confirm":True,"rows":plan}
        self.assertEqual([row["completedSets"] for row in plan], [0, 0])
        with self.assertRaises(ValueError):
            self.apply({**payload, "confirm":False})
        with self.assertRaises(ValueError):
            self.apply({**payload,"rows":[plan[0],dict(plan[1],weight=8000)]})
        self.assertFalse(self.records())
        self.apply({**payload,"rows":[dict(row,completedSets=row["sets"]) for row in plan]})
        self.assertEqual([r["completedSets"] for r in self.records()], [0,0])
        self.apply(payload,uid=1)
        self.assertEqual(len(self.records()), 2)


if __name__ == "__main__":
    unittest.main()
