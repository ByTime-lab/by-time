"""Exercise-safe persistence and true text importer round trips."""
from datetime import date, timedelta
from unittest import TestCase
from uuid import uuid4
from backend import training_chat, workout_import, workout_sets
from backend.store import day
from test_training_chat import ChatFixture, THIRD, FOURTH, RECORD, EXPECTED


class RoundTrip(ChatFixture, TestCase):
    def parse(self,text):
        result = workout_import.preview_request(dict(kind="plan",text=text),self.store.exercises(self.db,2))
        self.assertEqual(result["warnings"],[])
        return result

    def import_plan(self, preview, stamp=None):
        with self.db:
            return workout_import.apply_batch(self.db,2,dict(kind="plan",date=stamp or self.today,
                rows=preview["rows"],title=preview["title"],individualSets=True,confirm=True,
                requestId=uuid4().hex),self.store,day)

    def test_variant_roles_limits_ranges_and_chinese_punctuation(self):
        initial = self.start()
        before = self.records()
        preview = self.parse(initial["btText"].replace("×","x").replace("，",", "))
        self.assertEqual(preview["title"],initial["title"])
        self.assertEqual(preview["date"],self.today)
        for index,(a,b) in enumerate(zip(initial["rows"],preview["rows"],strict=True)):
            for field in ("exerciseId","phase","sets","reps","weight","setRole","targets","rest","technique"):
                self.assertEqual(a.get(field),b.get(field), (field,index))
        self.assertTrue(preview["rows"][-1]["perSide"])
        self.assertEqual(preview["rows"][-1]["targets"]["weight"],[10,15])
        self.assertEqual(preview["rows"][6]["technique"]["pause"],[1,2])
        self.assertEqual(preview["rows"][6]["rest"],150)
        self.assertEqual(preview["rows"][2]["technique"]["ceiling"],True)
        self.assertEqual(preview["rows"][8]["technique"]["variant"],"hammer")
        self.assertEqual(before,self.records())
        self.assertTrue(self.import_plan(preview)["alreadyImported"])
        self.assertEqual(before,self.records())
        other=(date.today()+timedelta(days=2)).isoformat()
        self.import_plan(preview,other)
        self.assertEqual(training_chat.read(self.store,self.db,2,other)["text"],initial["text"])

    def test_compound_targets_each_side_and_timed_sets_round_trip_without_duplication(self):
        entries = [
            dict(exerciseId=29,side="left",weight=21.5,sets=3,reps=8,rest=75,
                 targets=dict(reps=[8,12],effort=[6.5,7.5],rest=[75,95])),
            dict(exerciseId=29,side="right",weight=22.5,sets=3,reps=8,rest=75,
                 targets=dict(reps=[8,12],effort=[6,7],rest=[75,95])),
            dict(exerciseId=20,measure="seconds",weight=0,sets=3,reps=1,durationSeconds=20,rest=30,
                 targets=dict(durationSeconds=[20,40],rest=[30,50])),
            dict(exerciseId=86,perSide=True,weight=12.5,sets=2,reps=10,rest=60,
                 targets=dict(weight=[12.5,15],reps=[10,15],rest=[60,75])),
        ]
        with self.db:
            for entry in entries:
                self.store.write(self.db,2,"workouts","POST",None,dict(date=self.today,**entry))
        original = self.records()
        text = self.read()["btText"]
        for payload in (text, text.replace("×","x").replace("，",", ")):
            preview = self.parse(payload)
            for entry,parsed in zip(entries,preview["rows"],strict=True):
                self.assertEqual({key:parsed[key] for key in entry},entry)
            self.assertTrue(self.import_plan(preview)["alreadyImported"])
            self.assertEqual(self.records(),original)

    def test_an_empty_weight_is_not_zero_and_notes_are_never_exported(self):
        with self.db:
            for weight in ({},{"weight":0}):
                self.store.write(self.db,2,"workouts","POST",None,dict(date=self.today,exerciseId=4,
                    sets=2,reps=6,notes="隐私测试词",pain="仅本地展示",**weight))
        v = self.read()
        self.assertIn("负重待填",v["text"])
        self.assertIn("0kg",v["text"])
        self.assertNotIn("隐私测试词",str(v))
        self.assertNotIn("仅本地展示",str(v))
        original = self.records()
        preview = self.parse(v["btText"])
        self.assertTrue(preview["rows"][0]["weightUnknown"])
        self.assertFalse(preview["rows"][1].get("weightUnknown"))
        self.assertTrue(self.import_plan(preview)["alreadyImported"])
        self.assertEqual(self.records(),original)
        self.say(action="edit",key=v["rows"][0]["key"],fields=dict(weight=0))
        self.say(action="apply")
        self.assertNotIn("负重待填",self.view["text"])
        self.say(action="undo")
        self.assertEqual(self.view["text"],v["text"])

    def test_record_second_group_after_downshift_not_redirected_to_third(self):
        self.start()
        self.say(THIRD)
        self.say(FOURTH)
        self.say(RECORD)
        self.say("硬拉回退第二组110kg做完，4次，RPE 8，帮我记下")
        self.assertEqual([(w["weight"],w["completedSets"]) for w in self.records() if w.get("setRole")=="backoff"],
                         [(115,1),(110,1),(110,0)])
        self.assertEqual(self.view["completed"],2)
        self.assertEqual(sum(w["volume"] for w in self.records()),900)
        self.assertIn("110kg 1×4",self.view["remainingText"])
        self.say("撤销上次修改")
        self.assertEqual([(w["weight"],w["completedSets"]) for w in self.records() if w.get("setRole")=="backoff"],
                         [(115,1),(110,1),(115,0)])

    def test_locked_plan_date_and_time_do_not_move(self):
        self.start()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO daily_tasks(user_id,date,task,clock,status) VALUES(2,?,'training','18:01','planned')",(self.today,))
            self.db.execute("INSERT INTO training_windows VALUES(2,?,53)",(self.today,))
            self.db.execute("INSERT OR REPLACE INTO week_task_locks(user_id,date,task,locked,revision) VALUES(2,?,'training',1,1)",(self.today,))
        self.read()
        before=self.records()
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say("回退组改到107")
        self.assertEqual(before,self.records())
        with self.db:
            self.db.execute("UPDATE week_task_locks SET locked=0,revision=2 WHERE user_id=2")
        self.read()
        self.say("回退组改到107")
        self.assertIn("回退 107kg",self.view["text"])
        self.assertEqual(tuple(self.db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=2 AND date=?",(self.today,)).fetchone()),("18:01","planned"))
        self.assertEqual(self.db.execute("SELECT minutes FROM training_windows WHERE user_id=2 AND date=?",(self.today,)).fetchone()[0],53)
        self.assertFalse(self.records((date.today()+timedelta(days=1)).isoformat()))

    def test_no_data_loss_on_actual_receipt_and_past_message(self):
        self.start()
        self.say(THIRD)
        self.say(FOURTH)
        self.assertEqual(self.view["text"],EXPECTED)
        original=self.view["text"]
        self.say("卧推只改第二组，加到82")
        version=self.view["versions"][0]
        self.assertEqual(version["text"],original)
        self.assertNotEqual(self.view["savedText"],original)
        self.say("停顿卧推第二组82kg做完，3次，RPE9，记下")
        actual=next(w for w in self.records() if w["completedSets"])
        self.say(action="undo")
        self.assertEqual(next(w for w in self.records() if w["completedSets"]),actual)
        self.assertEqual(self.view["completed"],1)
        self.assertNotIn("82kg",self.view["remainingText"])
