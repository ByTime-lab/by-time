"""Local training-text parsing and atomic storage tests."""
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import workout_sets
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

    def test_chinese_units_per_set_effort_and_only_last_attempt_failed(self):
        [work]=self.preview("卧推八十公斤做了三组，每组五次，主观强度八点五")["rows"]
        self.assertEqual((work["weight"],work["sets"],work["reps"],work["effort"]),(80,3,5,8.5))
        rows=self.preview("卧推 80kg 5次，5次，4次 最后一组RPE9")["rows"]
        self.assertEqual([(r["reps"],r.get("effort")) for r in rows],[(5,None),(5,None),(4,9)])
        self.assertEqual([r["weight"] for r in self.preview("深蹲 20/60/80kg×5")["rows"]],[20,60,80])
        for separator in (" ","\n"):
            ok,failed=self.preview("卧推 80kg 4x5"+separator+"最后一组被压 RPE10")["rows"]
            self.assertEqual((ok["completedSets"],ok.get("effort"),failed["completedSets"],failed["effort"]),(3,None,0,10))
            self.assertTrue(failed["failed"])
        for mode in ("plan","actual"):
            rows=self.preview("坐姿划船 40kg 3组×10次 (RPE 7/7.5/8)",mode)["rows"]
            self.assertEqual([r["completedSets"] for r in rows],[int(mode=="actual")]*3)
            if mode=="plan":
                self.assertEqual([r["targets"]["effort"] for r in rows],[[7],[7.5],[8]])
            else:
                self.assertEqual([r["effort"] for r in rows],[7,7.5,8])
        self.assertTrue(self.preview("平板卧推 80kg 3×5@7.5/8")["warnings"])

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

    def test_independent_activation_compound_press_and_accessories(self):
        text = """03.08 W4 Day 2 推举训练
肩袖外旋 2×12

平板杠铃卧推\\
15kg ×8（45s）\\
35kg ×4（90s）\\
55kg ×2（120s）
Top Single
65–70kg ×1（RPE 7–8）
根据上一组的速度决定
休息3–4min
Back-off Sets
50–55kg 3×4（RPE 6.5–7）
组间休息2–3分钟
窄握卧推
35–40kg 2×6
坐姿绳索划船
25–30kg 3×8
上斜俯卧哑铃反向飞鸟
4公斤 2×8至10
身后绳索侧平举
7.5 kg 2×10–12"""
        preview = parse_preview(text, "plan", EXERCISES, reference_day=date(2025, 1, 1))
        rows = preview["rows"]
        self.assertEqual((preview["date"], preview["title"], preview["suggestedKind"]), ("2025-03-08", "推举训练", "plan"))
        self.assertFalse(preview["warnings"])
        self.assertEqual(len(rows), 10)
        self.assertEqual([r["exerciseId"] for r in rows], [83, 4, 4, 4, 4, 4, 40, 9, 84, 85])
        self.assertEqual([r["phase"] for r in rows], ["warmup"] * 4 + ["work"] * 6)
        self.assertEqual((rows[0]["sets"], rows[0]["reps"], rows[0]["name"]), (2, 12, "肩袖外旋"))
        self.assertEqual((rows[4]["setRole"], rows[5]["setRole"]), ("top", "backoff"))
        self.assertEqual(rows[4]["notes"], "根据上一组的速度决定")
        self.assertEqual(rows[4]["targets"], {"weight": [65, 70], "effort": [7, 8], "rest": [180, 240]})
        self.assertEqual(rows[5]["targets"], {"weight": [50, 55], "effort": [6.5, 7], "rest": [120, 180]})
        self.assertEqual((rows[-1]["weight"], rows[-1]["targets"]["reps"]), (7.5, [10, 12]))
        self.assertTrue(all(not row["completedSets"] for row in rows))
        self.assertFalse(self.records())
        self.apply({"date": DATE, "kind": "plan", "confirm": True, "rows": rows})
        saved = self.records()
        self.assertEqual((len(saved), len({w["setGroup"] for w in saved})), (18, 6))
        self.assertEqual([w["setIndex"] for w in saved[:9]], [1, 2, 1, 2, 3, 4, 5, 6, 7])
        self.assertNotEqual(saved[0]["setGroup"], saved[2]["setGroup"])
        self.assertTrue(all(not w["volume"] and not w["done"] and w["effort"] is None for w in saved))
        self.assertEqual(saved[5]["targets"], rows[4]["targets"])
        self.assertEqual(saved[8]["setRole"], "backoff")
        with closing(self.store.connect()) as db:
            a = workout_sets.preview(self.store, db, 2, DATE, 83, "plan")
            b = workout_sets.preview(self.store, db, 2, DATE, 4, "plan")
        self.assertEqual([w["phase"] for w in a["rows"]], ["warmup", "warmup"])
        self.assertEqual([w["phase"] for w in b["rows"]], ["warmup"] * 3 + ["work"] * 4)

    def test_independent_warmup_scope_and_explicit_override(self):
        for text in ("肩袖外旋 2x12", "肩袖外旋\n2组12次\n卧推\n50kg 3x6",
                     "肩袖外旋 2×12；平板卧推 20kg×8；45kg 3×5",
                     "肩袖外旋 2×12, 平板卧推 20kg×8 45kg 3×5",
                     "肩袖外旋 2×12 平板卧推 20kg×8 正式组 45kg 3×5"):
            with self.subTest(text=text):
                preview = self.preview(text)
                self.assertFalse(preview["warnings"])
                first, *rest = preview["rows"]
                self.assertEqual((first["exerciseId"], first["phase"], first["sets"], first["reps"]), (83, "warmup", 2, 12))
                self.assertTrue(all(w["exerciseId"] == 4 for w in rest))
                if rest:
                    self.assertEqual(rest[-1]["phase"], "work")
        rows = self.preview("热身组\n肩袖外旋 2×12\n弹力带划船 2×8\n正式组\n平板卧推 3×6")["rows"]
        self.assertEqual([w["phase"] for w in rows], ["warmup", "warmup", "work"])
        for text in ("正式组：肩袖外旋 1×12", "肩袖外旋（正式组）1×12", "肩袖外旋 1×12（正式组）"):
            self.assertEqual(self.preview(text)["rows"][0]["phase"], "work")
        self.assertEqual(self.preview("热身：肩袖外旋 2×8\n平板卧推 1×5")["rows"][1]["phase"], "work")

    def test_phase_inference_stops_at_named_exercises_and_does_not_assume_a_ramp(self):
        rows = self.preview("深蹲 20kg×8 45kg×4 65kg×3 65kg×3\n卧推 20kg×8\n硬拉 70kg 3×6")["rows"]
        self.assertEqual([r["phase"] for r in rows], ["warmup"] * 2 + ["work"] * 4)
        rows = self.preview("卧推 30kg×8 20kg×5 50kg 3×5")["rows"]
        self.assertTrue(all(r["phase"] == "work" for r in rows))
        rows = self.preview("卧推 20kg×8\n60kg 2×6\n未知拉伸\n2×9\n硬拉 60kg×5")["rows"]
        self.assertEqual([r["exerciseId"] for r in rows], [4, 4, None, 5])
        self.assertEqual(rows[2]["name"], "未知拉伸")
        self.assertEqual(rows[-1]["phase"], "work")

    def test_spoken_load_and_individual_effort(self):
        for example in ("卧推80公斤做了3组，每组5次，RPE8", "卧推80kg×5×3@8", "卧推 3 sets of 5 @ 80kg RPE8",
                        "卧推 80公斤 3组 每组5下 主观强度8", "卧推 每组5次 共3组 重量80公斤 费力程度8"):
            parsed=self.preview(example)
            self.assertEqual(parsed["warnings"], [], example)
            move,=parsed["rows"]
            self.assertEqual([move[k] for k in ("exerciseId","weight","sets","reps","effort")], [4,80,3,5,8])
        parsed=self.preview("肩袖外旋 2×15\n杠铃卧推 80kg 5,5,4 RPE 8/8.5/9")
        first,*bench=parsed["rows"]
        self.assertEqual((first["exerciseId"],first["phase"]),(83,"warmup"))
        self.assertEqual([(w["reps"],w["effort"]) for w in bench],[(5,8),(5,8.5),(4,9)])
        with self.assertRaisesRegex(ValueError,"逐组"):
            self.preview("卧推 80kg 5,5,4 @8/9")
        self.assertEqual([w["weight"] for w in self.preview("卧推 80kg×5 @8 / 85kg×3 @9")["rows"]],[80,85])
        for gap in (",","\n"):
            a,b=self.preview("卧推 80kg 3×5"+gap+"最后一组 RPE 9")["rows"]
            self.assertEqual((a["sets"],a.get("effort"),b["sets"],b["effort"]),(2,None,1,9))

    def test_notations_rest_side_clock_and_effort(self):
        for text in ("卧推 52.5kg 3组×5次", "杠铃卧推 ３组，每组５次＠５２．５公斤",
                     "卧推 3X5 @52.5kg", "卧推 3乘5，52.5公斤", "卧推 3×5（52.5公斤）", "卧推 52.5kg ×5 3 sets", "卧推 52.5公斤 3组5次", "卧推 52.5kg ×5×3",
                     "卧推 52.5kg ×5 3组", "卧推 52.5公斤 5次×3组", "卧推 52.5kg 3组 每组5次"):
            with self.subTest(text=text):
                row, = self.preview(text)["rows"]
                self.assertEqual((row["exerciseId"], row["sets"], row["reps"], row["weight"]), (4, 3, 5, 52.5))
        rows = self.preview("W2D1 辅助练习\n1. 单臂哑铃划船 每侧 3x8 12.5kg\n组间休息2分30秒\nRPE8\n"
                            "2. 平板支撑 3组每组30秒（45秒）\n3. 慢跑 2公里 12:32")["rows"]
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0]["perSide"])
        self.assertEqual((rows[0]["rest"], rows[0]["effort"]), (150, 8))
        self.assertEqual((rows[1]["durationSeconds"], rows[1]["rest"]), (30, 45))
        self.assertEqual((rows[2]["distanceMeters"], rows[2]["durationSeconds"]), (2000, 752))
        rows = self.preview("平板卧推\n热身组\n空杆×10\n第二组 30kg * 5\n正式组\n45kg 2×6")["rows"]
        self.assertEqual([w["phase"] for w in rows], ["warmup", "warmup", "work"])
        self.assertEqual(rows[0]["reps"], 10)
        self.assertIn("空杆", rows[0]["notes"])

    def test_reverse_quantities_distances_and_notes_are_not_extra_sets(self):
        text = ("肩袖外旋每侧 12次，2组；主项：卧推 20kg×8（强度 6；60秒） 45kg 3×5\n"
                "引体向上 8次\n平板支撑 30秒×3组（45秒）\n划船机 4×500米（休息90秒）\n慢跑 2组每组1.5公里")
        preview = self.preview(text)
        self.assertFalse(preview["warnings"])
        cuff, warm, work, pull, plank, row, run = preview["rows"]
        self.assertEqual((cuff["exerciseId"], cuff["phase"], cuff["sets"], cuff["reps"], cuff["perSide"]),
                         (83, "warmup", 2, 12, True))
        self.assertEqual((warm["exerciseId"], warm["phase"], warm["effort"], warm["rest"]), (4, "warmup", 6, 60))
        self.assertEqual((work["phase"], work["sets"]), ("work", 3))
        self.assertEqual((pull["sets"], pull["reps"]), (1, 8))
        self.assertEqual((plank["durationSeconds"], plank["sets"], plank["rest"]), (30, 3, 45))
        self.assertEqual((row["measure"], row["distanceMeters"], row["sets"], row["reps"], row["rest"]),
                         ("activity", 500, 4, 1, 90))
        self.assertEqual((run["distanceMeters"], run["sets"]), (1500, 2))
        self.apply({"date": DATE, "kind": "actual", "confirm": True, "rows": preview["rows"]})
        self.assertEqual(self.records()[-2]["distanceMeters"], 500)

    def test_punctuation_aliases_separate_note_and_non_destructive_conflict(self):
        p = self.preview("单臂哑铃划船 3×10（每侧） 15kg（RPE 8/120秒）\n组间休息180秒")
        row, = p["rows"]
        self.assertTrue(row["perSide"])
        self.assertEqual((row["weight"], row["rest"], row["effort"]), (15, 120, 8))
        self.assertIn("冲突", p["warnings"][0]["message"])
        p = self.preview("肩袖外旋\n肩袖外旋 1×12\n卧推\nTop Set\n65kg ×1\nBack-off Sets\n55kg 2×5")
        self.assertEqual([w["exerciseId"] for w in p["rows"]], [83, 4, 4])
        self.assertEqual([w.get("setRole") for w in p["rows"]], [None, "top", "backoff"])

    def test_ranges_are_one_prescription_and_not_measured_values(self):
        text = "实际\n卧推 60kg—65kg 2×5–6（RPE 7-8，90s）\n平板支撑 3×30~45秒"
        preview = self.preview(text)
        first, second = preview["rows"]
        self.assertEqual(preview["suggestedKind"], "actual")
        self.assertEqual((first["weight"], first["reps"], first["effort"], second["durationSeconds"]), (None,)*4)
        self.assertEqual(first["rest"], 90)
        data = {"date": DATE, "kind": "actual", "confirm": True, "rows": preview["rows"]}
        with self.assertRaises(ValueError):
            self.apply(data)
        self.assertFalse(self.records())
        first.update(weight=62.5, reps=5, effort=7.5)
        second.update(durationSeconds=33)
        self.apply(data)
        saved = self.records()
        self.assertEqual(sum(w["volume"] for w in saved), 625)
        self.assertEqual((saved[0]["weight"], saved[0]["reps"], saved[0]["effort"]), (62.5, 5, 7.5))
        self.assertEqual((saved[-1]["durationSeconds"], saved[-1]["targets"]["durationSeconds"]), (33, [30, 45]))
        self.assertEqual(self.preview("卧推 50–55kg 3×6")["suggestedKind"], "plan")

    def test_date_cycle_titles_multi_day_and_invalid_measurements(self):
        for label in ("2025年4月6日", "2025-04-06", "2025/04/06", "2025.04.06"):
            p = self.preview(label + " 第三周 第2天 肩部训练\n身后绳索侧平举\n7.5 kg 3×10")
            self.assertEqual((p["date"], p["title"]), ("2025-04-06", "肩部训练"))
            self.assertEqual(p["rows"][0]["weight"], 7.5)
        for text in ("2025-02-29\n深蹲 2×8", "1.2\n卧推 2×6\n1.3\n深蹲 2×6", "计划\n卧推 3×5\n实际\n卧推 3×4",
                     "\n".join(["卧推 3×4"]*101), "字"*12001):
            with self.subTest(text=text[:24]), self.assertRaises(ValueError):
                self.preview(text)
        for line in ("卧推 70-60kg 3×5", "卧推 0×6", "卧推 -10kg ×5", "深蹲 3×6 @85%1RM",
                     "深蹲 3×6（RPE 11）", "深蹲 60kg 3×6（休息70分钟）", "深蹲 8000kg ×5", "深蹲 50kg", "卧推 90×5×3", "卧推 90×5", "深蹲 3×8 - 20kg"):
            with self.subTest(line=line):
                p = self.preview(line)
                self.assertTrue(p["warnings"])
                self.assertTrue(p["rows"][0]["invalid"])
        self.assertTrue(self.preview("休息60秒\n深蹲 1×8")["warnings"])

    def test_new_exercise_requires_confirmation_reuses_rows_and_is_profile_local(self):
        p = self.preview("窄距卧推 2×8\n折线拉举\n4kg ×8\n7kg 3×5\n坐姿划船 12kg 2×6", "plan")
        self.assertEqual([w["exerciseId"] for w in p["rows"]], [40, None, None, 9])
        self.assertEqual([w["name"] for w in p["rows"][1:3]], ["折线拉举", "折线拉举"])
        draft = dict(name="折线拉举", kind="力量", bodyPart="肩部", equipment="哑铃", confirm=True)
        data = dict(date=DATE, kind="plan", rows=p["rows"], confirm=True, individualSets=True, requestId="create-new-test")
        with self.assertRaises(ValueError):
            self.apply(data)
        for row in p["rows"][1:3]:
            row["newExercise"] = draft
        with closing(self.store.connect()) as db:
            self.assertEqual(self.store.exercises(db, 2), EXERCISES)
        first = self.apply(data)
        self.assertEqual(self.apply(data)["ids"], first["ids"])
        with closing(Store(self.store.path).connect()) as db:
            catalog = self.store.exercises(db, 2)
            self.assertEqual(len(catalog), len(EXERCISES) + 1)
            self.assertTrue(catalog[-1]["custom"])
            self.assertEqual(self.store.exercises(db, 1), EXERCISES)
            ident = catalog[-1]["id"]
            self.assertEqual(parse_preview("折线 拉举 3×8", "actual", catalog)["rows"][0]["exerciseId"], ident)
            self.assertEqual([w["exerciseId"] for w in self.store.records(db, 2, "workouts")], [40]*2+[ident]*4+[9]*2)
            self.assertEqual(len(workout_sets.preview(self.store, db, 2, DATE, ident)["rows"]), 4)
            with self.assertRaises(ValueError):
                workout_sets.preview(self.store, db, 1, DATE, ident)
            with self.assertRaises(ValueError):
                self.store.write(db, 1, "workouts", "POST", None, {"exerciseId": ident})
            self.assertEqual(self.store.state(db, 2, DATE)["exercises"][-1]["name"], "折线拉举")
        with self.assertRaises(ValueError):
            self.apply(dict(data, rows=[dict(p["rows"][0], exerciseId=ident)]), uid=1)

    def test_invalid_drafts_and_late_errors_leave_no_custom_actions_or_workouts(self):
        draft = {"name": "波形拉伸", "confirm": True}
        row = dict(self.preview("波形拉伸 2×8")["rows"][0], newExercise=draft)
        data = dict(date=DATE, kind="actual", confirm=True, individualSets=True)
        for change in ({"confirm": False}, {"name": " 卧 推 "}, {"name": "肩袖外旋"}, {"name": "Bench Press"},
                       {"name": "<测试>"}, {"name":"123"}, {"name": "字"*61}, {"equipment": "超能力"},
                       {"bodyPart": []}, {"kind": "虚构"}, {"user_id": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.apply(dict(data, rows=[dict(row, newExercise={**draft, **change})]))
        for invalid in (dict(row, exerciseId=1), dict(row, weight=1500), dict(row, targets={"effort": [4, 21]}),
                        dict(row, targets={"weight": [20, 5]}), dict(row, targets={"reps": [True, 4]}),
                        dict(row, setRole="wrong"), dict(row, sets=100, completedSets=99),
                        dict(row, newExercise={**draft, "kind": "活动度"})):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.apply(dict(data, rows=[row, invalid]))
        with closing(self.store.connect()) as db:
            self.assertEqual(self.store.exercises(db, 2), EXERCISES)
            self.assertFalse(self.store.records(db, 2, "workouts"))
            for table in ("workout_set_sessions", "workout_set_members", "workout_imports"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0], 0)

    def test_plan_targets_survive_editing_and_completion_but_not_replacement(self):
        rows = self.preview("卧推\n顶单\n60–65kg ×1 @7\n回退组\n45–50kg 2×6", "plan")["rows"]
        self.apply(dict(date=DATE, kind="plan", confirm=True, rows=rows))
        with closing(self.store.connect()) as db, db:
            def step(ident, action, **fields):
                saved = self.store.records(db, 2, "workouts")
                workout_sets.step(self.store, db, 2, dict(date=DATE, id=ident, action=action, requestId="testing-"+action,
                                                          revision=workout_sets.revision(db, 2, saved), **fields))
            db.execute("BEGIN IMMEDIATE")
            first, second, third = self.store.records(db, 2, "workouts")
            step(first["id"], "complete", weight=62.5, reps=1)
            step(second["id"], "replace", exerciseId=1)
        first, second, third = self.records()
        self.assertEqual(first["targets"], {"weight": [60, 65], "effort": [7]})
        self.assertEqual((first["weight"], first["effort"], first["setRole"]), (62.5, None, "top"))
        for row in (second, third):
            self.assertNotIn("targets", row)
            self.assertNotIn("setRole", row)
            self.assertEqual((row["exerciseId"],row["weight"]), (1,0))


if __name__ == "__main__":
    unittest.main()
