"""Disposable dates, a synthetic versioned private diary and the actual desktop sync worker."""
from datetime import date,timedelta
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest import TestCase, mock

from backend import (diary_auto as auto, training_chat as chat, training_chat_model as model,
                     training_chat_sync as bridge, training_outline as outline, workout_sets)
from desktop_diary import DesktopDiary
from test_diary_auto import Journal, ORIGIN
from test_training_chat import ChatFixture


def after(offset):
    return (date.today()+timedelta(days=offset)).isoformat()


def work(name="平板卧推",weight=48,sets=3,done=0,phase="正式"):
    return dict(name=name,kg=weight,sets=sets,reps=5,phase=phase,measure="reps",completedSets=done)


class DayChat(ChatFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.day = self.today
        self.read()

    def select(self, offset):
        self.day = after(offset)
        self.view = chat.read(self.store,self.db,2,self.day)
        return self.view

    def post(self, data):
        with self.db:
            out = chat.change(self.store,self.db,2,self.day,data)
        if "date" in out:
            self.view = out
        return out

    def save_outline(self,text):
        previous = self.view.copy()
        result = self.say(text,action="outline-preview")
        self.assertEqual(previous,chat.read(self.store,self.db,2,self.day))
        return self.say(text,action="outline-save",token=result["token"],confirm=True)

    def data(self,day,**fields):
        with self.db:
            return self.store.write(self.db,2,"workouts","POST",None,dict(date=day,exerciseId=4,**fields))

    def connect(self):
        config = auto.new_grant(ORIGIN,after(-2),["training"])
        self.peer = Journal(config)
        self.peer.features.update(trainingSteps=True,checkBatch=True)
        with self.db:
            self.cfg = auto.bind(self.db,config,self.peer.policy)
        self.select(0)

    def cycle(self):
        report = auto.Cycle(self.store,self.cfg,self.peer).run()
        self.assertFalse(report["invalid"] or report["conflicts"] or report["holds"], report)
        return report

    def test_dates_local_only_and_no_side_effect_for_preview(self):
        ctx = SimpleNamespace(day="2032-12-31",today="2032-12-31",outline=None)
        for line in ["1.1号的计划是什么","1月1号的训练安排呢","明天练什么？","01/01 训练计划",
                     "2033-01-01的计划是什么，可以同步一下吗","帮我看看明天的计划","明天安排恢复日"]:
            with self.subTest(line=line):
                intent = bridge.route(ctx,line)
                self.assertEqual((intent["date"],intent["kind"]),("2033-01-01","plan"))
        for q in ["2月30号的计划是什么","1.1号和1.2号练什么","同步昨天和今天的实绩"]:
            self.assertEqual(bridge.route(ctx,q)["kind"],"date")
        self.connect()
        args = self.store,self.db,2,self.today
        before = self.view.copy()
        with mock.patch.object(model,"_codex") as external:
            for q in ("我在chat上已经做完了这些训练，你能同步一下吗","能不能同步一下","从 GPT 更新训练记录",
                      "同步训练","明天练什么","同步这几周的安排","不用同步","怎么同步","采用并同步"):
                packet = self.request(q,engine="codex")
                self.assertTrue(model.preview(*args,packet,desktop=True)["localOnly"],q)
                with self.assertRaises(ValueError):
                    model.send(*args,dict(packet,confirm=True,previewToken="made-up"),desktop=True)
            external.assert_not_called()
        self.assertEqual(self.say("明天的计划是什么",prepare=True)["checkTraining"],
                         dict(kind="plan",date=after(1),enabled=True))
        self.assertEqual(before,chat.read(*args))
        self.assertFalse(self.peer.calls)
        self.assertFalse(self.records(after(1)))

    def test_outline_requires_fresh_confirmation_is_scoped_and_no_diary_write(self):
        week=f"{after(1)} 恢复日 25分钟\n{after(2)} 休息日\n{after(3)} 深蹲＋卧推"
        packet = self.say(week,action="outline-preview")
        for bad in [dict(confirm=False,token=packet["token"]),dict(confirm=True,token="other")]:
            with self.assertRaises(workout_sets.StaleWorkout):
                self.say(week,action="outline-save",**bad)
        self.assertEqual(self.select(1)["agenda"],None)
        self.select(0)
        self.save_outline(week)
        self.assertNotIn(week,str(self.view["messages"]))
        self.assertEqual(len(self.view["outline"]),3)
        self.assertFalse(chat.read(self.store,self.db,1,after(1))["agenda"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say(week,action="outline-save",confirm=True,token=packet["token"])
        self.assertEqual(self.records(after(1)),[])
        self.select(1)
        planned = self.say("明天的计划是什么")
        self.assertIn("本机周安排",planned["reply"])
        self.assertTrue(planned["draft"])
        self.assertEqual(planned["minutes"],25)
        self.assertEqual([r["durationSeconds"] for r in planned["rows"]],[900,60,60])
        same = self.say("明天练什么")
        self.assertEqual(same["edition"],planned["edition"])
        self.assertIn("未采用",same["reply"])
        item = next(row for row in self.view["outline"] if row["date"]==after(1))
        self.say(action="outline-remove",day=item["date"],confirm=True,token=item["token"])
        self.assertTrue(self.view["stale"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say(action="apply")
        self.select(2)
        self.assertIn("休息日",self.say("后天练什么")["reply"])
        self.assertFalse(self.view["draft"])
        self.select(3)
        row = self.say("这天练什么")
        self.assertTrue(row["draft"],row["reply"])
        self.assertTrue({1,4}.issubset({w["exerciseId"] for w in row["rows"]}))
        self.assertFalse(self.records(after(3)))

    def test_ambiguous_or_invalid_programmes_do_not_partially_save(self):
        for suffix in ("休息日还是恢复日？","深蹲 75kg 3×3","恢复日 999 分钟","休息日＋硬拉","不要练胸","有点痛","未定"):
            with self.subTest(suffix=suffix),self.assertRaises(ValueError):
                self.say(f"{after(1)} 恢复日\n{after(2)} {suffix}",action="outline-preview")
        with self.assertRaises(ValueError):
            self.say(f"{after(1)} 恢复日\n{after(1)} 卧推",action="outline-preview")
        self.assertFalse(outline.window(chat.Session(self.store,self.db,2,self.day)))

    def test_multiple_dates_and_legacy_queries_have_safe_local_entry_points(self):
        self.connect()
        for text in ("记住明天是恢复日", "明天恢复日，后天练胸", "明天步行\n后天休息日"):
            result=self.say(text,prepare=True)
            self.assertEqual(result["checkTraining"]["kind"],"outline",text)
        self.assertFalse(self.view["outline"])
        self.assertFalse(self.peer.calls)
        self.save_outline("明天恢复日，后天练胸")
        self.assertEqual([r["goal"] for r in self.view["outline"]],["恢复日","胸部"])
        with self.db:
            state=dict(messages=[dict(user="明天的计划是什么",reply="这天还没有训练单。",engine="本机")])
            self.db.execute("UPDATE training_conversations SET content=? WHERE user_id=2 AND day=?",
                            (json.dumps(state),self.today))
        self.assertEqual(self.select(0)["retryCheck"],"plan")
        self.assertEqual(self.say("请同步之前聊过的周安排",prepare=True)["checkTraining"]["kind"],"week")
        self.assertIn("胸部",self.say("同步这几周的安排")["reply"])
        self.assertFalse(self.peer.calls)

    def test_dated_change_cannot_mutate_the_visible_lift_or_send_to_model(self):
        self.data(self.today,sets=3,weight=42,reps=5)
        self.select(0)
        for text in (after(1)+"卧推改到45",after(2)+"卧推第一组做了5次，记一下"):
            with mock.patch.object(model,"_codex") as external:
                preview=model.preview(self.store,self.db,2,self.day,self.request(text,engine="codex"),desktop=True)
                self.assertTrue(preview["localOnly"])
                result=self.say(text)
                self.assertIn("切换日期",result["reply"])
                self.assertEqual(result["completed"],0)
                self.assertFalse(result["draft"])
                self.assertEqual(result["rows"][0]["weight"],42)
                external.assert_not_called()
        self.assertFalse(self.records(after(1)))
        self.assertFalse(self.records(after(2)))

    def test_plan_from_synced_weeks_uses_exercise_names_without_notes(self):
        self.connect()
        self.peer.change("work","later",work("传统硬拉",75,2),after(12))
        self.peer.change("work","now",work(),after(4))
        self.cycle()
        self.data(after(3),sets=2,weight=42,reps=5,notes="本地备注不外发")
        self.select(0)
        result=self.say(action="outline-agenda")
        self.assertEqual([r["date"] for r in result["planned"]],[after(3),after(4),after(12)])
        self.assertFalse(self.view["agenda"])
        self.say("明天的计划是什么",prepare=True)
        self.select(1)
        self.say("明天安排恢复日")
        preview=model.preview(self.store,self.db,2,self.day,self.request(
            "请参考周安排细化恢复日，调整时长和休息。",engine="codex"),desktop=True)
        self.assertNotIn("本地备注",preview["summary"])
        future=json.loads(preview["summary"])["后续已排训练"]
        self.assertEqual(future[-1],{"日期":after(12),"动作":"传统硬拉"})
        self.assertTrue(all(set(item)=={"日期","动作"} for item in future))

    def test_unadopted_recovery_suggestion_yields_to_arriving_diary(self):
        self.connect()
        self.peer.change("work","last",work(done=3))
        self.cycle()
        self.select(1)
        first=self.say("明天的计划是什么")
        self.assertTrue(first["draft"])
        self.assertIn("建议",first["reply"])
        self.assertFalse(first["agenda"])
        self.assertFalse(self.records(after(1)))
        self.assertEqual(self.say("先只给建议，等原对话同步",prepare=True)["messages"][-1]["check"],"skip")
        self.assertEqual(self.say("只看昨天的计划是什么",prepare=True)["checkTraining"]["kind"],"read")
        self.peer.change("work","prepared",work("平板卧推",38,4),after(1))
        self.cycle()
        self.select(1)
        refreshed=self.say("明天练什么")
        self.assertTrue(refreshed["stale"])
        self.assertFalse(refreshed["draft"])
        self.assertIn("38kg",refreshed["savedText"])
        self.assertEqual(refreshed["completed"],0)
        self.assertFalse(refreshed["agenda"])
        self.assertEqual(len(self.peer.records(after(1))["records"]),1)

    def test_actual_prior_day_fallback_respects_read_only_and_local_duration(self):
        self.data(self.today,sets=4,reps=6,weight=42,done=True)
        self.select(1)
        for text in ("只看明天已有计划是什么","明天练什么？不要生成","如果明天练什么比较好","不要同步"):
            self.assertFalse(self.say(text)["draft"],text)
        day=date.fromisoformat(self.day)
        result=self.say(f"{day.month}.{day.day}号的计划是什么")
        self.assertEqual(result["title"],"恢复日")
        self.assertIn("前一天已做 4 个正式组",result["reply"])
        self.assertIsNone(result["rating"])
        self.assertFalse(result["feedback"])
        self.assertEqual(self.say("步行改成12分钟")["rows"][0]["durationSeconds"],720)
        self.assertEqual(self.view["rows"][1]["durationSeconds"],60)
        self.assertFalse(self.records(after(1)))
        self.assertEqual(self.say("采用并同步")["dayStats"]["completed"],0)
        self.assertEqual(self.say("同步一下")["dayStats"]["completed"],0)
        self.assertEqual(len(self.records(after(1))),3)
        self.assertEqual(self.records()[0]["completedSets"],4)

    def test_recovery_refinement_bound_to_visible_context(self):
        self.data(self.today,sets=2,weight=45,done=True,notes="不外发")
        self.select(0)
        self.save_outline(f"{after(1)} 恢复日 25分钟\n{after(2)} 休息日")
        self.select(1)
        self.say("明天练什么")
        args=self.store,self.db,2,self.day
        message="请参考周安排，细化恢复日草稿，把步行时长调整到12分钟，其余休息保持原值。"
        def authorize():
            packet=self.request(message,engine="codex")
            preview=model.preview(*args,packet,desktop=True)
            self.assertNotIn("不外发",preview["summary"])
            context=json.loads(preview["summary"])
            self.assertEqual(context["前一天正式组"],2)
            self.assertEqual(context["可用分钟"],25)
            self.assertNotIn("候选动作",context)
            return dict(packet,previewToken=preview["previewToken"],confirm=True)
        response=json.dumps(dict(intent="edit",answer="保留活动度。",edits=[
            dict(row=1,slot=0,field="durationSeconds",value=720)],choices=[]))
        before=authorize()
        self.save_outline(f"{after(2)} 卧推")
        with mock.patch.object(model,"_codex",return_value=response) as provider:
            with self.assertRaises((ValueError,workout_sets.StaleWorkout)):
                model.send(*args,before,desktop=True)
            provider.assert_not_called()
            result=model.send(*args,authorize(),desktop=True)
            self.assertEqual([w["durationSeconds"] for w in result["rows"]],[720,60,60])
        self.assertFalse(self.records(after(1)))

    def test_real_peer_existing_template_new_actuals_and_stale_local_draft(self):
        self.connect()
        self.peer.change("work","bench",work())
        self.cycle()
        base=self.select(0)
        self.assertEqual(base["completed"],0)
        draft=self.say("平板卧推 52kg 4×5")
        self.assertTrue(draft["draft"],draft["reply"])
        initial=dict(self.peer.records()["records"])
        for _ in range(2):
            self.assertEqual(self.say("我在chat上已经做完了这些训练，你能同步一下吗")["completed"],0)
        self.assertTrue(self.view["draft"])
        self.assertEqual(self.peer.records()["records"],initial)
        self.peer.change("work","bench",work(done=3))
        self.peer.change("work","warm",work(weight=20,sets=2,done=2,phase="热身"))
        self.peer.change("work","other",work("传统硬拉",75,4,4))
        self.cycle()
        self.select(0)
        result=self.say("从 ChatGPT 同步一下训练记录")
        self.assertEqual(result["dayStats"],dict(completed=9,total=9,work=7,volume=2220,failed=0))
        self.assertIn("正式组 7 组",result["reply"])
        self.assertTrue(result["stale"])
        self.assertFalse(result["draft"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say(action="apply")
        self.cycle()
        self.assertEqual(len(self.records()),3)
        # Applying an incoming change requires an empty compare-and-swap
        # receipt from the remote peer. There must be no outgoing mutations.
        writes = [d["changes"] for c in self.peer.calls if c["action"]=="upload" for d in c["args"]["days"]]
        self.assertTrue(writes)
        self.assertFalse(any(writes),writes)

    def test_remote_plan_beats_suggestion_and_preserves_zero_completed(self):
        self.connect()
        self.save_outline(f"{after(1)} 恢复日")
        self.peer.change("work","tomorrow",work("平板卧推",39,3),after(1))
        self.cycle()
        self.select(1)
        result=self.say("明天的计划是什么")
        self.assertIn("已保存",result["reply"])
        self.assertIn("平板卧推",result["reply"])
        self.assertFalse(result["draft"])
        self.assertEqual(result["completed"],0)
        self.assertEqual(result["total"],3)

    def test_linked_uniform_line_resize_retains_key_and_undo(self):
        self.connect()
        self.peer.change("work","bench",work())
        self.cycle()
        original=self.select(0)
        initial=self.records()[0]["id"]
        draft=self.say("平板卧推 52kg 4×5")
        self.assertTrue(draft["draft"],draft["reply"])
        self.assertEqual(draft["total"],4)
        self.assertEqual(self.say(action="apply")["savedText"],draft["text"])
        self.assertEqual(self.records()[0]["id"],initial)
        self.assertEqual(len(self.records()),1)
        self.assertEqual(self.say(action="undo")["text"],original["text"])
        self.say("平板卧推 52kg 4×5")
        self.say(action="apply")
        self.cycle()
        self.cycle()
        values=self.peer.records()["records"]
        self.assertEqual(list(values),[("work","bench")])
        self.assertEqual(values["work","bench"]["sets"],4)
        self.assertEqual(values["work","bench"]["completedSets"],0)

    def test_linked_ladder_keeps_roles_order_and_neighbor(self):
        from test_training_chat_lists import PULL
        self.connect()
        for i,(kg,reps) in enumerate([(40,5),(65,3),(80,2),(100,1)]):
            self.peer.change("work","warm"+str(i),dict(work("传统硬拉",kg,1,phase="热身"),reps=reps))
        self.peer.change("work","top",dict(work("传统硬拉",120,1),reps=1,setRole="top"))
        self.peer.change("work","back",dict(work("传统硬拉",90,3),reps=4,setRole="backoff"))
        self.peer.change("work","bench",work())
        self.cycle()
        self.select(0)
        old=self.records()
        draft=self.say(PULL)
        self.assertTrue(draft["draft"],draft["reply"])
        saved=self.say("确认采用并同步")
        self.assertEqual(saved["savedText"],draft["text"])
        self.assertTrue(saved["checkSaved"])
        self.assertEqual([w["id"] for w in self.records()],[w["id"] for w in old])
        self.assertEqual(self.records()[-1],old[-1])
        self.cycle()
        self.cycle()
        back=self.peer.records()["records"]["work","back"]
        self.assertEqual((back["sets"],back["reps"],back["setRole"],back["completedSets"]),(4,5,"backoff",0))

    def test_desktop_round_trip_requires_fresh_pass_in_current_epoch(self):
        self.connect()
        pc=DesktopDiary(self.store,Path(self.store.path).parent,"http://127.0.0.1:1/")
        request=dict(date=after(1),confirm=True)
        self.assertIsNone(pc.command("training-sync",request))
        pc.command("mode",{"mode":"personal"})
        pc.command("editing",{"open":True})
        with self.assertRaises(ValueError):
            pc.command("training-sync",request)
        pc.command("editing",{"open":False})
        for bad in [dict(date=after(-9),confirm=True),dict(date=after(1)),dict(date="2030-02-30",confirm=True)]:
            with self.assertRaises(ValueError):
                pc.command("training-sync",bad)
        # Real native worker and real journal protocol, with no WinForms or network.
        complete=Event()
        def dispatch(callback):
            callback()
            if not pc.busy:
                complete.set()
        pc.dispatch=dispatch
        pc.local=lambda:True
        pc.link=SimpleNamespace(ready=True,pending=False,close=lambda:None,
            post=lambda kind,payload,future:future.set_result(self.peer(payload)))
        def run():
            complete.clear()
            pc.run()
            self.assertTrue(complete.wait(8))
            return pc.command("training-status",{})
        self.assertTrue(run()["verified"])
        ticket=pc.command("training-sync",request)
        self.assertGreater(ticket["target"],ticket["checkedPass"])
        self.select(1)
        self.say("明天安排恢复日")
        self.assertTrue(self.say("采用并同步")["checkSaved"])
        self.assertFalse(run()["verified"])
        receipt=run()
        self.assertTrue(receipt["verified"],receipt)
        self.assertGreaterEqual(receipt["checkedPass"],ticket["target"])
        self.assertEqual(receipt["epoch"],ticket["epoch"])
        self.assertNotIn("account",receipt)
        actual=self.peer.records(after(1))["records"]
        self.assertEqual(len(actual),3)
        self.assertTrue(all(w["completedSets"]==0 for w in actual.values()))
        self.assertIn("日记已核对",self.select(1)["sync"])
        pc.terminate()
        self.assertNotEqual(pc.epoch,ticket["epoch"])
        self.assertFalse(pc.command("training-status",{})["verified"])
