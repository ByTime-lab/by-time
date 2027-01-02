"""No network. The only model transports in these tests are controlled peers."""
from contextlib import closing
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, mock
from uuid import uuid4

from backend import desktop_meal_model as host, modelservice, training_chat, training_chat_model as model
from backend.store import Store
from backend.workout_sets import StaleWorkout
from test_training_chat import populate, FIRST, SECOND, THIRD, EXPECTED
from test_desktop_meal_model import SimulatedHost, item, completed


def response(intent="edit", **overrides):
    return json.dumps(dict(dict(intent=intent, answer="保留主项，按要求修改后几档。", choices=[],
                    edits=[dict(row=3, slot=0, field="weight", value=105),
                           dict(row=4, slot=0, field="weight", value=120),
                           dict(row=6, slot=0, field="weight", value=115),
                           dict(row=10, slot=0, field="remove", value=0)]), **overrides), ensure_ascii=False)


class ModelTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name)/"mock.db")
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.day = date.today().isoformat()
        self.args = (self.store, self.db, 2, self.day)
        with self.db:
            populate(*self.args)
            self.store.write(self.db, 2, "profile", "PUT", None, dict(name="合成私密姓名"))
            w = self.rows()[0]
            self.store.write(self.db, 2, "workouts", "PUT", w["id"], dict(notes="合成私密备注"))
            for text in (FIRST, SECOND):
                training_chat.change(*self.args, self.make(text, "local"))
        service = mock.patch.object(modelservice, "text_connection", return_value=("https://example.invalid/v1","test-model",b"private-key"))
        self.connection = service.start()
        self.addCleanup(service.stop)
        calls = mock.patch.object(modelservice, "complete_text", return_value=response())
        self.complete = calls.start()
        self.addCleanup(calls.stop)

    def rows(self):
        return self.store.records(self.db, 2, "workouts", self.day, self.day)

    def make(self, text=THIRD, engine="text"):
        v=training_chat.read(*self.args)
        return dict(text=text, session=v["session"], version=v["version"], requestId=uuid4().hex,
                    engine=engine, action="say")

    def authorize(self, text=THIRD, engine="text"):
        data = self.make(text, engine)
        summary = model.preview(*self.args, data, desktop=engine=="codex")
        return dict(data, previewToken=summary["previewToken"], confirm=True)

    def test_preview_is_local_bound_and_minimal(self):
        before = self.rows()
        cmd = self.make()
        view = model.preview(*self.args, cmd)
        self.complete.assert_not_called()
        self.assertNotIn("private-key", str(view))
        self.assertNotIn("合成私密", str(view))
        self.assertIn("今天没有明显疲惫感", view["summary"])
        self.assertIn("回退", view["summary"])
        for change in (dict(confirm=False), dict(text="卧推加到81"), dict(previewToken="wrong")):
            data=dict(cmd, previewToken=view["previewToken"], confirm=True)
            data.update(change)
            with self.assertRaises(ValueError):
                model.send(*self.args, data)
        self.complete.assert_not_called()
        data=dict(cmd, previewToken=view["previewToken"], confirm=True)
        result=model.send(*self.args, data)
        self.assertEqual(result["text"], EXPECTED)
        self.assertEqual(self.complete.call_args.args[1][-1]["content"], view["summary"])
        self.assertEqual(self.rows(),before)
        self.assertTrue(model.send(*self.args, data)["replayed"])
        self.complete.assert_called_once()

    def test_timeout_illegal_operations_and_changed_history(self):
        before=self.rows()
        for invalid in [TimeoutError(), "broken", response(confirm=True), response(edits=[
                dict(row=1,slot=0,field="weight",value=999999)]),response(edits=[
                dict(row=9,slot=0,field="completedSets",value=2)])]:
            self.complete.side_effect = [invalid]
            with self.assertRaises(ValueError):
                model.send(*self.args,self.authorize())
            self.assertEqual(self.rows(),before)
        self.assertFalse(training_chat.read(*self.args)["draft"])

    def test_late_reply_cannot_overwrite_newer_command(self):
        def late(*_):
            with closing(self.store.connect()) as db, db:
                data=self.make("停顿卧推第二组改为81","local")
                training_chat.change(self.store,db,2,self.day,data)
            return response()
        self.complete.side_effect=late
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,self.authorize())
        self.assertIn(81,[w["weight"] for w in self.rows()])
        self.assertFalse(training_chat.read(*self.args)["draft"])

    def test_no_send_for_copy_or_confirmation(self):
        for text in ("给我可复制版","就按这版，给我纯文字。","导出 TXT","撤回最后一步",
                     "上次硬拉做了多少？", "刚才实际做的上一组呢？", "计划里的上一行", "以后先确认我的疲劳程度"):
            self.assertTrue(model.preview(*self.args,self.make(text))["localOnly"])
        self.complete.assert_not_called()

    def test_question_about_one_movement_limits_rows_and_history_preserving_real_row_ids(self):
        prompt="请把卧推第二组间歇放宽一些"
        summary=json.loads(model.preview(*self.args,self.make(prompt))["summary"])
        self.assertEqual([(r["行"],r["动作"]) for r in summary["训练单"]],[(7,"停顿卧推")])
        self.assertFalse(summary["上次实做"])
        self.assertFalse(summary["昨日做过"])
        self.assertNotIn("候选动作",summary)
        for invalid in [dict(row=1,slot=0,field="rest",value=160),
                        dict(row=7,slot=1,field="rest",value=160)]:
            self.complete.return_value=response(edits=[invalid])
            with self.assertRaises(ValueError):
                model.send(*self.args,self.authorize(prompt))
        self.complete.return_value=response(edits=[dict(row=7,slot=2,field="rest",value=180)],
            answer="这组改到了900秒。保留其他组的间歇。")
        result=model.send(*self.args,self.authorize(prompt))
        self.assertTrue(result["draft"])
        self.assertNotIn("900",result["reply"])
        self.assertIn("180秒",result["reply"])
        self.assertIn("保留其他组",result["reply"])

    def test_desktop_text_only_ephemeral_no_meal_permission(self):
        peer=SimulatedHost()
        peer.events=[item(response()),completed()]
        with mock.patch.object(host, "_channel", peer.open):
            data=self.authorize(engine="codex")
            with self.assertRaises(ValueError):
                model.send(*self.args,data)
            saved=model.send(*self.args,data,desktop=True)
        self.assertEqual(saved["text"], EXPECTED)
        self.assertEqual([part["type"] for part in peer.calls["turn/start"]["input"]],["text"])
        self.assertTrue(peer.calls["thread/start"]["ephemeral"])
        self.assertNotIn("餐盘",str(peer.calls))
        self.complete.assert_not_called()

    def test_cancel_before_dispatch_and_while_waiting_never_creates_a_draft(self):
        data = self.authorize()
        self.assertTrue(model.cancel(*self.args,data)["cancelled"])
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,data)
        self.complete.assert_not_called()
        other = self.authorize()
        def delayed(*_):
            with closing(self.store.connect()) as db, db:
                self.assertTrue(model.cancel(self.store,db,2,self.day,other)["cancelled"])
            return response()
        self.complete.side_effect=delayed
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,other)
        self.assertFalse(training_chat.read(*self.args)["draft"])
        self.assertEqual(len(self.rows()),21)

    def test_duplicate_and_older_turn_superseded_even_when_newer_fails(self):
        first,second=self.authorize(),self.authorize()
        def older(*_):
            with closing(self.store.connect()) as db, db:
                with self.assertRaises(StaleWorkout):
                    model.send(self.store,db,2,self.day,first)
                with mock.patch.object(modelservice,"complete_text",side_effect=TimeoutError()):
                    with self.assertRaises(ValueError):
                        model.send(self.store,db,2,self.day,second)
            return response()
        self.complete.side_effect = older
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,first)
        self.complete.assert_called_once()
        self.assertFalse(training_chat.read(*self.args)["draft"])

    def test_history_profile_or_day_changed_during_wait(self):
        original=self.rows()
        def history_change(*_):
            with closing(self.store.connect()) as db, db:
                self.store.write(db,2,"workouts","POST",None,
                    dict(date=(date.today()-timedelta(days=1)).isoformat(),exerciseId=5,
                         sets=1,reps=6,weight=79,effort=9,done=True))
            return response()
        self.complete.side_effect=history_change
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,self.authorize())
        self.complete.side_effect=None
        alive=True
        def close_profile(*_):
            nonlocal alive
            alive=False
            return response()
        self.complete.side_effect=close_profile
        with self.assertRaises(StaleWorkout):
            model.send(*self.args,self.authorize(),active=lambda:alive)
        cmd=self.authorize()
        with mock.patch('backend.training_chat_store.date',wraps=date) as calendar:
            calendar.today.return_value=date.today()+timedelta(days=1)
            with self.assertRaises(StaleWorkout):
                model.send(*self.args,cmd)
        self.assertEqual(original,self.rows())
        self.assertFalse(training_chat.read(*self.args)["draft"])

    def test_grounded_explanation_and_model_suggestions_are_separate(self):
        self.complete.return_value=response(answer="先让间歇更充足。",edits=[
            dict(row=7,slot=2,field="rest",value=175)])
        first=model.send(*self.args,self.authorize("卧推第二组有点赶，帮我把组间歇放宽些"))
        self.assertTrue(first["draft"])
        self.assertIn("休息175秒",first["text"])
        self.assertNotIn("175秒",first["savedText"])
        msg=self.make("刚才为什么只给那一组加休息？")
        preview=json.loads(model.preview(*self.args,msg)["summary"])
        self.assertIn("间歇",str(preview["讨论摘要"]))
        self.assertNotIn("合成私密",json.dumps(preview,ensure_ascii=False))
        self.assertEqual(preview["上轮定位行"],[8])
        self.assertFalse(any(w["completedSets"] for w in self.rows()))

    def test_no_unrelated_amendments_or_unsupported_consent(self):
        original=self.rows()
        for text in ("如果卧推休息少一点呢？","谢谢","别改了","只说说卧推的动作节奏"):
            data=self.make(text)
            if model.preview(*self.args,data).get("localOnly"):
                continue
            self.complete.return_value=response(edits=[dict(row=7,slot=0,field="weight",value=240)])
            result=model.send(*self.args,self.authorize(text))
            self.assertFalse(result["draft"])
            self.assertEqual(original,self.rows())
        self.complete.return_value=response(edits=[dict(row=5,slot=0,field="weight",value=240)])
        with self.assertRaises(ValueError):
            model.send(*self.args,self.authorize("卧推的组间歇放宽些"))
        self.assertEqual(original,self.rows())

    def test_no_history_generated_weights_are_not_invented(self):
        with self.db:
            training_chat.change(*self.args,dict(self.make("今天不练"),action="clear"))
        # Use a different training day with no matching bench press actual.
        self.day=(date.today()+timedelta(days=1)).isoformat()
        self.args=(self.store,self.db,2,self.day)
        self.complete.return_value=response("draft",edits=[],choices=[
            dict(candidate=4,sets=3,reps=6,weight=95,rest=120,effort=6,phase="work")])
        first=model.send(*self.args,self.authorize("练卧推，有35分钟，帮我排一版"))
        self.assertTrue(first["draft"])
        self.assertTrue(first["rows"][0]["weightUnknown"])
        self.assertFalse(first["savedText"])
        self.assertIn("没有",first["reply"])

    def test_new_draft_keeps_explicit_variant_without_borrowing_other_history(self):
        with self.db:
            self.store.write(self.db,2,"workouts","POST",None,dict(date=self.day,exerciseId=4,
                weight=85,reps=6,sets=3,done=True))
        self.day=(date.today()+timedelta(days=1)).isoformat()
        self.args=(self.store,self.db,2,self.day)
        self.complete.return_value=response("draft",edits=[],choices=[
            dict(candidate=4,sets=3,reps=6,weight=85,rest=120,effort=6,phase="work")])
        result=model.send(*self.args,self.authorize("有40分钟，帮我排一版停顿卧推"))
        self.assertEqual(result["rows"][0]["name"],"停顿卧推")
        self.assertTrue(result["rows"][0]["weightUnknown"])


