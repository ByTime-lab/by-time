"""Synthetic SQLite checks for local clip links and bench hints. No media or transport."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import bench_feedback, diary_auto, diary_records, diary_reviews, diary_sync, workout_sets
from backend.store import Store


class Day(date):
    @classmethod
    def today(cls):
        return cls(2025, 2, 18)


TODAY = "2025-02-18"
PRIOR = "2025-02-16"
BETWEEN = "2025-02-17"
CLIP = dict(name="平板卧推", duration=8, view="侧面", sampleSeconds=.08, marks=[],
            reps=[dict(start=1, bottom=2, rise=2.1, end=3)])
SOURCE = "local"
REMOTE = dict(id="received", kind="训练内容", state="待确认", status="已训练", recordIds=[],
              summary="仅日记可见的合成训练", limits="仅供核对", moves=[dict(name="平板卧推", sets=1, reps=4)])


class ClipSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        cache.mkdir(parents=True, exist_ok=True)
        folder = cls.enterClassContext(TemporaryDirectory(dir=cache))
        cls.store = Store(Path(folder) / "synthetic.sqlite3")
        cls.template = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.enterContext(patch.object(bench_feedback, "date", Day))
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.template.backup(self.db)

    def write(self, day=TODAY, **changes):
        row = dict(date=day, exerciseId=4, sets=1, reps=4, weight=45, completedSets=1)
        return self.store.write(self.db, 2, "workouts", "POST", None, {**row, **changes})["id"]

    def call(self, action, data):
        return diary_sync.dispatch(self.store, self.db, 2, action, data)

    def read(self, day=TODAY):
        return self.call("reviews", {"date": day})

    def video(self, day=TODAY, rid="clip-a", **changes):
        return self.call("review-video", {"date": day, "id": rid, "clip": {**CLIP, **changes}})

    def request(self, result, rid="clip-a", source=SOURCE, **extra):
        return {"date": result["date"], "id": rid, "source": source, "revision": result["revision"], **extra}

    def links(self):
        return self.db.execute("SELECT COUNT(*) FROM diary_review_links WHERE user_id=2 AND row_id>0").fetchone()[0]

    def state(self, today=TODAY):
        return bench_feedback.state(self.db, 2, self.store.records(self.db, 2, "workouts"), today)

    def feedback(self, target, day=PRIOR, **changes):
        value = dict(id=target, date=day, confirm=True, action="save", revision=self.state()["revision"],
                     goal=.5, remind=True, outcome="unclear")
        return bench_feedback.change(self.store, self.db, 2, {**value, **changes})

    def meal(self, slot="早餐"):
        value = dict(date=TODAY, name=slot, items=[dict(foodId=1, grams=90)])
        return self.store.write(self.db, 2, "meals", "POST", None, value)["id"]

    def grant(self):
        device = diary_auto.new_grant("https://sample.invalid.chatgpt.site", PRIOR, ["training", "reviews"])
        diary_auto.bind(self.db, device, {**device, "protocol":diary_sync.PROTOCOL,
                                         "autoVersion":diary_auto.AUTO, "account":"a"*64})

    def video_set(self, source, **changes):
        snapshot = workout_sets.preview(self.store, self.db, 2, TODAY, 4)
        args = dict(revision=snapshot["revision"], date=TODAY, exerciseId=4, kind="record",
                    videoSource=source, rows=[dict(weight=45, reps=1, done=True)])
        return workout_sets.save(self.store, self.db, 2, {**args, **changes})

    def test_delayed_manual_link_rejects_reused_integer_even_identical_row(self):
        self.write()
        target = self.write()
        old = self.request(self.video(), rowId=target)
        self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (target,))
        self.assertEqual(self.write(), target)
        with self.assertRaises(ValueError):
            self.call("review-link", old)
        self.assertEqual(self.links(), 0)

    def test_no_consent_disallows_snapshot_and_orphan_legacy_reviews_never_surface(self):
        target = self.write()
        self.video()
        with self.assertRaises(ValueError):
            diary_reviews.save(self.db, 2, TODAY, [REMOTE])
        self.db.execute("INSERT INTO diary_reviews VALUES(2,?,'diary','received',?)",
                        (TODAY, json.dumps(REMOTE, ensure_ascii=False)))
        result = self.read()
        self.assertEqual([r["source"] for r in result["items"]], ["local"])
        self.assertNotIn(REMOTE["summary"], str(result))
        self.assertEqual(diary_reviews.pending_counts(self.db, 2, TODAY)["work"], 0)
        with self.assertRaises(ValueError):
            self.call("review-link", self.request(result, rid="received", source="diary", rowId=target))
        self.assertTrue(diary_reviews.visible(self.db, 2, PRIOR))

    def test_policy_reduction_hides_automatic_snapshots_without_deleting_training_or_local_videos(self):
        self.grant()
        target = self.write(day=PRIOR)
        self.video(day=PRIOR)
        diary_reviews.save(self.db, 2, PRIOR, [REMOTE], automatic=True)
        saved = self.read(PRIOR)
        self.assertEqual(len(saved["items"]), 2)
        self.assertEqual(diary_reviews.pending_counts(self.db, 2, PRIOR)["work"], 1)
        self.db.execute("INSERT INTO diary_policy VALUES(2,?,?)", (TODAY, '["reviews","training"]'))
        pending = self.read(PRIOR)
        self.assertTrue(pending["changing"])
        self.assertEqual([r["source"] for r in pending["items"]], ["local"])
        self.assertEqual(diary_reviews.pending_counts(self.db, 2, PRIOR)["work"], 0)
        self.assertFalse(diary_reviews.visible(self.db, 2, PRIOR))
        for current in (saved, pending):
            with self.assertRaises(ValueError):
                self.call("review-link", self.request(current, rid="received", source="diary", rowId=target))
        self.db.execute("DELETE FROM diary_policy WHERE user_id=2")
        self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2", ('["training"]',))
        self.assertEqual(len(self.read(PRIOR)["items"]), 1)
        with self.assertRaises(ValueError):
            diary_reviews.save(self.db, 2, PRIOR, [], automatic=True)
        self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2", ('["reviews","training"]',))
        self.assertEqual(len(self.read(PRIOR)["items"]), 2)
        self.assertEqual([r["id"] for r in self.store.records(self.db, 2, "workouts")], [target])

    def test_mixed_day_preserves_manual_items_only_until_automatic_content_changes(self):
        self.grant()
        self.video()
        diary_reviews.save(self.db, 2, TODAY, [REMOTE])
        other = {**REMOTE, "id":"automatic", "summary":"仅自动同步可见"}
        diary_reviews.save(self.db, 2, TODAY, [REMOTE, other], automatic=True)
        self.assertEqual(diary_reviews.pending_counts(self.db, 2, TODAY)["work"], 2)
        self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2", ('["training"]',))
        self.assertEqual({i["id"] for i in self.read()["items"]}, {"received","clip-a"})
        self.assertEqual(diary_reviews.pending_counts(self.db, 2, TODAY)["work"], 1)
        self.db.execute("UPDATE diary_auto SET scopes=? WHERE user_id=2", ('["reviews","training"]',))
        newest = {**REMOTE, "summary":"更新后的仅自动同步内容"}
        diary_reviews.save(self.db, 2, TODAY, [newest, other], automatic=True)
        diary_auto.disable(self.db)
        self.assertEqual([r["source"] for r in self.read()["items"]], ["local"])
        incoming = diary_reviews.incoming(self.db, 2, TODAY, [newest, other])
        self.assertEqual(incoming, [newest, other])
        diary_reviews.save(self.db, 2, TODAY, incoming)
        self.assertTrue(diary_reviews.visible(self.db, 2, TODAY))
        self.assertIsNone(diary_reviews.incoming(self.db, 2, TODAY, [newest, other]))
        self.assertEqual(len(self.read()["items"]), 3)
        self.call("revoke", {"confirm":True})
        self.assertEqual([r["source"] for r in self.read()["items"]], ["local"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM diary_reviews WHERE source='diary'").fetchone()[0], 0)

    def test_manual_import_can_reconfirm_hidden_day_but_empty_dates_remain_incremental(self):
        self.grant()
        diary_reviews.save(self.db, 2, TODAY, [REMOTE], automatic=True)
        diary_auto.disable(self.db)
        scope = dict(scopes=["reviews"], first=BETWEEN, last=TODAY, analysis=False)
        for when in (BETWEEN, TODAY):
            self.db.execute("INSERT INTO diary_head VALUES(2,?,?,1,?,'synthetic')",
                            (when, diary_sync.sync_scope(scope), diary_sync.local_digest({}, [], when)))
        self.assertEqual(diary_sync.changes_request(self.store, self.db, 2, scope)["known"], {BETWEEN:1})
        diary_reviews.save(self.db, 2, TODAY, [REMOTE])
        self.assertEqual(diary_sync.changes_request(self.store, self.db, 2, scope)["known"], {BETWEEN:1, TODAY:1})

    def test_delayed_delete_cannot_accept_same_clip_key_on_another_day(self):
        old = self.request(self.video(PRIOR))
        self.video(TODAY)
        with self.assertRaises(ValueError):
            self.call("review-delete", {**old, "date": TODAY})
        self.assertEqual(len(self.read(TODAY)["items"]), 1)
        self.assertEqual(len(self.read(PRIOR)["items"]), 1)

    def test_review_video_retry_is_idempotent_and_delete_tombstone_blocks_late_replay(self):
        first = self.video()
        self.assertEqual(len(self.video()["items"]), 1)
        self.call("review-delete", self.request(first))
        try:
            self.video()
        except ValueError:
            pass
        self.assertEqual(self.read()["items"], [])

    def test_older_link_cannot_overwrite_a_newer_manual_choice(self):
        left, right = self.write(), self.write()
        old = self.video()
        changed = self.call("review-link", self.request(old, rowId=right))
        self.assertEqual(changed["items"][0]["linked"], [right])
        with self.assertRaises(ValueError):
            self.call("review-link", self.request(old, rowId=left))
        self.assertEqual(self.read()["items"][0]["linked"], [right])

    def test_manual_bench_clip_link_cannot_target_a_different_exercise(self):
        squat = self.write(exerciseId=1)
        with self.assertRaises(ValueError):
            self.call("review-link", self.request(self.video(), rowId=squat))
        self.assertEqual(self.links(), 0)

    def test_picker_includes_only_compatible_performed_exercises_and_no_notes(self):
        first = self.write(notes="不应出现在复盘列表", pain="合成记录")
        second = self.write(weight=55)
        self.write(exerciseId=1)
        self.write(day=PRIOR)
        self.write(completedSets=0)
        result = self.video()
        self.assertEqual(set(result["items"][0]["candidates"]), {first, second})
        for marker in ("不应出现在复盘列表", "合成记录"):
            self.assertNotIn(marker, str(result))

    def test_picker_shows_only_recorded_effort_and_distinguishes_unknown_from_zero(self):
        exact = self.write(effort=6.5)
        bounds = self.write(effort=7, effortMax=8.5)
        absent = self.write(weight=0, weightUnknown=True)
        zero = self.write(weight=0)
        result = self.video()
        labels = {v["id"]:v["label"] for v in result["targets"]["work"]}
        self.assertIn("主观强度 6.5 级", labels[exact])
        self.assertIn("主观强度 7 至 8.5 级", labels[bounds])
        self.assertNotIn("主观强度", labels[absent])
        self.assertIn("负重未填", labels[absent])
        self.assertIn("0 公斤", labels[zero])
        self.assertNotIn("主观强度", str(result["items"]))

    def test_picker_duration_has_no_synthetic_repetition_or_volume(self):
        self.write(weight=0, reps=1, measure="seconds", durationSeconds=14.5)
        [target] = self.video()["targets"]["work"]
        self.assertIn("14.5 秒", target["label"])
        self.assertNotIn("1 次", target["label"])
        self.assertNotIn("volume", target)

    def test_remote_id_reused_across_kinds_cannot_inherit_manual_links(self):
        sample = self.write()
        target = self.meal()
        self.meal()
        self.db.execute("""INSERT INTO workouts(id,user_id,date,data)
                        SELECT ?,user_id,date,data FROM workouts WHERE id=?""", (target, sample))
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        base = dict(id="received", state="仅分析", recordIds=[], summary="合成复盘", limits="仅供核对")
        old = {**base, **CLIP, "kind":"动作视频"}
        new = dict(**base, kind="餐食照片", slot="早餐", basis=["手动"], description="合成早餐", items=[])
        diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([old]))
        linked = self.call("review-link", self.request(self.read(), rid="received", source="diary", rowId=target))
        self.assertEqual(linked["items"][0]["via"], "手动")
        diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([new]))
        self.assertEqual(self.read()["items"][0]["linked"], [])
        self.assertTrue(self.read()["items"][0]["detached"])
        self.assertEqual(self.links(), 0)
        diary_reviews.save(self.db, 2, TODAY, [old])
        self.assertEqual(self.read()["items"][0]["linked"], [])

    def test_legacy_wrong_kind_mapping_is_inactive_without_mutating_on_read(self):
        target = self.write()
        self.video()
        self.db.execute("INSERT INTO diary_review_links VALUES(2,?,'local','clip-a','meal',?)", (TODAY, target))
        before = self.db.total_changes
        result = self.read()
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(result["items"][0]["linked"], [])
        self.assertTrue(result["items"][0]["detached"])
        repaired = self.call("review-link", self.request(result, rowId=target))
        self.assertEqual(repaired["items"][0]["linked"], [target])
        self.assertFalse(repaired["items"][0]["detached"])

    def test_same_day_work_type_reuse_or_plan_promotion_does_not_keep_video_selection(self):
        target = self.write()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        base = dict(id="received", state="仅分析", recordIds=[], summary="合成复盘", limits="仅供核对")
        clip = {**base, **CLIP, "kind":"动作视频"}
        other = dict(**base, kind="训练内容", status="已训练", moves=[dict(name="卧推", sets=1, reps=4)])
        def sync(row):
            diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([row]))
            return self.read()

        def select(result):
            return self.call("review-link", self.request(result, rid="received", source="diary", rowId=target))

        select(sync(clip))
        annotated = sync({**clip, "summary":"已核对"})
        self.assertEqual(annotated["items"][0]["via"], "手动")
        switched = sync(other)
        self.assertEqual(switched["items"][0]["linked"], [])
        select(switched)
        aliased = sync({**other, "moves":[dict(name="平板卧推", sets=1, reps=4)]})
        self.assertEqual(aliased["items"][0]["via"], "手动")
        planned = sync({**other, "status":"计划"})
        self.assertEqual(planned["items"][0]["linked"], [])
        self.assertEqual(sync(other)["items"][0]["linked"], [])
        with self.assertRaises(ValueError):
            select(planned)

    def test_changed_video_under_same_diary_id_must_be_reselected_even_at_same_duration(self):
        source = self.write(day=PRIOR)
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        clip = {**CLIP, "kind":"动作视频", "state":"仅分析", "recordIds":[], "summary":"合成复盘",
                "limits":"仅供核对", "id":"received", "tip":"下次平板卧推前提醒我，最低点停顿0.6秒。"}
        diary_reviews.save(self.db, 2, PRIOR, diary_reviews.validate([clip]))
        for change in (dict(duration=10), dict(reps=[dict(start=1.8, bottom=2.5, rise=2.6, end=4)])):
            linked = self.call("review-link", self.request(self.read(PRIOR), rid="received", source="diary", rowId=source))
            self.assertEqual(linked["items"][0]["suggestedSeconds"], .6)
            clip = {**clip, **change}
            diary_reviews.save(self.db, 2, PRIOR, diary_reviews.validate([clip]))
            current = self.read(PRIOR)
            self.assertEqual(current["items"][0]["linked"], [])
            self.assertTrue(current["items"][0]["unlinked"])
            self.assertIsNone(current["items"][0]["suggestedSeconds"])
            for day in (linked, current):
                with self.assertRaises(ValueError):
                    self.feedback(source, videoSource=self.request(day, rid="received", source="diary", confirm=True))
        self.assertEqual(self.state()["items"], [])

    def test_changing_slot_on_same_diary_photo_and_restoring_requires_new_choice(self):
        breakfast = self.meal()
        self.meal("午餐")
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        photo = dict(id="received", kind="餐食照片", state="仅分析", recordIds=[],
                     summary="合成复盘", limits="仅供核对", slot="早餐", basis=["手动"], description="合成餐食", items=[])
        diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([photo]))
        self.call("review-link", self.request(self.read(), rid="received", source="diary", rowId=breakfast))
        for slot in ("午餐", "早餐"):
            diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([{**photo, "slot":slot}]))
            current = self.read()["items"][0]
            self.assertTrue(current["detached"])
            self.assertEqual(current["linked"], [])

    def test_meal_slot_rename_and_restore_does_not_restore_old_manual_choice(self):
        breakfast = self.meal()
        lunch = self.meal("午餐")
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        review = dict(id="received", kind="餐食照片", state="仅分析", recordIds=[],
                      summary="合成复盘", limits="仅供核对", slot="早餐", basis=["手动"], description="合成早餐", items=[])
        diary_reviews.save(self.db, 2, TODAY, diary_reviews.validate([review]))
        arg = self.request(self.read(), rid="received", source="diary")
        self.assertEqual(self.read()["items"][0]["candidates"], [breakfast])
        with self.assertRaises(ValueError):
            self.call("review-link", {**arg, "rowId":lunch})
        self.call("review-link", {**arg, "rowId":breakfast})
        for slot in ("午餐", "早餐"):
            self.db.execute("UPDATE meals SET name=? WHERE id=?", (slot, breakfast))
            current = self.read()["items"][0]
            self.assertEqual(current["linked"], [])
            self.assertTrue(current["detached"])

    def test_manual_link_is_cleared_when_a_record_is_retitled_to_another_exercise(self):
        rid = self.write()
        self.call("review-link", self.request(self.video(), rowId=rid))
        self.db.execute("UPDATE workouts SET data=json_set(data,'$.exerciseId',1,'$.name','杠铃深蹲') WHERE id=?", (rid,))
        self.assertEqual(self.read()["items"][0]["linked"], [])
        self.assertEqual(self.links(), 0)

    def test_link_and_delete_require_displayed_revision_and_matching_source(self):
        rid = self.write()
        self.video()
        for action, extra in (("review-link", {"rowId":rid}), ("review-delete", {})):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.call(action, {"date":TODAY, "source":"local", "id":"clip-a", **extra})
        self.assertEqual(len(self.read()["items"]), 1)
        self.assertEqual(self.links(), 0)

    def test_explicit_unlink_is_durable_until_a_new_manual_selection(self):
        rid = self.write()
        first = self.video()
        self.assertEqual(first["items"][0]["linked"], [rid])
        changed = self.call("review-link", self.request(first, rowId=None))
        self.assertEqual(changed["items"][0]["linked"], [])
        self.assertEqual(self.read()["items"][0]["linked"], [])
        self.assertEqual(self.links(), 0)
        restored = self.call("review-link", self.request(self.read(), rowId=rid))
        self.assertEqual(restored["items"][0]["linked"], [rid])
        self.assertEqual(restored["items"][0]["via"], "手动")

    def test_upgrade_keeps_old_unlink_triggers_from_reassigning_reused_id(self):
        # Simulate migrated user schema where legacy AFTER triggers coexist
        # with the new BEFORE triggers. The legacy trigger must see row_id=0.
        self.db.executescript("""
            CREATE TRIGGER IF NOT EXISTS diary_unlink_work_DELETE AFTER DELETE ON workouts BEGIN
              DELETE FROM diary_review_links WHERE user_id=OLD.user_id AND kind='work' AND row_id=OLD.id;
            END;
            CREATE TRIGGER IF NOT EXISTS diary_unlink_work_UPDATE AFTER UPDATE OF date,user_id ON workouts
            WHEN OLD.date<>NEW.date OR OLD.user_id<>NEW.user_id BEGIN
              DELETE FROM diary_review_links WHERE user_id=OLD.user_id AND kind='work' AND row_id=OLD.id;
            END;
        """ + diary_reviews.SCHEMA)
        rid = self.write()
        self.call("review-link", self.request(self.video(), rowId=rid))
        self.db.execute("UPDATE workouts SET date=? WHERE id=?", (PRIOR, rid))
        self.db.execute("UPDATE workouts SET date=? WHERE id=?", (TODAY, rid))
        self.assertEqual(self.read()["items"][0]["linked"], [])
        self.call("review-link", self.request(self.read(), rowId=rid))
        self.db.execute("DELETE FROM workouts WHERE id=?", (rid,))
        self.assertEqual(self.write(), rid)
        self.assertEqual(self.read()["items"][0]["linked"], [])
        self.assertEqual(self.links(), 0)

    def test_exact_remote_mapping_does_not_point_to_a_replaced_local_exercise(self):
        rid = self.write()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        local = diary_records.local_key(self.db, 2, "work", rid)
        self.db.execute("INSERT INTO diary_base VALUES(2,?,'work',?,'record-a','a','b',0)", (TODAY, local))
        remote = dict(kind="训练内容", state="已记入", status="已训练", id="received",
                      recordIds=["record-a"], summary="合成复盘", limits="仅供核对",
                      moves=[dict(name="平板卧推", sets=1, completedSets=1, reps=4, kg=45)])
        diary_reviews.save(self.db, 2, TODAY, [remote])
        self.assertEqual(self.read()["items"][0]["linked"], [rid])
        self.db.execute("UPDATE workouts SET data=json_set(data,'$.exerciseId',1,'$.name','杠铃深蹲') WHERE id=?", (rid,))
        self.assertEqual(self.read()["items"][0]["linked"], [])
        with self.assertRaises(ValueError):
            self.call("review-link", self.request(self.read(), rid="received", source="diary", rowId=rid))

    def test_revocation_and_regrant_invalidate_old_link_to_reimported_review(self):
        first = self.write()
        self.write()
        remote = {**CLIP, "kind":"动作视频", "id":"shared", "state":"仅分析", "summary":"合成复盘",
                  "limits":"仅供核对", "recordIds":[]}

        def grant():
            self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
            diary_reviews.save(self.db, 2, TODAY, [remote])

        grant()
        old = self.request(self.read(), rid="shared", source="diary", rowId=first)
        self.db.execute("DELETE FROM diary_consent WHERE user_id=2")
        self.assertEqual(self.read()["items"], [])
        grant()
        with self.assertRaises(ValueError):
            self.call("review-link", old)
        self.assertEqual(self.links(), 0)

    def test_independent_videos_have_independent_links_and_no_implicit_cue(self):
        left, right = self.write(), self.write()
        self.video()
        both = self.video(rid="clip-b", duration=12)
        self.assertEqual(len(both["items"]), 2)
        self.assertFalse(any(v["linked"] for v in both["items"]))
        a = self.call("review-link", self.request(both, rowId=left))
        b = self.call("review-link", self.request(a, rid="clip-b", rowId=right))
        self.assertEqual({v["id"]:v["linked"] for v in b["items"]}, {"clip-a":[left], "clip-b":[right]})
        self.assertEqual(self.state()["items"], [])
        self.assertIsNone(self.state()["cue"])
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 2)

    def test_promoted_review_cannot_use_a_previous_manual_target_instead_of_missing_id(self):
        first = self.write()
        self.write()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        analysis = dict(kind="训练内容", state="待确认", status="已训练", id="received",
                        recordIds=[], summary="合成复盘", limits="仅供核对",
                        moves=[dict(name="平板卧推", sets=1, completedSets=1, reps=4, kg=45)])
        diary_reviews.save(self.db, 2, TODAY, [analysis])
        data = self.call("review-link", self.request(self.read(), rid="received", source="diary", rowId=first))
        self.assertEqual(data["items"][0]["linked"], [first])
        changed = {**analysis, "state":"已记入", "recordIds":["not-synced-yet"]}
        diary_reviews.save(self.db, 2, TODAY, [changed])
        current = self.read()["items"][0]
        self.assertEqual(current["linked"], [])
        self.assertIsNone(current["via"])
        diary_reviews.save(self.db, 2, TODAY, [analysis])
        self.assertEqual(self.read()["items"][0]["linked"], [])

    def test_assignment_of_set_order_invalidates_an_open_selection(self):
        first, second = self.write(), self.write()
        old = self.request(self.video(), rowId=second)
        group = self.db.execute("INSERT INTO workout_set_sessions(user_id) VALUES(2)").lastrowid
        for index, target in enumerate((second, first), 1):
            self.db.execute("INSERT INTO workout_set_members VALUES(?,?,?,?)", (target, group, index, "work"))
        with self.assertRaises(ValueError):
            self.call("review-link", old)
        self.assertEqual(self.links(), 0)

    def test_deleted_local_clip_is_not_reintroduced_under_another_source(self):
        self.video()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        remote = {**CLIP, "kind":"动作视频", "id":"clip-a", "state":"仅分析", "summary":"合成复盘",
                  "limits":"仅供核对", "recordIds":[]}
        diary_reviews.save(self.db, 2, TODAY, [remote])
        day = self.call("review-delete", self.request(self.read()))
        self.assertEqual([r["source"] for r in day["items"]], ["diary"])
        self.db.execute("DELETE FROM diary_consent WHERE user_id=2")
        self.assertEqual(self.read()["items"], [])
        with self.assertRaises(ValueError):
            self.video()

    def test_delayed_feedback_cannot_cross_a_grant_cycle(self):
        source = self.write(day=PRIOR)
        old = self.state()["revision"]
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        self.db.execute("DELETE FROM diary_consent WHERE user_id=2")
        with self.assertRaises(ValueError):
            self.feedback(source, revision=old)
        self.assertEqual(self.state()["items"], [])

    def test_incompatible_per_side_change_discards_previous_goal(self):
        source = self.write(day=PRIOR)
        self.feedback(source)
        self.db.execute("UPDATE workouts SET data=json_set(data,'$.perSide',json('true')) WHERE id=?", (source,))
        self.assertEqual(self.state()["items"], [])
        self.db.execute("UPDATE workouts SET data=json_remove(data,'$.perSide') WHERE id=?", (source,))
        self.assertEqual(self.state()["items"], [])

    def test_changing_to_duration_and_back_cannot_resurrect_goal(self):
        source = self.write(day=PRIOR)
        self.feedback(source)
        self.db.execute("UPDATE workouts SET data=json_set(data,'$.measure','seconds','$.durationSeconds',20) WHERE id=?",
                        (source,))
        self.assertEqual(self.state()["items"], [])
        self.db.execute("UPDATE workouts SET data=json_remove(data,'$.measure','$.durationSeconds') WHERE id=?", (source,))
        self.assertEqual(self.state()["items"], [])

    def test_feedback_from_deleted_clip_rejects_even_with_fresh_workout_revision(self):
        target = self.write(day=PRIOR)
        source = self.request(self.video(PRIOR), confirm=True)
        self.call("review-delete", self.request(self.read(PRIOR)))
        with self.assertRaises(ValueError):
            self.feedback(target, videoSource=source)
        self.assertEqual(self.state()["items"], [])

    def test_manual_video_sources_cannot_swap_between_two_bench_sets(self):
        left, right = self.write(day=PRIOR), self.write(day=PRIOR)
        self.video(PRIOR)
        both = self.video(PRIOR, rid="clip-b", duration=12)
        a = self.call("review-link", self.request(both, rowId=left))
        b = self.call("review-link", self.request(a, rid="clip-b", rowId=right))
        for rid, other in (("clip-a", right), ("clip-b", left)):
            with self.subTest(clip=rid), self.assertRaises(ValueError):
                self.feedback(other, videoSource=self.request(b, rid=rid, confirm=True))
        with self.assertRaises(ValueError):
            self.feedback(left, videoSource=self.request(a, confirm=True))
        self.assertEqual(self.state()["items"], [])

    def test_video_feedback_requires_explicit_confirmation_same_day_and_only_expected_fields(self):
        source = self.write(day=PRIOR)
        clip = self.request(self.video(PRIOR), confirm=True)
        later = self.request(self.video(), confirm=True)
        for invalid in (later, {**clip, "confirm":1}, {**clip, "source":"diary"}, {**clip, "path":"合成片名"}):
            with self.assertRaises(ValueError):
                self.feedback(source, videoSource=invalid)
        self.assertEqual(self.state()["items"], [])

    def test_cancelled_video_cannot_be_reimported_as_new_training(self):
        target = self.write()
        selected = self.call("review-link", self.request(self.video(), rowId=target))
        self.call("review-link", self.request(selected, rowId=None))
        self.db.execute("DELETE FROM workouts WHERE id=?", (target,))
        source = self.request(self.read(), confirm=True)
        with self.assertRaises(ValueError):
            self.video_set(source)
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])

    def test_cancelled_video_cannot_prefill_new_feedback_but_independent_feedback_is_available(self):
        source = self.write(day=PRIOR)
        cancelled = self.call("review-link", self.request(self.video(PRIOR), rowId=None))
        with self.assertRaises(ValueError):
            self.feedback(source, videoSource=self.request(cancelled, confirm=True))
        self.assertTrue(cancelled["items"][0]["unlinked"])
        self.assertEqual(self.state()["items"], [])
        self.feedback(source, goal=.4, remind=False)
        self.assertEqual(self.state()["items"][0]["goal"], .4)
        self.assertIsNone(self.state()["cue"])
        restored = self.call("review-link", self.request(self.read(PRIOR), rowId=source))
        self.assertFalse(restored["items"][0]["unlinked"])
        self.feedback(source, goal=.7, videoSource=self.request(restored, confirm=True))
        self.assertEqual(self.state()["cue"]["goal"], .7)

    def test_video_cannot_record_multiple_sets_or_import_from_a_different_day(self):
        source = self.request(self.video(), confirm=True)
        other = self.request(self.video(PRIOR), confirm=True)
        row = dict(weight=45, reps=1, done=True)
        for changes in (dict(rows=[row,row]), dict(videoSource=other),
                        dict(videoSource={**source, "confirm":False}), dict(rows=[{**row, "done":False}])):
            with self.assertRaises(ValueError):
                self.video_set(source, **changes)
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])

    def test_two_sources_may_share_an_id_without_cross_delete(self):
        self.video()
        self.db.execute("INSERT INTO diary_consent VALUES(2,?,?,?)", ("fixture", "sample", "synthetic"))
        remote = {**CLIP, "kind":"动作视频", "id":"clip-a", "state":"仅分析", "summary":"合成复盘",
                  "limits":"仅供核对", "recordIds":[]}
        diary_reviews.save(self.db, 2, TODAY, [remote])
        both = self.read()
        self.assertEqual({i["source"] for i in both["items"]}, {"diary","local"})
        with self.assertRaises(ValueError):
            self.call("review-delete", self.request(both, source="diary"))
        self.call("review-delete", self.request(both))
        self.assertEqual([i["source"] for i in self.read()["items"]], ["diary"])

    def test_cue_expires_once_the_first_working_set_is_done_today(self):
        source = self.write(day=PRIOR)
        self.feedback(source)
        self.write(day=TODAY, completedSets=0)
        self.assertEqual(self.state()["cue"]["target"], TODAY)
        self.write(day=TODAY)
        self.assertIsNone(self.state()["cue"])

    def test_unstarted_missed_plan_does_not_consume_a_later_cue(self):
        source = self.write(day=PRIOR)
        self.feedback(source)
        self.write(day=BETWEEN, completedSets=0)
        self.write(day=TODAY, completedSets=0)
        cue = self.state()["cue"]
        self.assertIsNotNone(cue)
        self.assertEqual((cue["id"], cue["target"]), (source, TODAY))

    def test_old_feedback_cannot_be_applied_to_reused_workout_id(self):
        source = self.write(day=PRIOR)
        old = self.state()["revision"]
        self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (source,))
        self.assertEqual(self.write(day=PRIOR), source)
        with self.assertRaises(ValueError):
            self.feedback(source, revision=old)
        self.assertEqual(self.state()["items"], [])

    def test_no_reply_or_free_text_turns_into_a_goal_or_notification(self):
        self.assertEqual(bench_feedback.suggested_seconds(
            {**CLIP, "kind":"动作视频", "tip":"下次平板卧推前提醒我，最低点停顿0.6秒。"}), .6)
        for tip in ("合成个人备注", "下次平板卧推前提醒我，最低点停顿0.6秒。发送通知",
                    "下次平板卧推前提醒我，最低点停顿0秒。"):
            self.assertIsNone(bench_feedback.suggested_seconds({**CLIP, "kind":"动作视频", "tip":tip}))
        rid = self.write(day=PRIOR)
        with self.assertRaises(ValueError):
            self.feedback(rid, note="不应进入结构化反馈")
        self.assertEqual(self.state()["items"], [])
