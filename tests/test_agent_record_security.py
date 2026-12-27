"""Write-boundary regressions against a synthetic store, without sockets."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend import diary_guard, workout_sets
from backend.store import Store, can_move_workout
from server import Handler

DAY = "2024-07-19"
LATER = "2024-07-20"
FUTURE = (date.today() + timedelta(days=3)).isoformat()
ROW = dict(exerciseId=4, sets=2, reps=7, weight=31)
TIMING = dict(source="video", segments=[dict(descent=2.1, hold=0, ascent=1.4)])
VIDEO = dict(confirm=True, date=DAY, exerciseId=1, reps=1, weight=37,
             requestId="squat-test", videoTiming=TIMING)
IMPORT = dict(confirm=True, date=DAY, kind="actual", rows=[dict(ROW, completedSets=1)],
              requestId="import-test")
PLAN = dict(confirm=True, workouts=[dict(ROW, date=DAY)])


class TrainingWrites(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        root = self.enterContext(TemporaryDirectory(dir=tmp))
        self.store = Store(Path(root) / "isolated.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))

    def call(self, method, path, data, status=200, uid=2):
        handler = Handler.__new__(Handler)
        handler.headers = {"Host": "localhost"}
        handler.command = method
        mode = "personal" if uid == 2 else "demo"
        handler.path = f"/api/{path}?mode={mode}&date={DAY}"
        handler.store = self.store
        handler.data = lambda *args: dict(data)
        reply = []
        handler.json_out = lambda code, body, *args: reply.append((code, body))
        handler.run()
        self.assertEqual([item[0] for item in reply], [status], (path, reply[0][1].get("error")))
        return reply[0][1]

    def rows(self, uid=2):
        return self.store.records(self.db, uid, "workouts")

    def guard(self, uid=2):
        return dict(journalVersion=diary_guard.journal_version(self.db, uid),
                    workoutRevision=workout_sets.revision(self.db, uid, self.rows(uid)))

    def add(self, **changes):
        payload = {**ROW, "date": DAY, **changes, **self.guard()}
        return self.call("POST", "workouts", payload)["id"]

    def test_form_requires_both_versions_and_the_selected_profile(self):
        state = self.call("GET", "state", {})
        guard = self.guard()
        self.assertEqual(guard, {k: state[k] for k in guard})
        for bad in (self.guard(1), {"journalVersion": guard["journalVersion"]},
                    {"workoutRevision": guard["workoutRevision"]}, dict(guard, workoutRevision=None)):
            self.call("POST", "workouts", dict(ROW, date=DAY, **bad), 409)
        ident = self.add()
        self.call("PUT", f"workouts/{ident}", dict(guard, done=True), 409)
        self.call("DELETE", f"workouts/{ident}", self.guard(1), 404, uid=1)
        self.assertEqual(self.rows()[0]["completedSets"], 0)

    def test_regrant_and_disconnect_expire_all_write_routes_even_after_restart(self):
        ident = self.add()
        with self.db:
            self.db.execute("INSERT INTO diary_consent VALUES (2,'local','synthetic','grant')")
        routes = [("POST", "workouts", dict(ROW, date=DAY)),
                  ("PUT", f"workouts/{ident}", {"done": True}),
                  ("DELETE", f"workouts/{ident}", {}),
                  ("POST", "plan/apply", PLAN), ("POST", "training-video/confirm", VIDEO),
                  ("POST", "workout-import/apply", IMPORT)]
        for statement in ("UPDATE diary_consent SET account='other' WHERE user_id=2",
                          "DELETE FROM diary_consent WHERE user_id=2"):
            old = self.guard()
            with self.db:
                self.db.execute(statement)
            self.store = Store(self.store.path)
            for method, path, data in routes:
                with self.subTest(path=path, method=method):
                    self.call(method, path, {**data, **old}, 409)
                    self.call(method, path, data, 409)
        self.assertEqual([r["completedSets"] for r in self.rows()], [0])
        self.call("PUT", f"workouts/{ident}", dict(self.guard(), done=True))

    def test_legacy_progress_and_delete_cannot_target_a_reused_id(self):
        payload = dict(ROW, date=DAY, done=False)
        ident = self.call("POST", "workouts", payload)["id"]
        path = f"workouts/{ident}"
        self.call("PUT", path, {"done": True})
        old = self.guard()
        self.call("DELETE", path, {})
        self.assertEqual(self.call("POST", "workouts", payload)["id"], ident)
        for versions in ({}, old):
            self.call("PUT", path, dict(versions, done=True), 409)
            self.call("DELETE", path, versions, 409)
        self.assertFalse(self.rows()[0]["done"])
        self.call("DELETE", path, self.guard())
        self.assertEqual(self.rows(), [])

    def test_deletion_outside_the_editor_retires_unknown_caller_ids(self):
        payload = dict(ROW, date=DAY)
        ident = self.call("POST", "workouts", payload)["id"]
        old = self.guard()
        with self.db:
            self.db.execute("DELETE FROM workouts WHERE user_id=2 AND id=?", (ident,))
        self.store = Store(self.store.path)
        self.assertEqual(self.call("POST", "workouts", payload)["id"], ident)
        self.call("PUT", f"workouts/{ident}", dict(done=True), 409)
        self.call("DELETE", f"workouts/{ident}", old, 409)
        self.assertFalse(self.rows()[0]["done"])

    def test_no_downgrade_after_versioned_edits_or_a_different_client(self):
        for modern in (True, False):
            path = "workouts/" + str(self.call("POST", "workouts", dict(ROW, date=DAY))["id"])
            if modern:
                self.call("PUT", path, dict(self.guard(), weight=42))
            else:
                with self.db:
                    self.store.write(self.db, 2, "workouts", "PUT", self.rows()[-1]["id"], dict(weight=42))
            self.call("PUT", path, dict(done=True), 409)
            self.call("DELETE", path, {}, 409)
        self.assertTrue(all(not r["completedSets"] for r in self.rows()))

    def test_ordinary_edit_preserves_identity_and_rejects_contradictory_progress(self):
        path = f"workouts/{self.add()}"
        self.call("PUT", path, dict(self.guard(), weight=42, completedSets=1, date=LATER))
        self.assertEqual(self.rows()[0]["weight"], 42)
        self.assertEqual(self.rows()[0]["date"], LATER)
        for change in (dict(user_id=1), dict(exerciseId=1), dict(source="video"), dict(id=1),
                       dict(done=True, completedSets=0), dict(done=False, completedSets=2),
                       dict(sets=1, completedSets=0, failed=True, done=True)):
            self.call("PUT", path, {**change, **self.guard()}, 400)
        self.assertEqual(self.rows()[0]["completedSets"], 1)

    def test_old_link_or_pending_sync_cannot_be_displaced_across_days(self):
        ident = self.add()
        with self.db:
            self.db.execute("INSERT INTO diary_identity VALUES (2,'work',?,'fixture')", (str(ident),))
        path = f"workouts/{ident}"
        self.call("PUT", path, dict(self.guard(), date=LATER), 409)
        self.assertFalse(can_move_workout(self.db, 2, DAY, LATER))
        self.assertTrue(can_move_workout(self.db, 1, DAY, LATER))
        second = self.add(exerciseId=5)
        self.assertTrue(can_move_workout(self.db, 2, DAY, LATER, second))
        self.call("PUT", f"workouts/{second}", dict(self.guard(), date=LATER))
        self.call("PUT", path, dict(self.guard(), weight=43))
        with self.db:
            self.db.execute("DELETE FROM diary_identity WHERE user_id=2")
            self.db.execute("INSERT INTO diary_outbox VALUES(2,'batch',?,'{}')", (LATER,))
        self.call("PUT", path, dict(self.guard(), date=LATER), 409)
        self.assertEqual(self.rows()[0]["date"], DAY)

    def test_set_editor_cannot_bypass_cross_day_checks(self):
        ident = self.add()
        draft = workout_sets.preview(self.store, self.db, 2, LATER, 4, "record", ident)
        payload = dict(date=LATER, exerciseId=4, kind="record", editId=ident, rows=draft["rows"],
                       revision=draft["revision"], requestId="check-stage")
        with self.db:
            self.db.execute("INSERT INTO diary_identity VALUES (2,'work',?,'fixture')", (str(ident),))
        rebuilt = [{k: v for k, v in row.items() if k != "id"} for row in draft["rows"]]
        for proposed in (payload, dict(payload, rows=rebuilt)):
            with self.subTest(original_ids=proposed is payload):
                with self.assertRaises(workout_sets.StaleWorkout), self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    workout_sets.save(self.store, self.db, 2, proposed)
        self.assertEqual([w["date"] for w in self.rows()], [DAY])
        self.assertEqual(self.db.execute("SELECT count(*) FROM workout_set_sessions").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM diary_identity WHERE user_id=2").fetchone()[0], 1)

    def test_plans_cannot_embed_actuals_and_targets_roll_back(self):
        with self.db:
            self.store.write(self.db,2,"profile","PUT",None,dict(
                height=172,age=33,sex="女",weight=63,goals=["提升力量"],trainingDays=3,energyTarget=2160))
        before = self.store.read_profile(self.db, 2)["energyTarget"]
        draft_plan = self.call("GET","plan",{})
        self.assertIsNotNone(draft_plan["energyTarget"])
        self.assertNotEqual(before,draft_plan["energyTarget"])
        for fields in (dict(failed=True), dict(done=True), dict(completedSets=1),
                       dict(fatigue=8), dict(videoTiming=TIMING), dict(source="analysis")):
            draft = [dict(ROW, date=DAY), dict(ROW, date=LATER, **fields)]
            self.call("POST", "plan/apply", dict(self.guard(), confirm=True,
                      workouts=draft, energyTarget=draft_plan["energyTarget"], planRevision=draft_plan["planRevision"]), 400)
        self.assertEqual(self.rows(), [])
        self.assertEqual(before, self.store.read_profile(self.db, 2)["energyTarget"])
        self.call("POST", "plan/apply", dict(PLAN, planRevision=draft_plan["planRevision"], **self.guard()))
        self.assertEqual(self.rows()[0]["completedSets"], 0)

    def test_no_stale_profile_or_energy_after_target_change_restore_or_other_user(self):
        plan = self.call("GET", "plan", {}, uid=1)
        before = plan["currentEnergy"]
        post = dict(self.guard(1),confirm=True,energyTarget=plan["energyTarget"],
                    planRevision=plan["planRevision"])
        edit = dict(profileRevision=plan["profileRevision"],energyTarget=before+35)
        self.call("PUT","profile",edit,409)
        self.call("PUT","profile",dict(edit,profileRevision=None),409,uid=1)
        self.call("POST","plan/apply",dict(post,energyTarget=post["energyTarget"]+40),400,uid=1)
        self.call("PUT","profile",edit,uid=1)
        self.call("POST","plan/apply",post,409,uid=1)
        self.assertEqual(self.store.read_profile(self.db,1)["energyTarget"],before+35)
        with self.db:
            self.store.write(self.db,1,"profile","PUT",None,{"energyTarget":before})
        self.store=Store(self.store.path)
        self.call("PUT","profile",edit,409,uid=1)
        self.call("POST","plan/apply",post,409,uid=1)
        self.call("PUT","training-planner",dict(profileRevision=plan["profileRevision"]),409,uid=1)
        fresh=self.call("GET","plan",{},uid=1)
        self.assertEqual(fresh["currentEnergy"],before)
        self.call("POST","plan/apply",dict(post,planRevision=fresh["planRevision"]),uid=1)
        self.assertEqual(self.store.read_profile(self.db,1)["energyTarget"],plan["energyTarget"])
        self.call("POST","plan/apply",dict(post,planRevision=fresh["planRevision"]),409,uid=1)

    def test_recovery_grant_and_new_day_invalidate_only_relevant_forms(self):
        from unittest.mock import patch
        from backend import diary_records
        start=self.call("GET","plan",{})
        post=dict(PLAN,planRevision=start["planRevision"],**self.guard())
        with self.db:
            self.store.write(self.db,2,"metrics","POST",None,dict(sleep=6,date=DAY))
        self.call("POST","plan/apply",post,409)
        refreshed = self.call("GET","plan",{})
        self.assertEqual(start["profileRevision"],refreshed["profileRevision"])
        self.assertNotEqual(start["planRevision"],refreshed["planRevision"])
        tomorrow=date.today()+timedelta(days=1)
        with patch("datetime.date") as clock:
            clock.today.return_value=tomorrow
            self.assertNotEqual(start["profileRevision"],diary_guard.profile_revision(self.db,2))
        with self.db:
            diary_records.apply_targets(self.store,self.db,2,date.today().isoformat(),{"protein":97})
        edit=dict(profileRevision=start["profileRevision"],energyTarget=2100)
        self.call("PUT","profile",edit,409)
        edit["profileRevision"]=self.call("GET","state",{})["profileRevision"]
        with self.db:
            self.db.execute("INSERT INTO diary_consent VALUES (2,'local','synthetic','grant')")
        self.call("PUT","profile",edit,409)
        self.assertFalse(self.rows())

    def test_real_preview_payloads_and_declared_estimates(self):
        plan = self.call("GET", "plan", {}, uid=1)
        self.assertTrue(plan["workouts"])
        self.call("POST", "plan/apply", dict(self.guard(1), confirm=True, planRevision=plan["planRevision"], workouts=plan["workouts"]), uid=1)
        draft = dict(ROW, date=DAY, reason="未指定负重", weight=0)
        self.call("POST", "plan/apply", dict(self.guard(), confirm=True, planRevision=self.call("GET","plan",{})["planRevision"], workouts=[draft]))
        self.assertTrue(self.rows()[0]["weightUnknown"])
        for kind in ("plan", "actual"):
            preview = self.call("POST", "workout-import/preview",
                                dict(kind=kind, text="杠铃卧推 31公斤 2×7 主观强度6"))
            self.assertTrue(preview["rows"])
            self.call("POST", "workout-import/apply", dict(self.guard(), confirm=True, date=LATER,
                      kind=kind, rows=preview["rows"], requestId="import-row-"+kind))
            self.assertEqual(sum(w["completedSets"] for w in self.rows()), 2 if kind=="actual" else 0)

    def test_reject_misplaced_input_and_never_echo_it(self):
        value = "sensitive-placeholder"
        for route, payload in (("training-video/confirm", dict(VIDEO, path=value)),
                               ("training-video/confirm", dict(VIDEO, videoTiming=dict(TIMING, file=value))),
                               ("workout-import/apply", dict(IMPORT, text=value)),
                               ("workout-import/apply", dict(IMPORT, rows=[dict(ROW, source=value)])),
                               ("workouts", dict(ROW, user=value))):
            result = self.call("POST", route, dict(payload, **self.guard()), 400)
            self.assertNotIn(value, result["error"])
        self.assertEqual(self.rows(), [])

    def test_future_plans_allowed_actual_and_failed_attempts_rejected(self):
        for flags in (dict(done=True), dict(completedSets=1), dict(failed=True)):
            self.call("POST", "workouts", dict(ROW, date=FUTURE, **flags), 400)
        path = f"workouts/{self.add(date=FUTURE)}"
        self.call("PUT", path, dict(self.guard(), done=True), 400)
        self.call("PUT", path, dict(self.guard(), date=DAY, done=True))
        self.assertTrue(self.rows()[0]["done"])

    def test_group_and_timing_sources_require_the_matching_editor(self):
        batch = dict(IMPORT, individualSets=True, **self.guard())
        ident = self.call("POST", "workout-import/apply", batch)["ids"][0]
        self.call("PUT", f"workouts/{ident}", dict(self.guard(), sets=3), 409)
        self.call("PUT", f"workouts/{ident}", dict(self.guard(), done=False))
        self.assertTrue(self.rows()[0].get("setGroup"))
        row = dict(date=DAY, exerciseId=1, sets=1, reps=1, done=True, videoTiming=TIMING)
        self.call("POST", "workouts", row, 400)
        manual = dict(row, videoTiming=dict(TIMING, source="manual"))
        ident = self.call("POST", "workouts", manual)["id"]
        self.call("PUT", f"workouts/{ident}", dict(self.guard(), reps=4), 409)
        self.call("DELETE", f"workouts/{ident}", {}, 409)
        self.call("DELETE", f"workouts/{ident}", self.guard())

    def test_receipts_only_replay_the_signed_rows_with_the_same_authority(self):
        for route, data, flag in (("training-video/confirm", VIDEO, "repeated"),
                                  ("workout-import/apply", IMPORT, "alreadyImported")):
            payload = dict(data, **self.guard())
            ids = self.call("POST", route, payload)["ids"]
            self.call("POST", route, dict(payload, requestId="other-id"), 409)
            replay = self.call("POST", route, payload)
            self.assertTrue(replay[flag])
            self.assertEqual(replay["ids"], ids)
            self.call("DELETE", f"workouts/{ids[0]}", self.guard())
            self.call("POST", route, payload, 409)
            self.assertEqual(self.rows(), [])