class TextTransport(TestCase):
    def test_actual_configured_completion_posts_to_only_the_confirmed_loopback_receiver(self):
        sent=[]
        class Peer(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_POST(self):
                sent.append((self.path,json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                out = response("answer",answer="一组一组核对，先保留当前安排。",edits=[])
                body=json.dumps({"choices":[{"message":{"content":out}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with TemporaryDirectory() as root, HTTPServer(("127.0.0.1",0),Peer) as server:
            store=Store(Path(root)/"model.db")
            today=date.today().isoformat()
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with closing(store.connect()) as db, db:
                    args=(store,db,2,today)
                    populate(*args)
                    dest=f"http://127.0.0.1:{server.server_port}/v1"
                    modelservice.update(db,2,dict(baseUrl=dest,model="training-test"))
                    db.commit()
                    view=training_chat.read(*args)
                    data=dict(action="say",session=view["session"],version=view["version"],engine="text",
                              requestId=uuid4().hex,text="硬拉和深蹲为什么要分开考虑？")
                    preview=model.preview(*args,data)
                    self.assertEqual(preview["recipient"],dest)
                    self.assertEqual(sent,[])
                    confirmed=dict(data,confirm=True,previewToken=preview["previewToken"])
                    result=model.send(*args,confirmed)
                    self.assertIn("一组一组核对",result["reply"])
                    self.assertTrue(model.send(*args,confirmed)["replayed"])
                    self.assertEqual(len(sent),1)
                    self.assertEqual(sent[0][0],"/v1/chat/completions")
                    self.assertEqual(sent[0][1]["messages"][1]["content"],preview["summary"])
                    self.assertEqual(view["savedText"],result["savedText"])
            finally:
                server.shutdown()
                thread.join(2)
