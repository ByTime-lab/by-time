"""Mixed-agent privacy regression with only a disposable journal and an in-memory service."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from backend import diary_auto, diary_guard, diary_sync, meal_photo_review, workout_sets
from backend.store import Store
from test_diary_step_interleave import Desktop
import test_photo_plan_v3 as photo
import test_video_evidence as video


DAY = photo.TODAY
SCOPES = ["meals", "training", "reviews"]


class AgentGuards(TestCase):
    def setUp(self):
        self.day = photo.PhotoPlan()
        self.addCleanup(self.day.doCleanups)
        self.day.setUp()
        self.requests = []

    def transfer(self, request):
        self.requests.append(deepcopy(request))
        return self.day.transport(request)

    def restart(self):
        # Close the desktop connection too. Only confirmed local state survives.
        self.day.db.close()
        self.day.store = Store(self.day.store.path)
        self.day.db = self.enterContext(closing(self.day.store.connect()))

    def assert_private(self, *markers):
        # Do not put a request body or even a test marker in failure messages.
        self.assertFalse(any(marker in str(request) for request in self.requests for marker in markers),
                         "本机证据出现在待同步的请求里。")

    def test_local_evidence_and_one_meal_after_lost_ack_revoke_and_pair_again(self):
        day = self.day
        proposal = diary_auto.new_grant(photo.photo_tests.ORIGIN, DAY, SCOPES)
        service = day.site = photo.photo_tests.Site(proposal)
        service.features["photoMealTask"] = "explicit/1"
        with day.db:
            day.cfg = diary_auto.bind(day.db, proposal, service.policy)
        day.cycle(self.transfer)
        self.assertTrue(day.view()["canSync"])
        self.requests.clear()

        # A local-only plate note and a video bookmark coexist with an actual
        # meal. Broad access to meal records and reviews is not a release.
        note = deepcopy(day.data)
        note["name"] = "午餐"
        note["photoEstimate"]["dishes"][0] = photo.dish("仅供核对的合成菜", 90)
        note_preview = meal_photo_review.preview(day.store, day.db, 2, note)
        note.update(previewId=note_preview["previewId"], confirm=True, requestId=uuid4().hex,
                    journalVersion=diary_guard.journal_version(day.db, 2))
        clip_id = "local-bookmark"
        with day.db:
            note_id = meal_photo_review.keep(day.store, day.db, 2, note)["id"]
            diary_sync.dispatch(day.store, day.db, 2, "review-video",
                                dict(date=DAY, id=clip_id, clip=video.CLIP, evidence=video.DETAIL))
        self.assertEqual((day.status(), day.rows()), ("planned", []))
        self.assertEqual(day.cycle(self.transfer)["outgoing"], 0)
        self.assertEqual(service.sent, [])
        private = ("仅供核对的合成菜", note_id, note["requestId"], note["previewId"],
                   clip_id, video.PROOF, "本机视频")
        self.assert_private(*private)

        # The only authorized disclosure is this breakfast and its task.
        preview = day.view()
        packet = dict(day.packet(), syncPhotoMeal=True)
        saved = day.save(packet)
        self.assertEqual(day.save(packet)["id"], saved["id"])

        def lose_reply(request):
            reply = self.transfer(request)
            if request.get("args", {}).get("completeMenu"):
                raise diary_auto.LinkError("offline")
            return reply

        with self.assertRaises(diary_auto.LinkError):
            day.cycle(lose_reply)
        self.assertEqual(len(service.sent), 1)
        sent, = service.sent
        self.assertEqual(set(sent), {"operation", "confirm", "date", "id", "version",
                                     "meal", "totals", "completeMenu"})
        self.assertEqual(set(sent["meal"]), {"slot", "dishes"})
        self.assertEqual((sent["date"], sent["meal"]["slot"]), (DAY, "早餐"))
        self.assertIs(sent["completeMenu"], True)
        self.assertEqual(service.records()["records"]["menu", "breakfast"]["status"], "done")
        remote_version = service.records()["version"]
        private += (packet["requestId"], packet["planToken"], packet["previewId"])
        self.assert_private(*private)

        # Revoke before retry. The old cycle cannot even start a transfer.
        with day.db:
            diary_auto.disable(day.db)
        self.restart()
        self.requests.clear()
        with self.assertRaises(diary_auto.LinkError):
            day.cycle(self.transfer)
        with self.assertRaises(ValueError):
            day.save(packet)
        with self.assertRaises(ValueError), day.db:
            meal_photo_review.keep(day.store, day.db, 2, note)
        new = diary_auto.new_grant(photo.photo_tests.ORIGIN, DAY, SCOPES)
        account = service.policy["account"]
        different = ("a" if account != "a" * 64 else "b") * 64
        with self.assertRaises(ValueError), day.db:
            diary_auto.bind(day.db, new, dict(service.policy, account=different, device=new["device"]))
        self.assertEqual(self.requests, [])

        # Same owner, new device grant. Even though the prior receipt was lost,
        # reauthorization is not consent to replay the old disclosure.
        service.policy["device"] = new["device"]
        with day.db:
            day.cfg = diary_auto.bind(day.db, new, service.policy)
        for _ in range(2):
            self.assertEqual(day.cycle(self.transfer)["outgoing"], 0)
        self.assert_private(*private, packet["photoEstimate"]["dishes"][0]["name"])
        self.assertEqual((len(service.sent), len(service.saved)), (1, 1))
        self.assertEqual(service.records()["version"], remote_version)
        self.assertEqual((day.status(), len(day.rows())), ("done", 1))
        actual = day.store.state(day.db, 2, DAY)["summary"]["known"]
        self.assertEqual({k: actual[k] for k in preview["totals"]}, preview["totals"])
        local = diary_sync.dispatch(day.store, day.db, 2, "reviews", {"date": DAY})
        self.assertEqual({r["id"] for r in local["items"] if r["source"] == "local"}, {note_id, clip_id})


class AttemptDowngrade(TestCase):
    """A legacy writer cannot distinguish intentional erasure from an omitted field."""
    def shared_set(self, **fields):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.empty = self.enterContext(closing(Store(root / "fixture.sqlite3").connect()))
        self.shared = {}
        self.pc = Desktop(self, Store(root / "training.sqlite3"), self.shared)
        self.pc.journal.features["attemptDetails"] = "explicit/1"
        self.value = dict(name="坐姿划船", phase="正式", sets=1, reps=4, kg=40,
                          measure="reps", completedSets=1, **fields)
        self.key = ("work", "demo-lift")
        self.pc.journal.change(*self.key, self.value)
        self.assertEqual(self.pc.sync()["incoming"], 1)
        self.pc.journal.features.pop("attemptDetails")
        self.pc.journal.calls.clear()
        row, = self.pc.rows()
        for name, value in fields.items():
            self.assertEqual(row[name], value)
        return row

    def assert_deferred(self):
        before = self.pc.rows()
        remote = deepcopy(self.shared[DAY]["records"])
        for _ in range(2):
            report = self.pc.sync()
            self.assertEqual((report["incoming"], report["outgoing"]), (0, 0))
            self.assertEqual(report["holds"], [DAY])
            self.assertEqual(report["waitAttempts"], [DAY])
            self.assertEqual(before, self.pc.rows())
            self.assertEqual(self.shared[DAY]["records"], remote)
        self.assertFalse(any(c["action"] == "upload" for c in self.pc.journal.calls))

    def test_older_projection_may_not_erase_local_set_details(self):
        self.shared_set(side="right", failedReps=1)
        old = {k: v for k, v in self.value.items() if k not in {"side", "failedReps"}}
        self.pc.journal.change(*self.key, old)
        self.assert_deferred()

    def test_older_projection_may_not_drop_a_local_unilateral_set(self):
        self.shared_set(side="left")
        self.pc.journal.change(*self.key, None)
        self.assert_deferred()

    def test_local_delete_waits_for_remote_support_before_removing_attempt(self):
        row = self.shared_set(failedReps=1)
        with self.pc.db:
            self.pc.store.write(self.pc.db, 2, "workouts", "DELETE", row["id"], {})
        self.assertEqual(self.pc.rows(), [])
        self.assert_deferred()

    def test_local_correction_waits_for_remote_support_before_clearing_attempt(self):
        row = self.shared_set(failedReps=1)
        with self.pc.db:
            cmd = dict(id=row["id"], date=DAY, requestId="example-correction", action="correct", reps=4,
                       failedReps=0, revision=workout_sets.revision(self.pc.db, 2, self.pc.rows()))
            workout_sets.step(self.pc.store, self.pc.db, 2, cmd)
        self.assertNotIn("failedReps", self.pc.rows()[0])
        self.assert_deferred()
