"""Local playback checks. No media, network, system account or personal database."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from backend import bench_feedback, diary_auto, diary_reviews, diary_sync
from backend.store import Store


DAY = "2025-04-08"
CLIP = dict(name="平板卧推", view="本机视频", duration=10, sampleSeconds=.08, marks=[],
            reps=[dict(start=.1, bottom=1.2, rise=1.5, end=2.1), dict(start=3, bottom=4, end=5.5)])
PROOF = "8b" * 32
DETAIL = dict(angle="side", method="manual", partial=False, rep=2, proof=PROOF)


class VideoEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        root.mkdir(parents=True, exist_ok=True)
        temp = cls.enterClassContext(TemporaryDirectory(dir=root))
        cls.store = Store(Path(temp) / "synthetic.sqlite3")
        cls.blank = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.blank.backup(self.db)

    def call(self, event="reviews", **data):
        return diary_sync.dispatch(self.store, self.db, 2, event, {"date": DAY, **data})

    def workout(self, **changes):
        row = dict(date=DAY, exerciseId=4, sets=1, completedSets=1, reps=5, weight=50)
        return self.store.write(self.db, 2, "workouts", "POST", None, {**row, **changes})["id"]

    def command(self, **changes):
        return {"id": "local-clip", "clip": CLIP, "evidence": DETAIL, **changes}

    def test_select_one_set_without_changing_the_ledger_or_reusing_another_video(self):
        left, right = self.workout(), self.workout(weight=60)
        group = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES(2)").lastrowid
        for index, target in enumerate((left, right), 1):
            self.db.execute("INSERT INTO workout_set_members VALUES(?,?,?,?)", (target, group, index, "work"))
        before = self.store.records(self.db, 2, "workouts")
        command = self.command(rowId=right, revision=self.call()["revision"])
        saved = self.call("review-video", **command)
        self.assertEqual(saved, self.call("review-video", **command))
        [review] = saved["items"]
        self.assertEqual((review["via"], review["linked"]), ("手动", [right]))
        self.assertEqual((review["marks"][0]["at"], review["marks"][0]["label"]), (4, "第 2 次最低点"))
        self.assertIn("手动", review["marks"][0]["observation"])
        self.assertIn("推起", review["marks"][0]["cue"])
        self.assertIn("主观强度", review["limits"])
        self.assertTrue(review["localMatch"])
        self.assertNotIn(PROOF, json.dumps(saved))
        [raw] = self.db.execute("SELECT data FROM diary_reviews").fetchone()
        self.assertNotIn(PROOF, raw)
        diary_reviews.validate([json.loads(raw)])
        with self.assertRaises(ValueError):
            self.call("review-video", **{**command, "rowId": left})
        self.assertEqual(self.store.records(self.db, 2, "workouts"), before)
        self.assertEqual(self.db.execute("SELECT count(*) FROM bench_feedback").fetchone()[0], 0)

    def test_same_length_wrong_video_deleted_source_and_wrong_profile_are_blocked(self):
        day = self.call("review-video", **self.command())
        source = dict(id="local-clip", source="local", revision=day["revision"])
        checked = dict(**source, proof=PROOF)
        self.assertEqual(self.call(checkVideo=checked), {"matched": True})
        for changes in (dict(proof="af"*32), dict(proof=None), dict(id="unknown"), dict(source="diary"),
                        dict(revision="old"), dict(path="fixture.webm")):
            with self.subTest(keys=tuple(changes)), self.assertRaises(ValueError):
                self.call(checkVideo={**checked, **changes})
        with self.assertRaises(ValueError):
            diary_sync.dispatch(self.store, self.db, 1, "reviews", dict(date=DAY, checkVideo=checked))
        self.call("review-delete", **source)
        self.assertEqual(self.db.execute("SELECT count(*) FROM diary_local_video_refs").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            self.call(checkVideo=checked)
        with self.assertRaises(ValueError):
            self.call("review-video", **self.command())

    def test_frame_limits_take_precedence_over_timing_and_missing_evidence(self):
        for index, case in enumerate((dict(angle="limited"), dict(partial=True))):
            current = self.call("review-video", **self.command(id=f"limited-{index}", evidence={**DETAIL, **case}))
            row = current["items"][0]
            self.assertIn("看不清", row["limits"])
            self.assertIn("侧面", row["marks"][0]["cue"])
            self.assertIsNone(row["suggestedSeconds"])
        [old] = self.call("review-video", id="older", clip=CLIP)["items"][:1]
        self.assertFalse(old.get("localMatch"))
        self.assertEqual(old["marks"], [])
        with self.assertRaises(ValueError):
            self.call("review-video", **self.command(clip={**CLIP, "reps": []}))

    def test_wrong_date_or_moved_set_never_leaves_an_orphan_clip(self):
        ident = self.workout()
        old = self.call()["revision"]
        squat = self.workout(exerciseId=1)
        fresh = self.call()["revision"]
        for rev, target in ((old, ident), (fresh, squat), (fresh, True), (fresh, 98765), (None, ident)):
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.call("review-video", **self.command(revision=rev, rowId=target))
        self.assertEqual(self.call()["items"], [])

    def test_closed_vocabulary_and_untrusted_video_metadata(self):
        for change in (dict(rep=True), dict(rep=0), dict(rep=3), dict(angle="其他"), dict(method="other"),
                       dict(partial=1), dict(proof=""), dict(proof="f"*65), dict(filename="fixture.webm")):
            with self.subTest(keys=tuple(change)), self.assertRaises(ValueError):
                self.call("review-video", **self.command(evidence={**DETAIL, **change}))
        for patch in (dict(view="fixture.webm"), dict(marks=[dict(at=2, label="测试", observation="未知")])):
            with self.assertRaises(ValueError):
                self.call("review-video", **self.command(clip={**CLIP, **patch}))
        self.assertEqual(self.call()["items"], [])

    def feedback(self, ident=None, video=False):
        records = self.store.records(self.db, 2, "workouts")
        state = bench_feedback.state(self.db, 2, records, date.today().isoformat())
        if not ident:
            return state
        cmd = dict(action="save", confirm=True, id=ident, date=DAY, outcome="unclear", remind=True,
                   goal=.5, revision=state["revision"])
        if video:
            cmd["videoSource"] = dict(source="local", date=DAY, confirm=True, id="local-clip",
                                      revision=self.call()["revision"])
        return bench_feedback.change(self.store, self.db, 2, cmd)["benchFeedback"]

    def test_unlink_or_delete_stales_only_the_dependent_cue(self):
        first, second = self.workout(), self.workout()
        self.call("review-video", **self.command())
        self.assertEqual(self.feedback(first, True)["cue"]["id"], first)
        source = dict(source="local", id="local-clip")
        current = self.call()
        self.assertEqual(current["items"][0]["linked"], [first])
        self.call("review-link", **source, revision=current["revision"], rowId=second)
        self.assertIsNone(self.feedback()["cue"])
        self.assertTrue(self.feedback()["items"][0]["stale"])
        self.assertEqual(self.feedback(second, True)["cue"]["id"], second)
        self.call("review-link", **source, revision=self.call()["revision"], rowId=second)
        self.assertEqual(self.feedback()["cue"]["id"], second)
        self.call("review-delete", **source, revision=self.call()["revision"])
        self.assertIsNone(self.feedback()["cue"])
        self.assertTrue(all(item["stale"] and not item["remind"] for item in self.feedback()["items"]))
        self.assertEqual(self.feedback(second)["cue"]["id"], second)
        self.assertEqual(self.db.execute("SELECT count(*) FROM bench_video_sources").fetchone()[0], 0)

    def test_unlink_does_not_cancel_ordinary_feedback(self):
        first = self.workout()
        self.call("review-video", **self.command(rowId=first, revision=self.call()["revision"]))
        self.feedback(first, True)
        self.feedback(first)
        self.call("review-link", source="local", id="local-clip", revision=self.call()["revision"], rowId=None)
        self.assertEqual(self.feedback()["cue"]["id"], first)
        self.assertFalse(self.feedback()["items"][0]["stale"])

    def test_empty_diary_analysis_is_not_video_feedback_evidence(self):
        ident = self.workout()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        diary_reviews.save(self.db, 2, DAY, [{**CLIP, "kind": "动作视频", "reps": [], "state": "仅分析",
            "recordIds": [], "id": "empty", "summary": "机位不清", "limits": "看不清", "tip": "下次平板卧推前提醒我，最低点停顿0.6秒。"}])
        view = self.call()
        self.assertIsNone(view["items"][0]["suggestedSeconds"])
        source = dict(id="empty", source="diary", date=DAY, revision=view["revision"], confirm=True)
        with self.assertRaises(ValueError):
            bench_feedback.change(self.store, self.db, 2, dict(id=ident, action="save", confirm=True, date=DAY,
                revision=self.feedback()["revision"], goal=.6, outcome="unclear", remind=True, videoSource=source))
        self.assertIsNone(self.feedback()["cue"])

    def test_scope_change_never_reenables_a_previous_diary_video_cue(self):
        ident = self.workout()
        grant = diary_auto.new_grant("https://sample.invalid.chatgpt.site", DAY, ["training", "reviews"])
        diary_auto.bind(self.db, grant, {**grant, "protocol": diary_sync.PROTOCOL,
                                         "autoVersion": diary_auto.AUTO, "account": "a"*64})
        diary_reviews.save(self.db, 2, DAY, [{**CLIP, "kind": "动作视频", "state": "仅分析",
            "recordIds": [], "id": "received", "summary": "合成复盘", "limits": "只能核对时间点"}], automatic=True)
        source = dict(id="received", source="diary", date=DAY, revision=self.call()["revision"], confirm=True)
        bench_feedback.change(self.store, self.db, 2, dict(id=ident, action="save", confirm=True, date=DAY,
                revision=self.feedback()["revision"], goal=.6, outcome="unclear", remind=True, videoSource=source))
        self.assertEqual(self.feedback()["cue"]["id"], ident)
        for scopes in ('["training"]', '["reviews","training"]'):
            self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2", (scopes,))
            self.assertIsNone(self.feedback()["cue"])
            self.assertTrue(self.feedback()["items"][0]["stale"])
            self.assertFalse(self.feedback()["items"][0]["remind"])

    def test_video_id_cannot_be_replayed_on_a_different_day(self):
        self.call("review-video", **self.command())
        with self.assertRaises(ValueError):
            self.call("review-video", date="2025-04-07", **self.command())
        self.assertEqual(self.call(date="2025-04-07")["items"], [])

    def test_undone_manual_link_does_not_attach_to_a_new_attempt_reusing_the_plan_row(self):
        ident = self.workout()
        self.call("review-video", **self.command(rowId=ident, revision=self.call()["revision"]))
        self.feedback(ident, True)
        for count in (0, 1):
            self.store.write(self.db, 2, "workouts", "PUT", ident, dict(completedSets=count))
            [clip] = self.call()["items"]
            self.assertEqual(clip["linked"], [])
            self.assertTrue(clip["detached"])
            self.assertIsNone(self.feedback()["cue"])
        chosen = self.call("review-link", source="local", id="local-clip",
                           revision=self.call()["revision"], rowId=ident)
        self.assertEqual(chosen["items"][0]["linked"], [ident])
        self.assertIsNone(self.feedback()["cue"])

    def _remote_marker(self):
        ident = self.workout()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        item = {**CLIP, "kind":"动作视频","state":"仅分析","id":"received","recordIds":[],
                "summary":"合成复盘","limits":"仅供核对",
                "reps":[],"marks":[dict(at=3.2,label="回看",observation="手腕轨迹可见",cue="对照最低点")]}
        diary_reviews.save(self.db, 2, DAY, [item])
        source = dict(id="received",source="diary",date=DAY,revision=self.call()["revision"],confirm=True)
        bench_feedback.change(self.store, self.db, 2, dict(id=ident, action="save", confirm=True, date=DAY,
            revision=self.feedback()["revision"], goal=.6, outcome="unclear", remind=True, videoSource=source))
        self.assertEqual(self.feedback()["cue"]["id"], ident)
        return item, ident

    def test_changed_marker_timeline_invalidates_link_even_when_duration_and_empty_reps_match(self):
        item, ident = self._remote_marker()
        for at in (2.4, 3.2):
            diary_reviews.save(self.db, 2, DAY, [{**item, "marks":[{**item["marks"][0],"at":at}]}])
            [clip] = self.call()["items"]
            self.assertTrue(clip["detached"])
            self.assertEqual(clip["linked"], [])
            self.assertIsNone(self.feedback()["cue"])
            self.assertTrue(self.feedback()["items"][0]["stale"])
        self.assertEqual(ident, self.store.records(self.db,2,"workouts")[0]["id"])

    def test_changed_evidence_holds_only_the_next_cue_not_the_manual_row(self):
        item, ident = self._remote_marker()
        diary_reviews.save(self.db, 2, DAY, [{**item, "summary":"修改标题"}])
        self.assertEqual(self.feedback()["cue"]["id"], ident)
        changed = {**item, "marks":[{**item["marks"][0], "observation":"手腕被遮挡"}]}
        for revised in (changed, item):
            diary_reviews.save(self.db, 2, DAY, [revised])
            self.assertEqual(self.call()["items"][0]["linked"], [ident])
            self.assertIsNone(self.feedback()["cue"])
            self.assertTrue(self.feedback()["items"][0]["stale"])

    def test_single_sided_and_missed_attempts_are_distinguishable_when_linking(self):
        self.workout(side="left", failedReps=1)
        self.workout(side="right")
        first, second = self.call()["targets"]["work"]
        self.assertIn("左侧", first["label"])
        self.assertIn("未完成 1 次", first["label"])
        self.assertIn("右侧", second["label"])
