"""The review must be a read-only, verifiable draft over a disposable personal diary."""
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend import diary_guard, diary_records, meal_changes, meal_photo_review as review
from backend.store import Store


TODAY = date.today().isoformat()


def dish(name, grams):
    return dict(name=name, grams=grams, per100=dict(kcal=132, protein=8, carbs=16, fat=4))


class PhotoConfirmation(unittest.TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory())) / "test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        self.data = dict(date=TODAY, name="晚餐", photoEstimate=dict(netGrams=375.01,
                         dishes=[dish("米饭", 130), dish("合成测试菜", 200)]))

    def check(self, data=None, uid=2):
        return review.preview(self.store, self.db, uid, data or self.data)

    def packet(self):
        return dict(deepcopy(self.data), previewId=self.check()["previewId"], syncPhotoMeal=False,
                    requestId=uuid4().hex, journalVersion=diary_guard.journal_version(self.db, 2))

    def confirm(self, packet):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, "POST", None, packet, photo=True)

    def ordinary(self, method, rec=None, **data):
        with self.db:
            return meal_changes.change(self.store, self.db, 2, method, rec, dict(requestId=uuid4().hex, **data))

    def records(self, decorate=False):
        rows = self.store.records(self.db, 2, "meals")
        if decorate:
            review.decorate(self.db, 2, rows)
        return rows

    def test_preview_rejects_other_profiles_media_unknown_fields_and_future(self):
        for uid in (1, True, 2.0, 3, None):
            with self.subTest(uid=uid), self.assertRaises(ValueError):
                self.check(uid=uid)
        for item in (dict(name="自定义"), dict(date=(date.today()+timedelta(days=1)).isoformat()),
                     dict(image="image"), dict(confirm=True), dict(syncPhotoMeal=True), dict(labelValues={})):
            with self.subTest(added=list(item)), self.assertRaises(ValueError):
                self.check(dict(self.data, **item))
        self.assertEqual(self.check(), self.check())
        self.assertEqual(self.records(), [])
        self.assertFalse(self.db.in_transaction)

    def test_recompute_before_save_rejects_changed_slot_weight_day_and_unauthorized_sync(self):
        for item in (dict(name="早餐"), dict(previewId="stale"), dict(journalVersion="stale"),
                     dict(syncPhotoMeal=True), dict(syncPhotoMeal=1), dict(photoParts=[]),
                     dict(photoEstimate=dict(self.data["photoEstimate"],netGrams=500))):
            with self.subTest(change=list(item)), self.assertRaises(ValueError):
                self.confirm(dict(self.packet(), **item))
        packet = self.packet()
        with self.assertRaises(ValueError):
            self.ordinary("POST", **{k:v for k,v in packet.items() if k!="requestId"})
        with self.db:
            self.db.execute("INSERT INTO meal_days VALUES(2,?)", (TODAY,))
        with self.assertRaises(meal_changes.StaleMeal):
            self.confirm(packet)
        self.assertFalse(self.records())
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_requests").fetchone())

    def test_mixed_dishes_remain_local_only_count_once_and_undo_restores_exact_quantities(self):
        view, packet = self.check(), self.packet()
        saved = self.confirm(packet)
        self.assertEqual(self.confirm(packet)["id"],saved["id"])
        row, = self.records(True)
        self.assertEqual(row["photoParts"],[{k:r[k] for k in ("name","grams","source","totals")}
                                              for r in view["dishes"]])
        self.assertNotIn("photoParts", self.records()[0])
        self.assertNotIn("photoParts", diary_records.meal_wire(row))
        self.assertNotIn("photoParts", self.store.state(self.db,2,TODAY)["meals"][0])
        self.assertEqual(row["labelValues"],view["totals"])
        self.assertEqual(self.store.state(self.db,2,TODAY)["summary"]["known"]["kcal"],view["totals"]["kcal"])
        changed = self.ordinary("PUT",row["id"],revision=row["revision"],
                                **dict(meal_changes._snapshot(row),name="午餐"))
        renamed, = self.records(True)
        self.assertEqual(renamed["photoParts"],row["photoParts"])
        self.assertEqual(renamed["revision"],changed["revision"])
        override = self.ordinary("PUT",renamed["id"],revision=renamed["revision"],
                                 **dict(meal_changes._snapshot(renamed),labelValues=dict(renamed["labelValues"],kcal=400)))
        self.assertNotIn("photoParts", self.records(True)[0])
        with self.assertRaises(meal_changes.StaleMeal):
            self.ordinary("UNDO",confirm=True,undo=dict(override["undo"],photoParts="[]"))
        self.ordinary("UNDO",confirm=True,undo=override["undo"])
        original, = self.records(True)
        self.assertEqual(original["photoParts"],row["photoParts"])
        removed = self.ordinary("DELETE",original["id"],revision=original["revision"])
        self.assertFalse(self.db.execute("SELECT 1 FROM meal_photo_parts").fetchone())
        self.assertFalse(self.records(True))
        self.ordinary("UNDO",confirm=True,undo=removed["undo"])
        restored, = self.records(True)
        self.assertEqual(restored["photoParts"],row["photoParts"])
        self.assertEqual(restored["totals"],row["totals"])

    def test_cloud_queue_failure_rolls_back_receipt_breakdown_and_calories(self):
        # A new file already has the separate demo profile. It must also be unchanged.
        tables = ("meal_requests","meals","meal_photo_parts","diary_photo_dispatch","diary_meal_labels")
        def counts():
            return {table:self.db.execute("SELECT count(*) FROM "+table).fetchone()[0] for table in tables}
        before = counts()
        with patch.object(review.diary_photo_dispatch,"unavailable_reason",return_value=None), patch.object(
                review.diary_photo_dispatch,"enqueue",side_effect=ValueError("已暂停")):
            packet = dict(self.packet(),syncPhotoMeal=True)
            with self.assertRaisesRegex(ValueError,"已暂停"):
                self.confirm(packet)
        self.assertEqual(counts(),before)
        self.assertFalse(self.records(True))

    def test_two_independent_previews_cannot_double_post_the_same_meal(self):
        first, duplicate = self.packet(), self.packet()
        self.confirm(first)
        with self.assertRaises(meal_changes.StaleMeal):
            self.confirm(duplicate)
        self.assertEqual(len(self.records(True)),1)
        self.assertTrue(self.check()["collision"])
