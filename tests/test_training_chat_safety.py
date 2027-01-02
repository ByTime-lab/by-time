"""Exercise names, versioned set scope, negative language and protected actuals."""
from datetime import date, timedelta
from time import time
from unittest import TestCase

from backend import focus_clock, training_chat, workout_sets
from test_training_chat import ChatFixture, FIRST, SECOND, THIRD, FOURTH, EXPECTED, PLAN


class Safety(ChatFixture, TestCase):
    def bench(self, done=0, **extras):
        with self.db:
            row = self.store.write(self.db, self.uid, "workouts", "POST", None, dict(
                exerciseId=4, date=self.today, sets=3, completedSets=done, reps=6, weight=63, rest=100, **extras))
        self.read()
        return row["id"]

    def loads(self):
        return [r["weight"] for r in self.view["rows"] for _ in range(r["sets"])]

    def test_no_action_or_hypothesis_does_not_mutate(self):
        self.bench()
        old = self.records()
        for text in ("卧推75kg", "卧推能加到72吗", "卧推不加到70", "别把卧推加到70", "我没说要改到80",
                     "卧推先保持不变，原来想加到73", "如果第一组 RPE 9，帮我记下再降到55会怎样",
                     "卧推第一组63公斤做完6次，别帮我记下", "只复制卧推63的训练单",
                     "明天卧推改到68", "我说的是昨天", "先停，腰痛，今天不做卧推了",
                     "以后都不做卧推", "也许改到85", "我只是想知道改到75的原因"):
            with self.subTest(text=text):
                self.say(text)
                self.assertEqual(self.records(), old, text)
                self.assertFalse(self.view["draft"], text)

    def test_half_understood_batch_never_commits_a_subset(self):
        self.start()
        before = self.records()
        self.say("回退组改到116，卧推也改一下，再去掉下拉")
        self.assertEqual(self.records(), before)
        self.assertIn("？", self.view["reply"])
        self.say("硬拉回退改到116，热身也加重，卧推第二组改到82")
        self.assertEqual(self.records(), before)
        self.assertTrue(self.view["draft"] or "？" in self.view["reply"])

    def test_conflicting_numbers_and_another_day_cannot_be_written_to_today(self):
        self.bench()
        old = self.records()
        for text in ("卧推加到68到70公斤", "卧推第二组改到67.5或70", "卧推改到65–70kg",
                     "卧推加到65，第二组多歇30秒", "卧推从63改到68，顺便把次数改到8次",
                     "我昨天卧推第一组63公斤做完了6次，帮我记下",
                     "卧推第一组原来63kg，实际65kg做完6次，帮我记下",
                     "卧推第一组63kg做了6次帮我记下，剩下两组降到58或60",
                     "卧推第一组63kg做完了6次帮我记下，剩下两组休息改到90"):
            with self.subTest(text=text):
                self.say(text)
                self.assertEqual(self.records(),old)
                self.assertFalse(self.view["draft"])

    def test_a_previously_selected_set_cannot_be_retargeted_silently(self):
        self.bench()
        self.say("卧推第二组改到65")
        with self.db:
            self.store.write(self.db,2,"workouts","PUT",self.records()[1]["id"],dict(weight=69))
        original=self.records()
        self.read()
        self.say("再加5")
        self.assertEqual(self.records(),original)
        self.assertIn("？",self.view["reply"])
        self.say("卧推第二组再加5")
        self.assertEqual(self.loads(),[63,74,63])

    def test_feedback_preference_scope_and_conflict(self):
        self.start()
        self.say(action="preference", askFirst=False)
        self.assertFalse(self.view["askFirst"])
        self.say(SECOND)
        self.assertTrue(self.view["askFirst"])
        self.assertIn("没有明显疲惫感",self.view["feedback"])
        with self.db:
            self.store.write(self.db, 2, "metrics", "POST", None, dict(date=self.today, fatigue=8))
        v = self.read()
        self.assertEqual(v["rating"], 8)
        self.assertIn("没有明显疲惫感",v["feedback"])
        self.assertNotIn("累不累", self.say(FIRST)["reply"])
        tomorrow = (date.today()+timedelta(days=1)).isoformat()
        nxt = training_chat.read(self.store,self.db,2,tomorrow)
        self.assertTrue(nxt["askFirst"])
        self.assertFalse(nxt["feedback"])
        self.assertFalse(nxt["messages"])
        self.assertFalse(training_chat.read(self.store,self.db,1,self.today)["feedback"])
        self.assertEqual(self.view["savedText"], PLAN)

    def test_explicit_ganged_command_and_explanation(self):
        self.start()
        self.say("硬拉热身把100改到105，115改到120，回退组改到115，今天去掉Pallof Press")
        self.assertFalse(self.view["draft"])
        self.assertEqual(self.view["savedText"], EXPECTED)
        self.assertEqual(self.say("怎么把115改到120了？")["savedText"], EXPECTED)
        self.assertEqual(self.say(action="undo")["savedText"], PLAN)

    def test_split_utterances_and_relative_followup(self):
        self.bench()
        self.assertIn("？", self.say("卧推只改第二组")["reply"])
        self.say("加到 67")
        self.assertEqual(self.loads(),[63,67,63])
        self.assertTrue(self.say("再加一点")["draft"])
        self.assertEqual(self.loads(),[63,69.5,63])
        self.say("刚才那个不动")
        self.assertEqual([w["weight"] for w in self.records()],[63,67,63])
        self.say("撤回最后一步")
        self.assertEqual(self.loads(),[63,67,63])

    def test_ambiguous_target_resolved_in_followup(self):
        self.start()
        self.assertRegex(self.say("硬拉改到115")["reply"],r"顶单.*回退")
        self.assertEqual(self.view["text"],PLAN)
        self.say("指的是回退组")
        self.assertIn("回退 115kg 3×4",self.view["savedText"])
        self.assertIn("顶单 130kg",self.view["savedText"])

    def test_absolute_number_of_a_completed_set_never_redirected(self):
        original = self.bench(1)
        start, end = int(time())-50, int(time())+95
        with self.db:
            focus_clock._write(self.db, 2, self.today, start, original, end)
        self.read()
        self.say("卧推第1组改到71")
        self.assertEqual(self.loads(),[63,63,63])
        self.say("卧推第2组改到69")
        self.assertEqual(self.loads(),[63,69,63])
        self.assertEqual(self.view["restUntil"], end)
        self.assertEqual(focus_clock.read(self.db,2,self.today)["startedAt"],start)
        self.assertEqual(sum(w["volume"] for w in self.records()),63*6)
        self.assertEqual(self.records()[0]["id"],original)

    def test_actual_failure_needs_explicit_miss_count_and_cannot_be_overwritten(self):
        self.bench()
        self.say("卧推第一组63kg失败，成功0次，帮我记下")
        self.assertEqual(self.view["failed"],0)
        self.say("卧推第一组63kg成功0次，失败2次，帮我记下")
        self.assertEqual(self.view["failed"],1)
        self.assertEqual(self.view["completed"],0)
        actual = next(w for w in self.records() if w.get("failed"))
        self.assertEqual(actual["failedReps"],2)
        self.say("卧推第一组63kg成功0次，失败2次，帮我记下")
        self.assertEqual(self.view["failed"],1)
        self.say("卧推第一组63kg做完了，6次，帮我记下")
        self.assertEqual(self.view["completed"],0)
        self.assertEqual(next(w for w in self.records() if w.get("failed")),actual)

    def test_manual_and_dialogue_share_draft_and_undo_chain(self):
        self.start()
        self.say(THIRD)
        first = self.view["text"]
        key = self.view["rows"][6]["key"]
        self.say(action="edit", key=key, index=2, fields=dict(weight=82))
        self.assertEqual(self.view["savedText"],PLAN)
        self.assertIn("82kg",self.view["text"])
        self.assertEqual([r["weight"] for r in self.view["rows"] if r["changed"]],[82])
        self.say("再加2")
        self.assertIn("84kg",self.view["text"])
        self.say(action="undo")
        self.assertIn("82kg",self.view["text"])
        self.say(action="undo")
        self.assertEqual(self.view["text"],first)
        self.assertEqual(self.view["edition"],1)
        self.say(FOURTH)
        self.assertEqual(self.view["savedText"],first)

    def test_recent_history_and_plan_row_are_different(self):
        self.start()
        question = self.say("上次 Pallof Press 做了多少？")
        self.assertIn("12kg",question["reply"])
        self.assertIn("3组",question["reply"])
        self.say("硬拉回退改到115")
        self.assertIn("130kg",self.say("计划里的上一组是多少？")["reply"])
        self.assertNotIn("130kg",self.say("刚才实际做的上一组呢？")["reply"])
        self.assertEqual(self.view["completed"],0)
