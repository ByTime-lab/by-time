"""Only disposable plans and synthetic, unperformed sets."""
from contextlib import closing
from unittest import TestCase, mock
from uuid import uuid4

from backend import training_chat as chat, training_chat_model, training_sheet, workout_sets
from backend.store import Store
from test_training_chat import ChatFixture, THIRD, FOURTH

PULL = "硬拉\n55×5 → 85×3 → 100×2 → 125×1 → 145kg 1×1\n117.5kg 4×5，"
PUSH = "停顿卧推\n20×8 → 45×5 → 65×3\n77.5kg 4×5"
BATCH = "\n".join([PULL, PUSH, "停顿深蹲\n20×6 → 55×5 → 75×5\n87.5kg 3×3", "高位下拉 37.5kg 3×8"])


class PastedPlan(ChatFixture, TestCase):
    def test_apply_roundtrip_in_order_execution_idempotent_and_undo(self):
        self.start()
        self.say(THIRD)
        initial = self.say(FOURTH)
        self.assertEqual(initial["total"],18)
        before = self.records()
        with mock.patch.object(training_chat_model, "_codex") as model:
            packet = self.request(BATCH, engine="codex")
            self.assertEqual(training_chat_model.preview(self.store,self.db,self.uid,self.today,packet,desktop=True),
                             {"localOnly": True})
            draft = self.say(BATCH)
            model.assert_not_called()
        self.assertTrue(draft["draft"],draft["reply"])
        self.assertEqual(draft["savedText"],initial["text"])
        self.assertEqual(draft["total"],25)
        self.assertEqual(self.records(),before)
        self.assertEqual([r["stage"] for r in draft["rows"]],["热身"]*4+["顶单","回退"]+
                         (["热身"]*3+["正式"])*2+["正式"])
        self.assertEqual([r["sets"] for r in draft["rows"]],[1]*5+[4]+[1]*3+[4]+[1]*3+[3,3])
        self.assertEqual(draft["rows"][5]["breakText"],initial["rows"][5]["breakText"])
        self.assertEqual(draft["rows"][9]["cue"],initial["rows"][6]["cue"])
        self.assertEqual(draft["rows"][-1]["name"],"高位下拉")
        for name in ("传统硬拉","停顿卧推","停顿深蹲","高位下拉"):
            self.assertIn(name,draft["reply"])
        apply = self.request(action="apply")
        saved = self.post(apply)
        self.assertEqual(saved["savedText"],draft["text"])
        self.assertFalse(saved["draft"])
        self.assertTrue(saved["canStart"])
        self.assertTrue(self.post(apply)["replayed"])
        self.assertFalse(self.say(BATCH)["draft"])
        self.assertEqual(len(self.records()),25)
        self.assertEqual(saved["completed"],0)
        with closing(Store(self.store.path).connect()) as db:
            self.assertEqual(chat.read(self.store,db,self.uid,self.today)["text"],draft["text"])
        self.assertEqual([r["weight"] for r in training_sheet.order(self.records())],
                         [55,85,100,125,145]+[117.5]*4+[20,45,65]+[77.5]*4+[20,55,75]+[87.5]*3+[37.5]*3)
        self.assertEqual(self.say(action="undo")["text"],initial["text"])
        self.assertEqual(self.records(),before)

    def test_single_list_no_verb_and_chaining_two_drafts(self):
        start = self.start()
        first = self.say(PULL)
        self.assertTrue(first["draft"],first["reply"])
        self.assertEqual(first["rows"][5]["dose"],"4×5")
        self.assertEqual(first["rows"][6:],start["rows"][6:])
        second = self.say(PUSH)
        self.assertEqual(second["rows"][5]["load"],"117.5kg")
        self.assertEqual(self.say(action="undo")["text"],first["text"])
        self.assertEqual(self.say(action="apply")["savedText"],first["text"])

    def test_malformed_or_protected_section_never_partially_changes_previous_draft(self):
        self.start()
        first = self.say(PUSH)
        before = self.records()
        for extra in ["卧推也加重", "卧推 50kg 0×5", "卧推 45kg 2×3，跑步20分钟",
                      "再加未知动作 99kg 3×5", "硬拉 120kg 4×4","卧推 1300kg 3×8",
                      "如果这样改好吗？","不要改计划","卧推 60kg 4×6 →"]:
            reply = self.say(PULL+"\n"+extra)
            self.assertEqual(reply["text"],first["text"],extra)
            self.assertEqual(reply["edition"],first["edition"],extra)
        self.assertEqual(self.records(),before)

    def test_empty_day_numbers_units_triple_and_set_count_reduction(self):
        self.read()
        draft = self.say("请同时修改以下动作：\n1. 卧推 ６０ 公斤 ３组 x ８次\n2、深蹲 80×4×6\n• 高位下拉 30 3×8")
        self.assertTrue(draft["draft"],draft["reply"])
        self.assertEqual(draft["total"],10)
        saved = self.say(action="apply")
        self.assertEqual(saved["savedText"],draft["text"])
        reduced = self.say("卧推55kg 2×6，深蹲85kg 3×5")
        self.assertEqual(reduced["total"],8)
        self.assertEqual(self.say(action="apply")["text"],reduced["text"])
        self.assertEqual(self.say(action="undo")["text"],saved["text"])

    def test_unchanged_completed_prefix_is_kept_and_changes_to_it_are_denied(self):
        first = self.start()["rows"][0]
        with self.db:
            workout_sets.step(self.store,self.db,2,dict(action="complete",requestId=uuid4().hex,
                revision=workout_sets.revision(self.db,2,self.store.records(self.db,2,"workouts")),
                date=self.today, id=first["id"], weight=52.5,reps=4))
        self.read()
        before = self.records()
        denied = self.say(PUSH+"\n"+PULL)
        self.assertFalse(denied["draft"])
        self.assertIn("已有实绩",denied["reply"])
        self.assertEqual(self.records(),before)
        draft = self.say(BATCH.replace("55×5 → 85","60×5 → 85"))
        self.assertTrue(draft["draft"],draft["reply"])
        saved = self.say(action="apply")
        self.assertEqual(saved["completed"],1)
        self.assertEqual(self.records()[0],before[0])
        self.assertEqual(saved["rows"][0]["actual"]["weight"],52.5)
        self.assertEqual(saved["text"],draft["text"])

    def test_legacy_aggregate_and_new_exercise_keep_native_order(self):
        with self.db:
            for eid in (4,5):
                self.store.write(self.db,2,"workouts","POST",None,dict(date=self.today,exerciseId=eid,
                    sets=3,reps=4,weight=60))
        before = self.read()
        draft = self.say(PUSH+"\n高位下拉 30kg 3×8")
        self.assertTrue(draft["draft"],draft["reply"])
        applied = self.say(action="apply")
        self.assertEqual(applied["text"],draft["text"])
        self.assertEqual(self.say(action="undo")["text"],before["text"])

    def test_later_failure_rolls_back_insertions_and_keeps_draft(self):
        self.start()
        draft = self.say(BATCH)
        before = self.records()
        with mock.patch.object(chat.Session,"_insert_in_place",side_effect=workout_sets.StaleWorkout("冲突")):
            with self.assertRaises(workout_sets.StaleWorkout):
                self.say(action="apply")
        self.assertEqual(self.records(),before)
        self.assertEqual(self.read()["text"],draft["text"])
        self.assertTrue(self.view["draft"])

    def test_clear_multi_weight_changes_can_be_given_on_separate_lines(self):
        start = self.start()
        raw = "请把硬拉回退改到112.5公斤\n停顿卧推调整为75kg\n停顿深蹲降到85"
        self.assertEqual({"localOnly":True},training_chat_model.preview(
            self.store,self.db,2,self.today,self.request(raw,engine="codex"),desktop=True))
        draft = self.say(raw)
        self.assertTrue(draft["draft"],draft["reply"])
        self.assertEqual(draft["savedText"],start["savedText"])
        self.assertEqual([r["weight"] for r in draft["rows"][5:8]],[112.5,75,85])
        self.assertEqual(self.say(action="apply")["savedText"],draft["text"])

    def test_unlabelled_work_is_reused_instead_of_leaving_extra_work_sets(self):
        with self.db:
            for sets,weight,reps in ((1,120,1),(3,100,5)):
                self.store.write(self.db,2,"workouts","POST",None,dict(date=self.today,exerciseId=5,
                    sets=sets,reps=reps,weight=weight))
        start = self.read()
        draft = self.say(PULL.replace("\n117","→117"))
        self.assertTrue(draft["draft"],draft["reply"])
        self.assertEqual(draft["total"],9)
        self.assertEqual(draft["rows"][-1]["setRole"],"backoff")
        self.assertEqual(draft["rows"][-2]["setRole"],"top")
        self.assertEqual(self.say(action="apply")["savedText"],draft["text"])
        self.assertEqual(self.say(action="undo")["text"],start["text"])
