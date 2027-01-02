"""No network. The only model transports in these tests are controlled peers."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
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
        for text in ("给我可复制版","就按这版，给我纯文字。","导出 TXT","撤回最后一步"):
            self.assertTrue(model.preview(*self.args,self.make(text))["localOnly"])
        self.complete.assert_not_called()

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
