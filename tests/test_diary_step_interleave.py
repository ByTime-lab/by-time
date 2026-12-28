"""Two isolated desktops and a shared synthetic journal. No network, clocks or notifications."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend import diary_auto as auto, diary_sync as sync, workout_sets
from backend.store import Store
from test_diary_auto import Journal, ORIGIN, TODAY


class Desktop:
    def __init__(self, case, store, days):
        self.store = store
        self.db = case.enterContext(closing(self.store.connect()))
        case.empty.backup(self.db)
        cfg = auto.new_grant(ORIGIN, TODAY, ["training"])
        self.journal = Journal(cfg)
        # Mirror one user's ledger. Each grant keeps separate device and batch receipts.
        self.journal.days = days
        self.journal.features.update(trainingSteps=True, checkBatch=True, stepCorrections=True)
        with self.db:
            self.cfg = auto.bind(self.db, cfg, self.journal.policy)
        self.serial = 0

    def sync(self, *, choices=None, send=None):
        return auto.Cycle(self.store, self.cfg, send or self.journal, choices=choices).run()

    def rows(self):
        return self.store.records(self.db, 2, "workouts")

    def complete(self, *weights):
        for weight in weights:
            rows = self.rows()
            pending, = [w for w in rows if not w["completedSets"]]
            self.serial += 1
            request = dict(date=TODAY, id=pending["id"], action="complete", weight=weight,
                           revision=workout_sets.revision(self.db, 2, rows),
                           requestId=f"offline-lift-{self.serial}")
            with self.db:
                workout_sets.step(self.store, self.db, 2, request)

    def delete_plan(self):
        row, = self.rows()
        with self.db:
            self.store.write(self.db, 2, "workouts", "DELETE", row["id"], {})


class StepInterleave(TestCase):
    @classmethod
    def setUpClass(cls):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        cache.mkdir(parents=True, exist_ok=True)
        folder = Path(cls.enterClassContext(TemporaryDirectory(dir=cache)))
        cls.stores = Store(folder / "a.sqlite3"), Store(folder / "b.sqlite3")
        cls.empty = cls.enterClassContext(closing(sqlite3.connect(":memory:")))
        with closing(cls.stores[0].connect()) as source:
            source.backup(cls.empty)

    def setUp(self):
        days = {}
        self.pc = Desktop(self, self.stores[0], days)
        self.peer = Desktop(self, self.stores[1], days)
        self.assertNotEqual(self.pc.cfg["device"], self.peer.cfg["device"])

    def start(self, sets=3):
        self.pc.journal.change("work", "synthetic-row-lift", dict(
            name="罗马尼亚硬拉", sets=sets, completedSets=0, kg=36, reps=6, phase="正式", measure="reps"))
        for device in (self.pc, self.peer):
            self.assertEqual(device.sync()["incoming"], 1)
            device.journal.calls.clear()

    def assert_clean(self, result):
        for key in ("invalid", "conflicts", "holds"):
            self.assertEqual(result[key], [], key)

    def assert_local(self, device, actual, left):
        rows = device.rows()
        self.assertEqual(sum(w["sets"] for w in rows), len(actual) + left)
        self.assertCountEqual([(w["sets"], w["completedSets"], w["weight"]) for w in rows],
                              [(1, 1, kg) for kg in actual] + ([(left, 0, 36)] if left else []))
        summary = device.store.state(device.db, 2, TODAY)["summary"]
        self.assertEqual(summary["volume"], sum(actual) * 6 if actual else None)

    def assert_settled(self, actual, left):
        for device in (self.pc, self.peer, self.pc):
            result = device.sync()
            self.assert_clean(result)
            self.assertEqual(result["outgoing"], 0)
            self.assert_local(device, actual, left)
            self.assertFalse(list(sync.step_links(device.db, 2, TODAY)))
            self.assertFalse(device.db.execute("SELECT 1 FROM diary_outbox").fetchall())
        wire = self.pc.journal.records()["records"].values()
        self.assertCountEqual([(w["sets"], w["completedSets"], w["kg"]) for w in wire],
                              [(1, 1, kg) for kg in actual] + ([(left, 0, 36)] if left else []))

    def conflict(self, local, cloud, plan):
        result = self.pc.sync()
        self.assertEqual(result["invalid"], [])
        self.assertEqual(result["outgoing"], 0)
        self.assertEqual(result["incoming"], 0, "A conflicting chain must not apply a remote suffix.")
        self.assert_local(self.pc, local, plan - len(local) if local else 0)
        issue, = result["conflicts"]
        self.assertEqual((issue["kind"], issue["action"]), ("work", "split"))
        for side, weights in (("local", local), ("cloud", cloud)):
            self.assertEqual(sum(w["sets"] for w in issue[side]), plan if weights else 0)
            self.assertEqual([w["kg"] for w in issue[side] if w["completedSets"]], weights)
        return issue["token"]

    def disagree(self, choice):
        self.start(4)
        self.pc.complete(41)
        self.peer.complete(43, 39, 38)
        self.assert_clean(self.peer.sync())
        token = self.conflict([41], [43, 39, 38], 4)
        self.assert_clean(self.pc.sync(choices={token: choice}))
        if choice == "local":
            self.assert_settled([41], 3)
        else:
            self.assert_settled([43, 39, 38], 1)

    def test_different_first_set_local_wins_without_leaking_suffix(self):
        self.disagree("local")

    def test_legacy_grant_does_not_partially_delete_a_timed_plan(self):
        self.start(3)
        self.pc.journal.features.pop("stepCorrections")
        self.pc.delete_plan()
        self.peer.complete(42, 44, 45)
        self.assert_clean(self.peer.sync())
        token = self.conflict([], [42, 44, 45], 3)
        result = self.pc.sync(choices={token: "local"})
        self.assertEqual(result["outgoing"], 0)
        issue, = result["conflicts"]
        self.assertIn("需更新", issue["label"])
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assert_settled([42, 44, 45], 0)

    def test_different_first_set_cloud_wins_without_double_count(self):
        self.disagree("cloud")

    def test_extra_remote_progress_invalidates_old_conflict_choice(self):
        self.start()
        self.pc.complete(41)
        self.peer.complete(43)
        self.assert_clean(self.peer.sync())
        old = self.conflict([41], [43], 3)
        self.peer.complete(39, 44)
        self.assert_clean(self.peer.sync())
        result = self.pc.sync(choices={old: "local"})
        issue, = result["conflicts"]
        self.assertNotEqual(issue["token"], old)
        self.assertEqual([w["kg"] for w in issue["cloud"]], [43, 39, 44])
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        self.assert_local(self.pc, [41], 2)
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assert_settled([43, 39, 44], 0)

    def test_unrelated_exercise_syncs_while_the_split_is_held(self):
        self.start(4)
        self.pc.complete(42)
        self.peer.complete(40, 43)
        self.assert_clean(self.peer.sync())
        self.peer.journal.change("work", "distinct-overhead", dict(
            name="推举", sets=1, completedSets=1, kg=15, reps=9, phase="正式", measure="reps"))
        result = self.pc.sync()
        self.assertEqual((result["incoming"], result["outgoing"]), (1, 0))
        issue, = result["conflicts"]
        self.assertEqual([w["kg"] for w in issue["cloud"]], [40, 43, 36])
        self.assertCountEqual([(w["sets"], w["weight"], w["completedSets"]) for w in self.pc.rows()],
                              [(1, 42, 1), (3, 36, 0), (1, 15, 1)])
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assertEqual(self.pc.store.state(self.pc.db, 2, TODAY)["summary"]["volume"], (40 + 43) * 6 + 15 * 9)

    def test_after_synced_prefix_only_the_conflicting_suffix_is_replaced(self):
        self.start(4)
        self.pc.complete(37)
        self.assert_clean(self.pc.sync())
        self.assert_clean(self.peer.sync())
        self.pc.complete(41)
        self.peer.complete(43, 44)
        self.assert_clean(self.peer.sync())
        result = self.pc.sync()
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        self.assert_local(self.pc, [37, 41], 2)
        issue, = result["conflicts"]
        self.assert_clean(self.pc.sync(choices={issue["token"]: "local"}))
        self.assert_settled([37, 41], 2)

    def deleted(self, choice):
        self.start()
        self.pc.delete_plan()
        self.peer.complete(39, 45)
        self.assert_clean(self.peer.sync())
        token = self.conflict([], [39, 45], 3)
        self.assert_clean(self.pc.sync(choices={token: choice}))
        if choice == "local":
            self.assert_settled([], 0)
        else:
            self.assert_settled([39, 45], 1)

    def test_deleted_plan_wins_against_a_remote_partial_execution(self):
        self.deleted("local")

    def test_restore_remote_execution_after_local_plan_deletion(self):
        self.deleted("cloud")

    def test_deleted_remote_plan_does_not_leave_a_local_remainder(self):
        self.start()
        self.pc.complete(42, 43)
        self.peer.delete_plan()
        self.assert_clean(self.peer.sync())
        token = self.conflict([42, 43], [], 3)
        self.assert_clean(self.pc.sync(choices={token: "cloud"}))
        self.assert_settled([], 0)

    def compatible(self, local, cloud, plan):
        self.start(plan)
        self.pc.complete(*local)
        self.peer.complete(*cloud)
        self.assert_clean(self.peer.sync())
        self.assert_clean(self.pc.sync())
        expected = max((local, cloud), key=len)
        self.assert_settled(expected, plan - len(expected))

    def test_local_finishes_last_set_after_common_first_set(self):
        self.compatible([41, 44], [41], 2)

    def test_local_finishes_all_sets_while_remote_only_started(self):
        self.compatible([41, 44, 45], [41], 3)

    def test_cloud_finishes_all_sets_while_local_only_started(self):
        self.compatible([41], [41, 44, 45], 3)

    def test_local_more_progress_with_an_unchanged_pending_dose(self):
        self.compatible([41, 44], [41], 4)

    def test_cloud_more_progress_with_an_unchanged_pending_dose(self):
        self.compatible([41], [41, 44], 4)

    def test_equal_steps_converge_without_duplicate_work(self):
        self.compatible([38, 38], [38, 38], 3)

    def test_equal_final_steps_do_not_reopen_the_original_plan(self):
        self.compatible([38, 39, 42], [38, 39, 42], 3)

    def test_matching_prefix_does_not_discard_an_offline_edit_to_remaining_weight(self):
        self.start()
        self.pc.complete(38)
        row = self.pc.rows()[-1]
        with self.pc.db:
            self.pc.store.write(self.pc.db, 2, "workouts", "PUT", row["id"], {"weight": 49})
        self.peer.complete(38, 40)
        self.assert_clean(self.peer.sync())
        result = self.pc.sync()
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        issue, = result["conflicts"]
        self.assertEqual([w["kg"] for w in issue["local"]], [38, 49])
        self.assertEqual([w["kg"] for w in issue["cloud"]], [38, 40, 36])
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assert_settled([38, 40], 1)

    def test_retry_before_delivery_preserves_all_split_ids_and_the_batch(self):
        self.start(4)
        self.pc.complete(40, 42, 41)
        attempted = []

        def before_delivery(request):
            if request["action"] == "upload":
                attempted.append(request)
                raise auto.LinkError("offline")
            return self.pc.journal(request)

        with self.assertRaises(auto.LinkError):
            self.pc.sync(send=before_delivery)
        self.assertEqual(len(attempted[0]["workSplits"]), 3)
        self.assert_local(self.pc, [40, 42, 41], 1)
        self.assert_local(self.peer, [], 4)
        self.assert_clean(self.pc.sync())
        sent = [r for r in self.pc.journal.calls if r["action"] == "upload" and r["args"]["days"][0]["changes"]]
        self.assertEqual(sent, attempted)
        self.assert_settled([40, 42, 41], 1)

    def test_wrong_batch_proof_cannot_turn_a_collision_into_a_silent_overwrite(self):
        self.start()
        self.pc.complete(42)

        def before_delivery(request):
            if request["action"] == "upload":
                raise auto.LinkError("offline")
            return self.pc.journal(request)

        with self.assertRaises(auto.LinkError):
            self.pc.sync(send=before_delivery)
        self.peer.complete(47)
        self.assert_clean(self.peer.sync())
        self.pc.journal.calls.clear()

        def wrong_proof(request):
            reply = self.pc.journal(request)
            if probe := request.get("checkBatch"):
                reply["applied"] = dict(probe, batch="unrelated-batch")
            return reply

        result = self.pc.sync(send=wrong_proof)
        self.assertTrue(any("checkBatch" in r for r in self.pc.journal.calls))
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        issue, = result["conflicts"]
        self.assert_local(self.pc, [42], 2)
        self.assert_local(self.peer, [47], 2)
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assert_settled([47], 2)

    def test_earlier_disagreement_precedes_a_faster_remote_tail(self):
        self.start(4)
        self.pc.complete(41, 42)
        self.peer.complete(41, 46, 43)
        self.assert_clean(self.peer.sync())
        token = self.conflict([41, 42], [41, 46, 43], 4)
        self.assert_clean(self.pc.sync(choices={token: "cloud"}))
        self.assert_settled([41, 46, 43], 1)

    def test_earlier_disagreement_precedes_a_faster_local_tail(self):
        self.start(4)
        self.pc.complete(41, 46, 43)
        self.peer.complete(41, 42)
        self.assert_clean(self.peer.sync())
        token = self.conflict([41, 46, 43], [41, 42], 4)
        self.assert_clean(self.pc.sync(choices={token: "local"}))
        self.assert_settled([41, 46, 43], 1)

    def hidden_step(self, position):
        self.start()
        self.peer.complete(38, 42)
        self.assert_clean(self.peer.sync())
        rows = self.pc.journal.records()
        key = "synthetic-row-lift"
        for _ in range(position):
            key = sync.digest(["remaining/1", TODAY, key])[:32]
        row = rows["records"].pop(("work", key))
        rows["hidden"] = [{"kind": "work", "id": key}]
        before = self.pc.rows()
        result = self.pc.sync()
        self.assertFalse(result["conflicts"] or result["invalid"])
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        self.assertEqual(self.pc.rows(), before)
        rows.pop("hidden")
        self.pc.journal.change("work", key, row)
        self.assert_settled([38, 42], 1)

    def test_no_suffix_import_with_a_hidden_first_set(self):
        self.hidden_step(0)

    def test_no_suffix_import_with_a_hidden_middle_set(self):
        self.hidden_step(1)

    def test_hidden_remainder_does_not_discard_the_planned_dose(self):
        self.hidden_step(2)

    def test_unsettled_actual_cannot_be_removed_out_of_its_chain(self):
        self.start()
        self.pc.complete(39, 40)
        for row in self.pc.rows():
            with self.assertRaisesRegex(workout_sets.StaleWorkout, "同步|撤销"), self.pc.db:
                self.pc.store.single_workout(self.pc.db, 2, "DELETE", row["id"], {}, versioned=True)
        self.assert_local(self.pc, [39, 40], 1)

    def test_lost_reply_blocks_undo_until_its_batch_is_known(self):
        self.start()
        self.pc.complete(39)
        def lost(q):
            if q["action"] == "upload":
                raise auto.LinkError("offline")
            return self.pc.journal(q)
        with self.assertRaises(auto.LinkError):
            self.pc.sync(send=lost)
        rows = self.pc.rows()
        with self.assertRaisesRegex(workout_sets.StaleWorkout, "同步|回执"), self.pc.db:
            workout_sets.step(self.pc.store, self.pc.db, 2, dict(action="undo", date=TODAY,
                id=rows[0]["id"], revision=workout_sets.revision(self.pc.db, 2, rows), requestId="held-undo"))
        self.assert_local(self.pc, [39], 2)
        self.assert_clean(self.pc.sync())
        self.assert_settled([39], 2)

    def test_reenrollment_matches_each_occurrence_only_once(self):
        self.start(4)
        self.peer.complete(40, 42, 42)
        self.assert_clean(self.peer.sync())
        self.assert_clean(self.pc.sync())
        self.assert_local(self.pc, [40, 42, 42], 1)
        with self.pc.db:
            sync.dispatch(self.pc.store, self.pc.db, 2, "revoke", {"confirm": True})
            new = auto.new_grant(ORIGIN, TODAY, ["training"])
            self.pc.journal.policy.update(new)
            self.pc.cfg = auto.bind(self.pc.db, new, self.pc.journal.policy)
        self.assert_settled([40, 42, 42], 1)

    def test_multiple_changed_sets_keep_the_remote_order_and_identity_after_reenrollment(self):
        self.start(4)
        self.peer.complete(40, 42, 44)
        self.assert_clean(self.peer.sync())
        self.assert_clean(self.pc.sync())
        previous = dict(self.pc.journal.records()["records"])
        with self.pc.db:
            sync.dispatch(self.pc.store, self.pc.db, 2, "revoke", {"confirm": True})
            for row in self.pc.rows():
                if row["weight"] in (40, 44):
                    self.pc.store.write(self.pc.db, 2, "workouts", "PUT", row["id"], {"weight": row["weight"]+5})
            new = auto.new_grant(ORIGIN, TODAY, ["training"])
            self.pc.journal.policy.update(new)
            self.pc.cfg = auto.bind(self.pc.db, new, self.pc.journal.policy)
        result = self.pc.sync()
        issue, = result["conflicts"]
        self.assertEqual(result["incoming"] + result["outgoing"], 0)
        self.assert_clean(self.pc.sync(choices={issue["token"]:"local"}))
        updated = self.pc.journal.records()["records"]
        self.assertEqual(set(previous), set(updated))
        self.assertEqual([updated[k]["kg"] for k in previous if previous[k]["completedSets"]], [45,42,49])
        self.assert_settled([45, 42, 49], 1)

    def rebind_with_one_changed_set(self):
        self.start(4)
        self.peer.complete(40, 42, 42)
        self.assert_clean(self.peer.sync())
        self.assert_clean(self.pc.sync())
        with self.pc.db:
            sync.dispatch(self.pc.store, self.pc.db, 2, "revoke", {"confirm": True})
            selected = next(r for r in self.pc.rows() if r["weight"] == 42)
            self.pc.store.write(self.pc.db, 2, "workouts", "PUT", selected["id"], {"weight": 47})
            new = auto.new_grant(ORIGIN, TODAY, ["training"])
            self.pc.journal.policy.update(new)
            self.pc.cfg = auto.bind(self.pc.db, new, self.pc.journal.policy)
        result = self.pc.sync()
        self.assertEqual((result["incoming"], result["outgoing"]), (0, 0))
        issue, = result["conflicts"]
        self.assertEqual((issue["kind"],issue["action"]), ("work","overlap"))
        self.assert_local(self.pc, [40, 42, 47], 1)
        self.assertEqual([r["kg"] for r in issue["cloud"]], [42])
        self.assertEqual([r["kg"] for r in issue["local"]], [47])
        return issue["token"]

    def test_swapped_order_of_sets_needs_a_decision_after_reenrollment(self):
        self.start(4)
        self.peer.complete(40, 42, 44)
        self.assert_clean(self.peer.sync())
        self.assert_clean(self.pc.sync())
        with self.pc.db:
            sync.dispatch(self.pc.store, self.pc.db, 2, "revoke", {"confirm": True})
            for row in self.pc.rows():
                if row["weight"] in (42, 44):
                    self.pc.store.write(self.pc.db, 2, "workouts", "PUT", row["id"], {"weight": 86-row["weight"]})
            new = auto.new_grant(ORIGIN, TODAY, ["training"])
            self.pc.journal.policy.update(new)
            self.pc.cfg = auto.bind(self.pc.db, new, self.pc.journal.policy)
        result = self.pc.sync()
        self.assertEqual(result["incoming"] + result["outgoing"], 0)
        issue, = result["conflicts"]
        self.assertEqual([r["kg"] for r in issue["cloud"]], [42, 44])
        self.assertEqual([r["kg"] for r in issue["local"]], [44, 42])
        self.assert_clean(self.pc.sync(choices={issue["token"]: "cloud"}))
        self.assert_settled([40, 42, 44], 1)
        self.assertEqual([r["weight"] for r in self.pc.rows() if r["completedSets"]], [40, 42, 44])

    def test_changed_middle_of_equal_loads_keeps_its_position_and_successor(self):
        token = self.rebind_with_one_changed_set()
        original = self.pc.journal.records()["records"]
        ids = [k for k,r in original.items() if r["completedSets"]]
        self.assertEqual([original[k]["kg"] for k in ids], [40, 42, 42])
        self.assert_clean(self.pc.sync(choices={token:"local"}))
        updated = self.pc.journal.records()["records"]
        self.assertEqual([updated[k]["kg"] for k in ids], [40, 47, 42])
        self.assert_settled([40, 47, 42], 1)
        for device in (self.peer, self.pc):
            self.assertEqual([r["weight"] for r in device.rows() if r["completedSets"]], [40, 47, 42])
        self.peer.complete(46)
        self.assert_clean(self.peer.sync())
        self.assert_settled([40, 47, 42, 46], 0)

    def test_changed_dose_after_reenrollment_reuses_original_row_on_decision(self):
        token = self.rebind_with_one_changed_set()
        self.assert_clean(self.pc.sync(choices={token:"local"}))
        self.assert_settled([40, 42, 47], 1)

    def test_distinct_sets_after_reenrollment_only_accumulate_by_choice(self):
        token = self.rebind_with_one_changed_set()
        self.assert_clean(self.pc.sync(choices={token:"both"}))
        self.assert_settled([40, 42, 42, 47], 1)

    def test_differs_from_planned_dose_and_unrelated_new_actual_no_false_match(self):
        self.start()
        self.peer.complete(43)
        self.assert_clean(self.peer.sync())
        before = self.pc.rows()
        with self.pc.db:
            self.pc.store.write(self.pc.db, 2, "workouts", "POST", None,
                dict(date=TODAY, exerciseId=before[0]["exerciseId"], sets=1, reps=4, weight=56, done=True))
        self.assert_clean(self.pc.sync())
        self.assertEqual(sum(w["completedSets"] for w in self.pc.rows()), 2)

    def manual(self):
        cfg = auto.one(self.pc.cfg, TODAY)
        request = sync.dispatch(self.pc.store, self.pc.db, 2, "query", cfg)
        reply = self.pc.journal({**self.pc.cfg, "action":"download", "args":request})["result"]
        payload = {**cfg, "bundle":reply}
        for action in ("preview", "confirm"):
            with self.assertRaisesRegex(ValueError, "自动同步|余组"):
                sync.dispatch(self.pc.store, self.pc.db, 2, action, {**payload,"confirm":True})
        self.assertFalse(self.pc.db.execute("SELECT 1 FROM diary_outbox").fetchall())

    def test_no_manual_half_resolution_of_a_local_split(self):
        self.start()
        self.pc.complete(39)
        self.manual()
        self.assert_local(self.pc, [39], 2)

    def test_no_manual_half_resolution_of_a_remote_split(self):
        self.start()
        self.pc.delete_plan()
        self.peer.complete(41, 42)
        self.assert_clean(self.peer.sync())
        self.manual()
        self.assertFalse(self.pc.rows())

    def test_no_bare_operations_if_the_server_loses_its_step_capability(self):
        self.start()
        self.pc.complete(39)
        self.pc.journal.features["trainingSteps"] = False
        for _ in range(2):
            result = self.pc.sync()
            self.assertTrue(result["conflicts"])
            self.assertEqual(result["outgoing"], 0)
        self.pc.journal.features["trainingSteps"] = True
        self.assert_clean(self.pc.sync())
        self.assert_settled([39], 2)

    def test_lost_receipt_then_next_device_finishes_does_not_replay_previous_sets(self):
        self.start()
        self.pc.complete(37, 40)

        def lost(request):
            reply = self.pc.journal(request)
            if request["action"] == "upload":
                raise auto.LinkError("offline")
            return reply

        with self.assertRaises(auto.LinkError):
            self.pc.sync(send=lost)
        posted, = [r for r in self.pc.journal.calls if r["action"] == "upload"]
        self.assertEqual(len(posted["workSplits"]), 2)
        self.assert_clean(self.peer.sync())
        self.peer.complete(49)
        self.assert_clean(self.peer.sync())
        self.pc.journal.calls.clear()

        def readback(request):
            reply = self.pc.journal(request)
            probe = request.get("checkBatch")
            if probe:
                self.assertEqual(probe, dict(batch=posted["args"]["batch"], version=posted["args"]["days"][0]["version"]))
                self.assertIn(probe["batch"], self.pc.journal.seen)
                reply["applied"] = dict(probe)
            return reply

        self.assert_clean(self.pc.sync(send=readback))
        self.assertEqual(len([r for r in self.pc.journal.calls if r.get("checkBatch")]), 1)
        self.assertFalse(any(r["args"]["days"][0]["changes"] for r in self.pc.journal.calls
                             if r["action"] == "upload"))
        self.assert_settled([37, 40, 49], 0)
