"""All conversations in this suite belong to a fresh disposable diary."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from uuid import uuid4

from backend import training_chat as chat, workout_import, workout_sets, focus_clock
from backend.store import Store, day


SAMPLE = json.loads(Path(__file__).with_name('training_chat_sample.json').read_text(encoding='utf-8'))
PLAN, EXPECTED, RECORD = SAMPLE['plan'], SAMPLE['expected'], SAMPLE['record']
FIRST, SECOND, THIRD, FOURTH = SAMPLE['turns']


def populate(store, db, uid, today):
    yesterday = (date.fromisoformat(today)-timedelta(days=1)).isoformat()
    store.write(db, uid, "profile", "PUT", None, dict(equipment="健身房", goals=["提升力量"]))
    for eid, sets, reps, minutes in [(24, 8, 15, None), (52, 1, 1, 85)]:
        store.write(db, uid, "workouts", "POST", None, dict(
            date=yesterday, exerciseId=eid, sets=sets, reps=reps, minutes=minutes, done=True))
    parsed = workout_import.preview_request(dict(kind="plan", text=PLAN), store.exercises(db, uid))
    assert len(parsed["rows"]) == 10 and not parsed["warnings"], parsed
    workout_import.apply_batch(db, uid, dict(kind="plan", date=today, rows=parsed["rows"],
        title=parsed["title"], individualSets=True, confirm=True), store, day)
    store.write(db, uid, "workouts", "POST", None, dict(
        date=yesterday, exerciseId=parsed["rows"][-1]["exerciseId"], sets=3, reps=10, weight=12, done=True))


class ChatCase(TestCase):
    uid = 2

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name)/"test.db")
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.today = date.today().isoformat()
        self.yesterday = (date.today()-timedelta(days=1)).isoformat()

    def start(self):
        with self.db:
            populate(self.store, self.db, self.uid, self.today)
        return self.read()

    def read(self):
        with self.db:
            self.view = chat.read(self.store, self.db, self.uid, self.today)
        return self.view

    def request(self, text="", action="say", **fields):
        return dict(action=action, version=self.view["version"], requestId=uuid4().hex,
                    session=self.view["session"], text=text, **fields)

    def post(self, data):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.view = chat.change(self.store, self.db, self.uid, self.today, data)
        return self.view

    def say(self, text="", **kwargs):
        return self.post(self.request(text, **kwargs))

    def records(self, selected=None):
        selected = selected or self.today
        return self.store.records(self.db, self.uid, "workouts", selected, selected)

    def test_four_turns(self):
        self.assertEqual(self.start()["text"], PLAN)
        history, original = self.records(self.yesterday), self.records()
        self.assertIn("累不累", self.say(FIRST)["reply"])
        self.assertEqual(len(self.view["rows"]), 10)
        self.assertEqual(self.say(SECOND)["feedback"], "今天没有明显疲惫感")
        self.assertTrue(self.view["askFirst"])
        self.assertEqual(self.store.records(self.db, self.uid, "metrics"), [])
        proposed = self.say(THIRD)
        self.assertEqual(proposed["status"], "草稿")
        self.assertEqual(proposed["text"], EXPECTED)
        self.assertEqual([r["weight"] for r in proposed["rows"] if r.get("suggested")], [105, 120])
        self.assertEqual(self.records(), original)
        self.assertEqual(self.say(FOURTH)["text"], EXPECTED)
        self.assertEqual(self.view["status"], "已采用")
        self.say(FOURTH)
        with closing(Store(self.store.path).connect()) as reopened:
            self.assertEqual(chat.read(self.store, reopened, self.uid, self.today)["text"], EXPECTED)
        saved = self.records()
        self.assertEqual(sum(w["sets"] for w in saved), 18)
        self.assertEqual(sum(w["completedSets"] for w in saved), 0)
        self.assertEqual([sum(w["sets"] for w in saved if w["exerciseId"] == 5 and w["phase"] == p)
                          for p in ("warmup", "work")], [4, 4])
        self.assertEqual(len(self.view["rows"]), 9)
        self.assertRegex(self.say("怎么把 115 改到 120 了？")["reply"], r"热身.*120.*115.*回退|热身.*120.*回退.*115")
        self.assertEqual(self.records(), saved)
        self.assertEqual(self.records(self.yesterday), history)
        self.assertEqual(self.say(action="clear")["messages"], [])
        self.assertEqual(self.read()["text"], EXPECTED)

    def test_step_receipt_and_undo(self):
        self.start()
        self.say(SECOND)
        self.say(THIRD)
        self.say(FOURTH)
        self.say("如果第一组 RPE 9 怎么办")
        self.assertFalse(any(w["completedSets"] for w in self.records()))
        req = self.request(RECORD)
        self.post(req)
        self.assertTrue(self.post(req)["replayed"])
        self.say(RECORD)
        def check(load):
            rows = [w for w in self.records() if w.get("setRole") == "backoff"]
            self.assertEqual([(w["weight"], w["completedSets"], w.get("effort")) for w in rows],
                             [(115, 1, 9), (load, 0, None), (load, 0, None)])
            self.assertEqual(sum(w["volume"] for w in self.records()), 460)
        check(110)
        self.assertIn("110kg 2×4", self.read()["remainingText"])
        self.assertNotIn("115kg 1×4", self.view["remainingText"])
        self.say("撤回最后一步")
        check(115)

    def test_stale_and_protected(self):
        self.start()
        self.say(SECOND)
        self.say(THIRD)
        apply = self.request(FOURTH)
        first = self.records()[0]
        with self.db:
            workout_sets.step(self.store, self.db, 2, dict(action="complete", requestId=uuid4().hex,
                revision=workout_sets.revision(self.db, 2, self.store.records(self.db, 2, "workouts")),
                date=self.today, id=first["id"], weight=55, reps=4))
        changed = self.records()
        with self.assertRaises(workout_sets.StaleWorkout):
            self.post(apply)
        self.assertTrue(self.read()["stale"])
        self.assertEqual(self.records(), changed)

    def test_new_plan_duration_exclusion_and_revision(self):
        with self.db:
            self.store.write(self.db, 2, "profile", "PUT", None, dict(equipment="健身房", goals=["提升力量"]))
            for eid, weight, repetitions in [(5, 92.5, 5), (6, 50, 8), (44, 32, 10)]:
                self.store.write(self.db, 2, "workouts", "POST", None, dict(
                    exerciseId=eid, date=self.yesterday, sets=4, reps=repetitions,
                    done=True, weight=weight, effort=7.5, notes="不外发的私人备注"))
        self.read()
        first = self.say("今天有 70 分钟，练硬拉和背，参考上次，不想做划船")
        self.assertEqual(first["minutes"], 70)
        self.assertTrue(first["draft"])
        self.assertIn("92.5", first["reply"])
        self.assertIn("7.5", first["reply"])
        main = [w for w in first["rows"] if w["exerciseId"] == 5]
        self.assertTrue(main)
        second = self.say("只有 45 分钟了，主项不动")
        self.assertEqual(second["minutes"], 45)
        self.assertEqual(main, [w for w in second["rows"] if w["exerciseId"] == 5])
        third = self.say("用大剪刀下拉")
        self.assertIn("大剪刀下拉", third["text"])
        self.assertEqual(self.records(), [])
        adopted = self.say("按第二版")
        self.assertEqual(adopted["status"], "已采用")
        self.assertEqual(adopted["text"], second["text"])
        for v in (first, second, third, adopted):
            self.assertNotIn("划船", v["text"])
        self.assertFalse(any(w["completedSets"] for w in self.records()))

    def test_no_history_and_ambiguous_row(self):
        self.read()
        result = self.say("今天有 70 分钟，练硬拉和背，参考上次，不想做划船")
        self.assertIn("没有", result["reply"])
        self.assertTrue(any(r.get("weightUnknown") for r in result["rows"]))
        self.assertFalse(self.records())

    def test_bench_relative_exact_and_negation(self):
        with self.db:
            self.store.write(self.db, 2, "workouts", "POST", None, dict(
                exerciseId=4, date=self.today, sets=3, reps=6, weight=66, rest=120))
        self.read()
        result = self.say("卧推只改第二组，加到 73")
        self.assertEqual([w["weight"] for w in self.records()], [66, 73, 66])
        self.say("再加 5")
        for turn in ("如果减到 65 呢", "怎么改成了78", "不要改到65", "我说的是昨天", "只给我可以复制的"):
            self.say(turn)
            self.assertEqual([w["weight"] for w in self.records()], [66, 78, 66])
        self.say("撤回最后一步")
        self.assertEqual([w["weight"] for w in self.records()], [66, 73, 66])
