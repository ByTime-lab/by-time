"""Only synthetic identifiers and a temporary database. No personal profiles or network."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import diary_auto as auto, diary_records as records, diary_reviews as reviews, diary_sync as sync
from backend.store import Store
from test_diary_auto import TODAY, ORIGIN, Journal


def sensitive_examples():
    # Short fragments must still be recognised. No live credential is used.
    fragment = "test" * 3
    return [
        "token" + "=" + fragment, "apiKey: " + fragment, "API＿ＫＥＹ＝" + fragment,
        "github" + "_pat_" + fragment, "gh" + "r_" + fragment, "sk" + "-proj-" + fragment,
        "ｇｈ" + "ｐ＿" + fragment, "Bearer " + fragment, "密钥：" + fragment,
        "a" * 34, "X" * 12 + "." + "y" * 12 + "." + "Z" * 10,
        "厨房" + "\u200b" + "记录", "分析\u202e测试", "x\ny", "纸杯\u2028容量",
        "profile" + "@example.invalid", "演示账号 @example_000", "预约 +86 " + "199-" + "0000-" + "0000",
        "预约 +1 " + "(202) " + "555-" + "0142", "座机 010 " + "0000 " + "0000",
        "localhost:8181/demo", "样例/Users/" + "person/demo",
        "API key " + fragment, "密钥 " + fragment, "PRIVATE KEY", "Bearer " + fragment,
        "X:/fictional/private.jpg", "/private/exercises/data", "../backup", "files.example.invalid/test",
        "data:image/png;base64,AAAA", "file:///tmp/sample", "https://example.invalid",
        "图片 示例.jpeg", "运动.mp4", "二维码：//example.invalid/path",
    ]


class DiaryPrivacy(unittest.TestCase):
    def test_malformed_request_and_thread_failure_cannot_log_private_text(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from server import Handler, LocalHTTPServer
        sink=StringIO()
        handler=object.__new__(Handler)
        handler.client_address=("127.0.0.1",0)
        with redirect_stderr(sink):
            handler.log_error("Bad request syntax %s","synthetic-private-text")
            try:
                raise ValueError("synthetic-private-text")
            except ValueError:
                LocalHTTPServer.handle_error(None,None,("synthetic-private-text",0))
        self.assertNotIn("synthetic-private-text",sink.getvalue())
        self.assertNotIn("Traceback",sink.getvalue())

    def test_sensitive_user_text_is_blocked_without_echo(self):
        for index, value in enumerate(sensitive_examples()):
            with self.subTest(example=index):
                with self.assertRaises(ValueError) as error:
                    records.title(value)
                self.assertNotIn(value, str(error.exception))
                with self.assertRaises(ValueError):
                    reviews._text("已核对 " + value)

    def test_common_language_numbers_punctuation_and_units_still_work(self):
        for name in [
            "90/90 转髋", "杠铃硬拉 42.5 kg × 3", "平板卧推 3 × 8 @7.5",
            "2028-01-13 18:30", "谷物 110.5 kcal/100g", "200/250 克", "A/B 训练", "Pogo Jumps",
            "肩袖外旋（左/右）", "Greek yogurt 2.5%", "面包、牛奶和水煮蛋", "半糖·拿铁",
            "St. Louis-style ribs", "脚部在画面外，不能判断脚掌位置。", "RPE 7–8",
            "卧推 4×8@7.5", "4×8 @RPE7.5", "卧推@RIR2", "卧推@RPE 8", "按 5/3/1 计划",
        ]:
            with self.subTest(name=name):
                self.assertEqual(records.title(name), name)
                reviews._text(name)

    def test_nested_values_and_old_queued_changes_have_the_same_guard(self):
        # Stable row IDs are structural. A token-shaped dish label is not.
        for key in ["cafebabe" * 4, "01" * 32, "12345678-1234-4321-abc0-000000000000", "meal1"]:
            change = {"kind": "meal", "id": key, "value": {"dishes": [{"name": "鸡蛋"}]}}
            records.ensure_safe_text([change])
            records.ensure_safe_text([dict(change, value=None)])
        for index, value in enumerate(sensitive_examples()):
            with self.subTest(example=index), self.assertRaises(ValueError):
                records.ensure_safe_text([{"id": "test", "value": {"dishes": [{"ingredients": [{"name": value}]}]}}])

    def test_opaque_remote_id_never_loosens_text_checks(self):
        tmp=self.enterContext(TemporaryDirectory())
        store=Store(Path(tmp)/"rows.sqlite3")
        db=self.enterContext(closing(store.connect()))
        cfg=auto.new_grant(ORIGIN,TODAY,["training"])
        journal=Journal(cfg)
        with db:
            grant=auto.bind(db,cfg,journal.policy)
        key="ab"+"0"*13+"c"
        journal.change("work",key,dict(name="平板卧推",sets=1,completedSets=1,kg=38,
                                       phase="正式",measure="reps",reps=5))
        self.assertEqual(auto.Cycle(store,grant,journal).run()["incoming"],1)
        row,=store.records(db,2,"workouts")
        with db:
            store.write(db,2,"workouts","PUT",row["id"],{"weight":42})
        self.assertEqual(auto.Cycle(store,grant,journal).run()["outgoing"],1)
        self.assertEqual(journal.records()["records"]["work",key]["kg"],42)
        for payload in ({"id":key},{"id":key+"_2"},{"name":key},{"name":key+"_2"},{"id":key,"value":{"name":key}}):
            with self.assertRaises(ValueError):
                records.ensure_safe_text(payload)

    def test_rechecks_a_legacy_outbox_even_when_reading_a_lost_receipt(self):
        tmp = self.enterContext(TemporaryDirectory())
        store = Store(Path(tmp) / "isolated.sqlite3")
        db = self.enterContext(closing(store.connect()))
        config = auto.new_grant(ORIGIN, TODAY, ["meals"])
        journal = Journal(config)
        with db:
            grant = auto.bind(db, config, journal.policy)
            payload = {"slot": "午餐", "dishes": [{"name": "person" + "@example.invalid",
                       "items": [{"foodId": 1, "grams": 90}]}]}
            state = {"version": 0, "config": auto.one(grant, TODAY),
                     "pushes": [{"kind": "meal", "id": "row", "value": payload}]}
            db.execute("INSERT INTO diary_outbox VALUES(?,?,?,?)", (2, "test", TODAY, sync.encode(state)))
        with self.assertRaises(ValueError):
            sync.outgoing(store, db, 2, "test", True, check_fresh=False)
        self.assertFalse(journal.calls)

    def test_bad_day_stays_local_while_other_date_synchronises(self):
        from datetime import date, timedelta
        yesterday = (date.fromisoformat(TODAY) - timedelta(days=1)).isoformat()
        tmp = self.enterContext(TemporaryDirectory())
        store = Store(Path(tmp) / "isolated.sqlite3")
        db = self.enterContext(closing(store.connect()))
        config = auto.new_grant(ORIGIN, yesterday, ["meals", "training"])
        journal = Journal(config)
        bad = "example" + "@example.invalid"
        with db:
            cfg = auto.bind(db, config, journal.policy)
            for when, name in ((TODAY, bad), (yesterday, "早餐")):
                store.write(db, 2, "meals", "POST", None, dict(
                    date=when, name=name, items=[dict(foodId=1, grams=90)]))
            store.write(db, 2, "workouts", "POST", None, dict(
                date=yesterday, exerciseId=4, sets=2, reps=3, weight=35, done=True,
                pain="不应带出", notes="只在本机"))
            store.write(db, 1, "meals", "POST", None, dict(
                date=yesterday, name="另一档案的合成早餐", items=[dict(foodId=1, grams=45)]))
        report = auto.Cycle(store, cfg, journal).run()
        self.assertEqual(report["invalid"], [TODAY])
        self.assertEqual(len(journal.records(yesterday)["records"]), 2)
        for text in (bad, "不应带出", "只在本机", "另一档案的合成早餐"):
            self.assertNotIn(text, str(journal.calls))
        self.assertEqual(len(store.records(db, 2, "meals")), 2)
        self.assertFalse(db.execute("SELECT 1 FROM diary_outbox").fetchone())
