"""Exercises the day planner against a disposable native diary, including replays."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from backend import daily_tasks, day_agent, diary_records, meal_plans, schedule
from backend.store import Store


class DayAgent(TestCase):
    def setUp(self):
        self.store=Store(Path(self.enterContext(TemporaryDirectory()))/"day.sqlite3")
        self.db=self.enterContext(closing(self.store.connect()))
        self.uid=2
        self.d=date.today().isoformat()
        self.now=datetime.combine(date.today(),time(8))
        db,uid=self.db,self.uid
        schedule.save(db,uid,{"notifyTraining":True,"notifyMeal":True,"duration":90,"dinner":"20:30"})
        meal_plans.set_plan(db,uid,self.d,"lunch",dict(status="planned",items=[dict(foodId=1,grams=130)]))
        self.default=dict(clock="19:30",minutes=35,keep=4,sleep=5.5,meeting=dict(start="18:00",end="19:15"))
        self.old=self.add(4,3,done=True,day=(date.today()-timedelta(days=7)).isoformat())
        self.warm=self.add(4,3,phase="warmup",rest=90)
        self.main=self.add(4,6)
        self.row=self.add(9,5,rest=150)
        self.extra=self.add(30,4,rest=150)
        self.db.commit()

    def add(self,eid,sets,*,day=None,**other):
        return self.store.write(self.db,self.uid,"workouts","POST",None,{
            "date":day or self.d,"exerciseId":eid,"sets":sets,"reps":5,"weight":75,"rest":240,**other})["id"]

    def call(self,action="preview",**data):
        return day_agent.dispatch(self.store,self.db,self.uid,action,dict(date=self.d,**data),now=self.now)

    def preview(self,**changes):
        return self.call(constraints={**self.default,**changes})

    def choose(self,view,n=-1,**extra):
        return dict(token=view["token"],constraints=view["constraints"],choice=view["options"][n]["id"],
                    confirm=True,requestId="day-adjust-001") | extra

    def rows(self,kind="workouts"):
        return self.store.records(self.db,self.uid,kind,self.d,self.d)

    def flash(self):
        return self.call()["context"]

    def describe(self,text):
        return self.call("describe",text=text)

    def test_short_note_is_transient_and_missing_meeting_reply_is_one_question(self):
        sentence="昨晚只睡了 5 个半小时，晚上要开会，今天 19:30 开始只能练 35 分钟，卧推保留，晚饭来得及吗？"
        changes=self.db.total_changes
        answer=self.describe(sentence)
        self.assertEqual(answer["fields"],dict(sleep=5.5,meeting={},clock="19:30",minutes=35,keep=4))
        self.assertEqual(answer["unresolved"],[])
        self.assertNotIn("昨晚",str(answer))
        self.assertNotIn("token",answer)
        view=self.call(constraints=answer["fields"])
        self.assertEqual(view["question"]["field"],"meeting.end")
        reply=self.describe("会议到晚上七点一刻结束，晚饭别动")
        self.assertEqual(reply["fields"],dict(meeting=dict(end="19:15"),lockDinner=True))
        view=self.call(constraints={**answer["fields"],**reply["fields"]})
        self.assertEqual(len(view["options"]),2)
        self.assertEqual(self.db.total_changes,changes)

    def test_description_other_orders_chinese_numbers_durations_and_hold_controls(self):
        cases=[
            ("今天晚上八点练半小时，保留平板卧推",dict(clock="20:00",minutes=30,keep=4)),
            ("下午６：０５开练，练一个半小时，通勤单程十五分钟",dict(clock="18:05",minutes=90,commute=15)),
            ("昨夜睡了六小时二十分钟，会议18:30到19:10，19:45开始练四十分钟",
             dict(sleep=6.33,meeting=dict(start="18:30",end="19:10"),clock="19:45",minutes=40)),
            ("昨晚只睡了五个半小时。今晚七点半开始，只有三十五分钟，晚餐时间固定",
             dict(clock="19:30",minutes=35,sleep=5.5,lockDinner=True)),
            ("还有12分钟，第二组做了4次，最后一下没起来",dict(minutes=12)),
            ("晚饭来得及吗？睡眠别记，先算一下能练45分钟吗",dict(minutes=45)),
        ]
        for text,want in cases:
            with self.subTest(text=text):
                self.assertEqual(self.describe(text)["fields"],want)

    def test_describe_never_promotes_ambiguous_durations_dates_or_exercises(self):
        for raw in ("昨晚可能睡了5到6小时","如果只睡了5小时","今晚打算睡7小时","昨晚没睡5小时",
                    "明天晚上7点练40分钟","练40分钟或60分钟","训练30到45分钟",
                    "先不要改到19:30","保留卧推和划船","下午25:00开练","开会35分钟",
                    "开练19:00或20:30","通勤-5分钟","昨晚睡了26个小时","保留不存在动作"):
            with self.subTest(raw=raw):
                answer=self.describe(raw)
                self.assertTrue(answer["unresolved"])
                self.assertFalse(answer["fields"])
        for invalid in ("","\t",False,3,{},["训练"],"晚"*301):
            with self.subTest(invalid=type(invalid)):
                with self.assertRaises(ValueError):
                    self.describe(invalid)
        with self.assertRaises(ValueError):
            self.call("describe",text="练三十分钟",confirm=True)

    def test_describe_repeated_ambiguous_main_or_time_does_not_pick_the_first(self):
        self.add(40,2)
        answer=self.describe("先保留卧推，今晚19:00开始，改成20:30开始，训练四十分钟")
        self.assertEqual(answer["fields"],dict(minutes=40))
        self.assertGreaterEqual(len(answer["unresolved"]),2)
        self.assertEqual(self.describe("保留平板卧推")["fields"],dict(keep=4))

    def undo(self,result):
        return self.call("undo",undoToken=result["undoToken"],confirm=True)

    def test_context_read_only_and_minimal_question_no_false_sleep(self):
        writes=self.db.total_changes
        result=self.preview(meeting={"start":"18:00"})
        self.assertEqual("meeting.end",result["question"]["field"])
        self.assertEqual([],result["options"])
        ctx=result["context"]
        self.assertEqual([self.old],ctx["previous"]["recordIds"])
        self.assertEqual([self.warm,self.main,self.row,self.extra],[w["id"] for w in ctx["training"]["rows"]])
        self.assertEqual(90,ctx["training"]["minutes"])
        self.assertEqual(0,ctx["recovery"]["sleepCount"])
        self.assertIsNone(ctx["recovery"]["average"])
        self.assertEqual("lunch",ctx["budget"]["plans"][0]["key"])
        self.assertEqual([dict(start=720,end=750,source="午餐")],ctx["busy"])
        self.assertFalse(self.rows("metrics"))
        self.assertEqual(self.db.total_changes,writes)

    def test_two_different_options_apply_replay_then_reverse_only_changes(self):
        before=self.rows()
        view=self.preview()
        self.assertEqual(2,len(view["options"]))
        first,second=view["options"]
        self.assertNotEqual(first["kept"],second["kept"])
        for option in view["options"]:
            self.assertIn(self.main,[r["id"] for r in option["kept"]])
            self.assertTrue(option["removed"])
            self.assertLessEqual(option["seconds"],35*60)
            self.assertEqual("17:45",option["reminders"][0]["before"])
            self.assertEqual("19:15",option["reminders"][0]["after"])
            self.assertEqual(["lunch"],[t for t in option["unchanged"] if t=="lunch"])
        body=self.choose(view,recordSleep=True,lockDinner=True)
        applied=self.call("apply",**body)
        self.assertTrue(applied["applied"])
        self.assertFalse(applied["repeated"])
        self.assertEqual(5.5,self.rows("metrics")[0]["sleep"])
        saved=self.flash()
        self.assertEqual(("19:30",35),(saved["training"]["clock"],saved["training"]["minutes"]))
        self.assertEqual("20:30",saved["dinner"]["clock"])
        self.assertEqual(saved["training"]["revision"],applied["revision"])
        self.assertEqual(sum(r["sets"] for r in second["kept"]),sum(r["sets"] for r in self.rows()))
        count=self.db.total_changes
        self.assertTrue(self.call("apply",**body)["repeated"])
        self.assertEqual(count,self.db.total_changes)
        # An unrelated entry must not be rolled back.
        daily_tasks.update(self.db,self.uid,self.d,dict(task="bed",clock="23:10"))
        undone=self.undo(applied)
        self.assertTrue(undone["undone"])
        self.assertEqual(before,self.rows())
        self.assertEqual([],self.rows("metrics"))
        self.assertTrue(self.undo(applied)["repeated"])
        self.assertEqual("18:00",self.flash()["training"]["clock"])
        self.assertEqual(90,self.flash()["training"]["minutes"])
        self.assertEqual("23:10",self.db.execute("SELECT clock FROM daily_tasks WHERE user_id=2 AND task='bed'").fetchone()[0])
        with self.assertRaises(ValueError):
            self.call("apply",**body)

    def test_locked_dinner_replans_without_reasking_or_writing_unapproved_changes(self):
        daily_tasks.update(self.db,self.uid,self.d,dict(task="dinner",clock="19:54"))
        before=self.rows()
        view=self.preview()
        body=self.choose(view,recordSleep=True,lockDinner=True)
        result=self.call("apply",**body)
        self.assertFalse(result["applied"])
        self.assertEqual("saved",result["sleep"])
        alt=result["preview"]
        self.assertTrue(alt["options"])
        self.assertLessEqual(alt["options"][0]["after"]["minutes"],24)
        self.assertEqual("19:54",alt["options"][0]["after"]["dinner"])
        self.assertEqual(before,self.rows())
        self.assertEqual("18:00",self.flash()["training"]["clock"])
        self.assertTrue(self.call("apply",**body)["repeated"])
        self.assertEqual([5.5],[r["sleep"] for r in self.rows("metrics")])
        changed=self.call("apply",**self.choose(alt,0,requestId="confirm-less"))
        self.assertTrue(changed["applied"])
        self.undo(changed)
        self.assertEqual(5.5,self.rows("metrics")[0]["sleep"])

    def test_dinner_moved_only_after_confirmation_and_linked_actual_prevents_undo(self):
        daily_tasks.update(self.db,self.uid,self.d,dict(task="dinner",clock="19:31"))
        view=self.preview()
        self.assertEqual("19:31",self.flash()["dinner"]["clock"])
        option=view["options"][0]
        self.assertGreaterEqual(option["after"]["dinner"],"20:05")
        applied=self.call("apply",**self.choose(view,0))
        self.assertEqual(option["after"]["dinner"],self.flash()["dinner"]["clock"])
        self.store.write(self.db,self.uid,"meals","POST",None,
                         dict(date=self.d,name="晚餐",items=[dict(foodId=1,grams=170)]))
        with self.assertRaises(ValueError):
            self.undo(applied)
        self.assertEqual(1,len(self.rows("meals")))

    def test_cross_account_midnight_version_and_choice_cannot_use_old_authorization(self):
        view=self.preview()
        base=self.choose(view,recordSleep=True)
        for override in ({"confirm":1},{"token":"-"*64},{"choice":"imagined"},
                         {"constraints":dict(self.default,minutes=12)},{"requestId":""}):
            with self.assertRaises(ValueError):
                self.call("apply",**{**base,**override})
        self.uid=1
        with self.assertRaises(ValueError):
            self.call("apply",**base)
        self.uid=2
        self.now+=timedelta(days=1)
        with self.assertRaises(ValueError):
            self.call("apply",**base)
        self.now-=timedelta(days=1)
        schedule.add_busy(self.db,self.uid,self.d,dict(start="19:30",end="21:00"))
        with self.assertRaises(ValueError):
            self.call("apply",**base)
        self.assertFalse(self.rows("metrics"))

    def test_unlock_and_no_hidden_changes_after_execution(self):
        view=self.preview()
        applied=self.call("apply",**self.choose(view,0))
        self.store.write(self.db,self.uid,"workouts","PUT",self.main,dict(completedSets=1))
        with self.assertRaises(ValueError):
            self.undo(applied)
        self.assertFalse(self.preview()["options"])
        entry=next(w for w in self.rows() if w["id"]==self.main)
        self.assertEqual(1,entry["completedSets"])
        self.now=self.now.replace(hour=19,minute=48)
        view=self.preview(clock="19:48",remaining=True,minutes=12,restRemaining=30)
        self.assertTrue(view["options"])
        changed=self.call("apply",**self.choose(view,0,requestId="ongoing-2"))
        ctx=self.flash()
        self.assertEqual(1,ctx["training"]["done"])
        self.assertEqual("19:30",ctx["training"]["clock"])
        self.assertEqual(30,ctx["training"]["minutes"])
        self.assertEqual([],changed["reminders"])
        self.undo(changed)
        self.assertEqual(1,self.flash()["training"]["done"])

    def test_explicit_conflict_or_no_equipment_never_automatically_moves(self):
        self.assertFalse(self.preview(equipment=["徒手"])["options"])
        self.assertFalse(self.preview(commute=16)["options"])
        view=self.preview(meeting={"start":"18:30","end":"19:50"})
        self.assertFalse(view["options"])
        self.assertIn("19:50",view["reason"])
        self.assertFalse(self.preview(minutes=5)["options"])
        self.assertFalse(self.preview(clock="22:00")["options"])
        daily_tasks.update(self.db,self.uid,self.d,dict(task="training",status="skipped"))
        self.assertFalse(self.preview()["options"])

    def test_default_main_and_its_history_follow_available_equipment(self):
        self.store.write(self.db,self.uid,"workouts","DELETE",self.warm,{})
        previous=self.add(30,3,done=True,day=(date.today()-timedelta(days=4)).isoformat())
        limits={k:v for k,v in self.default.items() if k!="keep"}
        for profile in (False,True):
            with self.subTest(profile=profile):
                if profile:
                    self.store.write(self.db,self.uid,"profile","PUT",None,dict(equipment="哑铃"))
                view=self.call(constraints=limits if profile else dict(limits,equipment=["哑铃"]))
                self.assertTrue(view["options"])
                self.assertEqual({o["mainExercise"] for o in view["options"]},{30})
                ctx=view["context"]
                self.assertEqual(ctx["training"]["main"]["id"],self.extra)
                self.assertEqual(ctx["previous"]["recordIds"],[previous])
                self.assertEqual([r["recordIds"] for r in ctx["recent"]],[[previous]])
                self.assertFalse(self.preview(equipment=["哑铃"])["options"])
        override=self.call(constraints=dict(limits,equipment=["杠铃"]))
        self.assertEqual(override["context"]["previous"]["recordIds"],[self.old])
        self.assertEqual(override["options"][0]["mainExercise"],4)

    def test_arrival_follows_consecutive_busy_spans_and_never_promises_a_full_session(self):
        for a,b in [("19:15","19:30"),("19:35","20:00")]:
            schedule.add_busy(self.db,self.uid,self.d,dict(start=a,end=b))
        day=self.preview(commute=15)
        self.assertEqual(day["options"],[])
        self.assertEqual(day["reason"],"按忙闲和通勤，最早可在 20:15 到达。")
        schedule.add_busy(self.db,self.uid,self.d,dict(start="20:20",end="20:40"))
        short=self.preview(commute=15)
        self.assertEqual(short["reason"],"按忙闲和通勤，最早可在 20:15 到达。该时段不足以完成主项和热身。")
        self.assertEqual(self.preview(commute=15,lockDinner=True)["reason"],short["reason"])
        schedule.add_busy(self.db,self.uid,self.d,dict(start="20:15",end="21:46"))
        self.assertEqual(self.preview(commute=15)["reason"],"今天没有足够的出发时间。")

    def test_late_departure_checks_other_events_and_locked_meal(self):
        self.now=self.now.replace(hour=19,minute=25)
        schedule.add_busy(self.db,self.uid,self.d,dict(start="19:38",end="20:20"))
        self.assertEqual(self.preview(commute=10)["reason"],"按忙闲和通勤，最早可在 19:35 到达。该时段不足以完成主项和热身。")
        self.assertEqual(self.preview(commute=15)["reason"],"按忙闲和通勤，最早可在 20:35 到达。")
        self.assertEqual(self.preview(commute=15,lockDinner=True)["reason"],"按忙闲和通勤，最早可在 21:15 到达。")

    def test_transaction_rolls_back_all_writes_and_later_sleep_is_protected(self):
        view=self.preview()
        before=self.rows()
        with patch.object(day_agent,"_set_window",side_effect=ValueError("注入故障")):
            with self.assertRaisesRegex(ValueError,"注入故障"):
                self.call("apply",**self.choose(view,0,recordSleep=True))
        self.assertEqual(before,self.rows())
        self.assertEqual([],self.rows("metrics"))
        applied=self.call("apply",**self.choose(view,0,recordSleep=True))
        self.store.write(self.db,self.uid,"metrics","POST",None,dict(date=self.d,sleep=6))
        with self.assertRaises(ValueError):
            self.undo(applied)
        self.assertEqual(6,self.rows("metrics")[0]["sleep"])

    def test_unattempted_group_positions_survive_undo_and_never_lose_a_linked_row(self):
        db=self.db
        session=db.execute("INSERT INTO workout_set_sessions(user_id) VALUES(2)").lastrowid
        db.execute("UPDATE workouts SET data=json_set(data,'$.sets',1) WHERE id=?",(self.extra,))
        db.execute("INSERT INTO workout_set_members VALUES(?,?,?,?)",(self.extra,session,7,"work"))
        stable=diary_records.local_key(db,self.uid,"work",self.extra)
        before=self.rows()
        result=self.call("apply",**self.choose(self.preview(minutes=15),0))
        self.assertNotIn(self.extra,[r["id"] for r in self.rows()])
        self.undo(result)
        self.assertEqual(before,self.rows())
        self.assertEqual(stable,diary_records.local_key(db,self.uid,"work",self.extra))

    def test_later_grant_ownership_or_reused_identifier_cannot_restore_stale_rows(self):
        approved=self.choose(self.preview(minutes=15),0)
        diary_records.local_key(self.db,self.uid,"work",self.main)
        with self.assertRaises(ValueError):
            self.call("apply",**approved)
        result=self.call("apply",**self.choose(self.preview(minutes=15),0))
        # The deleted row ID might belong to a new plan in a different profile.
        self.db.execute("""INSERT INTO workouts SELECT ?,1,date,data FROM workouts WHERE id=?""",
                        (self.extra,self.main))
        remaining=self.rows()
        with self.assertRaises(ValueError):
            self.undo(result)
        self.assertEqual(remaining,self.rows())

    def test_explicit_confirmation_does_not_replace_sleep_or_retain_an_unrelated_note(self):
        self.store.write(self.db,self.uid,"metrics","POST",None,dict(date=self.d,sleep=8))
        self.store.write(self.db,self.uid,"workouts","PUT",self.extra,dict(notes="合成备注不可显示",pain="合成隐私示例"))
        view=self.preview()
        self.assertNotIn("合成",str(view))
        applied=self.call("apply",**self.choose(view,recordSleep=True))
        self.assertEqual("conflict",applied["sleep"])
        self.assertTrue(applied["applied"])
        self.assertEqual(8,self.rows("metrics")[0]["sleep"])
        self.undo(applied)
        self.assertEqual(8,self.rows("metrics")[0]["sleep"])

    def test_early_or_late_focus_and_rest_changes_are_not_the_planned_start(self):
        from backend import local_agenda, workout_sets, focus_clock
        self.now=self.now.replace(hour=18,minute=42,second=30)
        now=int(self.now.timestamp())
        with patch.object(focus_clock,'time',return_value=now-7*60):
            local_agenda.update_task(self.db,self.uid,self.d,dict(task='training',status='active'))
        with patch.object(focus_clock,'time',return_value=now):
            workout_sets.step(self.store,self.db,self.uid,dict(action="complete",id=self.warm,requestId="clock-001",
                date=self.d,revision=workout_sets.revision(self.db,self.uid,self.store.records(self.db,self.uid,'workouts'))))
            self.db.commit()
            plan=self.call(constraints=dict(remaining=True,minutes=12,keep=4))
            self.assertEqual(19,plan["options"][0]["after"]["minutes"])
            self.assertEqual(90,plan["constraints"]["restRemaining"])
            wrong=self.call(constraints=dict(remaining=True,minutes=12,keep=4,restRemaining=0))
            self.assertEqual(90,wrong["constraints"]["restRemaining"])
            update=self.choose(plan)
            rest=focus_clock.read(self.db,self.uid,self.d)
            local_agenda.dispatch(self.store,self.db,self.uid,self.d,'POST','schedule/rest',
                dict(action='extend',version=rest['version']))
            with self.assertRaises(ValueError):
                self.call('apply',**update)
            plan=self.call(constraints=dict(remaining=True,minutes=12,keep=4))
        with patch.object(focus_clock,'time',return_value=now+5):
            result=self.call('apply',**self.choose(plan))
            self.assertEqual(19,result['after']['minutes'])
            self.assertEqual(1,self.flash()['training']['done'])
            self.assertEqual(now+105,focus_clock.read(self.db,self.uid,self.d)['restUntil'])

    def test_quiet_busy_day_does_not_silently_trim_food_duration_or_rest(self):
        meal_plans.set_plan(self.db,self.uid,self.d,"dinner",
                            dict(status="planned",start="20:00",end="21:00",items=[dict(foodId=1,grams=130)]))
        schedule.add_busy(self.db,self.uid,self.d,dict(start="20:55",end="23:30"))
        actual=self.preview(dinnerMinutes=1,meeting={"start":"17:00","end":"19:15"})
        self.assertFalse(actual["options"])
        self.assertIn("晚餐",actual["reason"])
        self.assertEqual([],self.rows("metrics"))
