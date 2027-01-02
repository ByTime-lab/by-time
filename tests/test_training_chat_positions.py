"""A replacement must not join two exercises in the native set editor."""
from unittest import TestCase

from backend import workout_sets
from test_training_chat import ChatFixture, PLAN


class Positions(ChatFixture, TestCase):
    def bench(self):
        return next(w for w in self.view["rows"] if w["exerciseId"] == 4)

    def verify(self, expected):
        rows = self.records()
        subset = [w for w in rows if w["exerciseId"] in (4, 7)]
        self.assertEqual([w["exerciseId"] for w in subset], expected)
        groups = {}
        for w in subset:
            members = [x for x in rows if x.get("setGroup") == w["setGroup"]]
            self.assertEqual({m["exerciseId"] for m in members}, {w["exerciseId"]})
            groups[w["setGroup"]] = len(members)
            if not any(m["completedSets"] for m in members):
                view = workout_sets.preview(self.store,self.db,self.uid,self.today,w["exerciseId"],"plan",w["id"])
                self.assertEqual(len(view["rows"]),len(members))
        return list(groups.values())

    def test_single_set_movement_and_undo_restore_the_native_groups(self):
        self.start()
        before = self.records()
        self.say(action="edit",key=self.bench()["key"],index=2,fields=dict(exerciseId=7,weight=30))
        self.assertEqual(self.records(),before)
        draft = self.view["text"]
        self.say(action="apply")
        self.assertEqual(self.verify([4,7,4,4]),[1,1,2])
        self.assertEqual(self.view["text"],draft)
        self.assertEqual([w["id"] for w in before],[w["id"] for w in self.records()])
        self.say(action="undo")
        self.assertEqual(self.verify([4,4,4,4]),[4])
        self.assertEqual(self.view["text"],PLAN)
        self.assertEqual(self.records(),before)

    def test_natural_replacement_obeys_ordinal_and_does_not_roll_back_new_actual(self):
        self.start()
        self.say("把停顿卧推第二组换成推举")
        self.assertTrue(self.view["draft"])
        self.assertEqual(sum(r["sets"] for r in self.view["rows"] if r["exerciseId"]==7),1)
        self.say("就按这版")
        self.assertEqual(self.verify([4,7,4,4]),[1,1,2])
        self.say("推举第一组30公斤做了4次，RPE7，帮我记下")
        self.assertEqual(self.view["completed"],1)
        actual = next(w for w in self.records() if w["completedSets"])
        self.assertEqual(actual["exerciseId"],7)
        self.say("撤销上次修改")
        self.assertEqual(next(w for w in self.records() if w["completedSets"]),actual)
        self.verify([4,7,4,4])

    def test_per_side_replacement_releases_old_prescription(self):
        self.start()
        old = next(r for r in self.view["rows"] if r.get("perSide"))
        self.say(action="edit",key=old["key"],fields=dict(exerciseId=7,weight=20))
        self.say(action="apply")
        new = next(r for r in self.view["rows"] if r["exerciseId"]==7)
        self.assertFalse(new.get("perSide"))
        self.assertFalse(new.get("targets"))
        self.assertEqual(self.say(action="undo")["text"],PLAN)

    def test_same_exercise_different_phases_requires_scope(self):
        self.start()
        result = self.say("把硬拉换成推举")
        self.assertIn("？",result["reply"])
        self.assertFalse(result["draft"])
        self.assertEqual(result["savedText"],PLAN)
        self.say("只把硬拉回退组换成推举")
        self.assertTrue(self.view["draft"])
        self.assertIn("顶单 130kg", self.view["text"])
        self.assertEqual(sum(r["sets"] for r in self.view["rows"] if r["exerciseId"]==7),3)

    def test_viewing_an_empty_day_never_proposes_an_unsolicited_new_plan(self):
        with self.db:
            self.store.write(self.db,self.uid,"workouts","POST",None,dict(
                date=self.yesterday,exerciseId=4,weight=68,reps=6,sets=4,done=True))
        self.read()
        self.say("今天练什么")
        self.assertFalse(self.view["draft"])
        self.assertEqual(self.view["total"],0)
        self.assertTrue(self.say("按上次安排")["draft"])

    def test_changing_machine_does_not_transfer_the_cable_stack_weight(self):
        with self.db:
            self.store.write(self.db,self.uid,"workouts","POST",None,dict(
                date=self.today,exerciseId=44,weight=48,reps=8,sets=3,done=False))
        self.read()
        first=self.say("用大剪刀下拉")
        self.assertTrue(first["rows"][0]["weightUnknown"])
        self.assertIn("负重待填",first["reply"])
        self.say("再改到52公斤")
        self.say("按这版改")
        self.assertIn("悍马机大剪刀下拉 52kg 3×8",self.view["savedText"])
        self.say("撤回最后一步")
        self.assertIn("高位下拉 48kg 3×8",self.view["savedText"])
        other=self.say("用大剪刀下拉，还是48公斤")
        self.assertIn("悍马机大剪刀下拉 48kg 3×8",other["text"])

    def test_one_quantity_for_two_movements_never_applies_to_only_the_first(self):
        self.start()
        self.say("卧推和深蹲都加到85公斤")
        self.assertEqual(self.view["savedText"],PLAN)
        self.assertIn("？",self.view["reply"])

    def test_utterance_saying_today_is_not_saved_to_a_selected_history_day(self):
        self.browse = self.today
        self.today = self.yesterday
        with self.db:
            self.store.write(self.db,self.uid,"workouts","POST",None,dict(
                date=self.today,exerciseId=4,weight=68,reps=6,sets=3,done=False))
        self.read()
        self.say("今天卧推第一组68公斤做完了6次，帮我记下")
        self.assertEqual(self.view["completed"],0)
        self.assertFalse(self.records(self.browse))
