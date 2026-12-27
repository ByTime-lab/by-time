from contextlib import closing
from datetime import date, timedelta
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from backend import workout_sets
from backend.store import Missing, Store
from server import Handler


def row(weight, **fields):
    return dict(weight=weight, measure="reps", reps=5, done=True, **fields)


class WorkoutSetTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.store = Store(Path(directory) / "test.sqlite3")
        self.db = self.store.connect()
        self.addCleanup(self.db.close)
        self.today = date.today().isoformat()
        self.yesterday = (date.today() - timedelta(days=1)).isoformat()

    def preview(self, day=None, exercise=1, kind="record", edit=None):
        return workout_sets.preview(self.store, self.db, 2, day or self.today, exercise, kind, edit)

    def payload(self, snapshot, rows, edit=None, request_id=None, kind="record"):
        return dict(date=snapshot["date"], exerciseId=snapshot["exerciseId"], kind=kind,
                    revision=snapshot["revision"], editId=edit, requestId=request_id, rows=rows)

    def store_rows(self, payload):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return workout_sets.save(self.store, self.db, 2, payload)

    def legacy(self, **fields):
        with self.db:
            return self.store.write(self.db, 2, "workouts", "POST", None,
                                    dict(dict(date=self.today, exerciseId=1, sets=3, reps=6, weight=80), **fields))["id"]

    def perform(self, data):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            return workout_sets.step(self.store, self.db, 2, data)

    def operation(self, ident, action, key, **fields):
        rev = workout_sets.revision(self.db, 2, self.store.records(self.db, 2, 'workouts'))
        return dict(id=ident, date=self.today, action=action, requestId='operation'+key, revision=rev, **fields)

    def test_one_set_at_a_time_stale_tabs_retry_and_bounds(self):
        ident = self.legacy()
        first = self.operation(ident, 'complete', '1')
        self.assertFalse(self.perform(first)['alreadySaved'])
        self.assertTrue(self.perform(first)['alreadySaved'])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.perform(dict(first,requestId='another-key'))
        self.assertEqual(self.store.records(self.db,2,'workouts')[0]['completedSets'],1)
        for key in ['2','3']:
            self.perform(self.operation(ident, 'complete', key))
        with self.assertRaises(ValueError):
            self.perform(self.operation(ident, 'complete', '4'))
        self.perform(self.operation(ident,'undo','5'))
        self.assertEqual(self.store.records(self.db,2,'workouts')[0]['completedSets'],2)

    def test_change_only_current_set_and_replace_only_remaining(self):
        ident = self.legacy(completedSets=1)
        second = self.perform(self.operation(ident, 'complete', '1', weight=75, reps=5))['id']
        rows = self.store.records(self.db,2,'workouts')
        self.assertEqual([(w['weight'],w['completedSets']) for w in rows],[(80,1),(75,1),(80,0)])
        self.perform(self.operation(second,'undo','2'))
        self.perform(self.operation(second,'replace','3',exerciseId=2))
        rows = self.store.records(self.db,2,'workouts')
        self.assertEqual([(w['exerciseId'],w['weight']) for w in rows],[(1,80),(2,0),(2,0)])
        self.assertEqual(rows[1]['setGroup'], rows[2]['setGroup'])
        self.assertNotEqual(rows[0]['setGroup'], rows[1]['setGroup'])
        self.perform(self.operation(second,'complete','4'))
        self.assertEqual([w['completedSets'] for w in self.store.records(self.db,2,'workouts')],[1,1,0])

    def test_repeated_working_load_establishes_only_a_lighter_ascending_lead_in(self):
        self.assertEqual(workout_sets.classify([row(w) for w in (20, 60, 100, 100, 80)]),
                         ["warmup", "warmup", "work", "work", "work"])
        self.assertEqual(workout_sets.classify([row(w) for w in (0, 0, 0)]), ["work"] * 3)
        self.assertEqual(workout_sets.classify([row(w) for w in (20, 60, 100)]), ["work"] * 3)
        self.assertEqual(workout_sets.classify([row(20, phaseOverride="work"), row(80), row(80)]), ["work"] * 3)
        self.assertEqual(workout_sets.classify([{"measure": "activity", "phaseOverride": "mobility"}]), ["mobility"])

    def test_prefers_current_plan_and_fills_its_missing_warmups_from_previous_completed_session(self):
        previous = self.preview(self.yesterday)
        self.store_rows(self.payload(previous, [row(w) for w in (20, 60, 100, 100)]))
        plan_id = self.legacy(weight=90, sets=2, done=False)
        self.legacy(exerciseId=2, weight=40, done=False)
        proposal = self.preview()
        self.assertEqual(proposal["source"], "plan")
        self.assertEqual([w["weight"] for w in proposal["rows"]], [20, 60, 90, 90])
        self.assertEqual([w["phase"] for w in proposal["rows"]], ["warmup", "warmup", "work", "work"])
        payload = self.payload(proposal, proposal["rows"], request_id="stable-test-request")
        ids = self.store_rows(payload)["ids"]
        self.assertEqual(ids[2], plan_id)
        self.assertEqual(self.store_rows(payload), {"ok": True, "ids": ids, "alreadySaved": True})
        saved = self.store.records(self.db, 2, "workouts", self.today, self.today)
        this_action = [w for w in saved if w["exerciseId"] == 1]
        self.assertEqual(len(this_action), 4)
        self.assertEqual(sorted(w["setIndex"] for w in this_action), [1, 2, 3, 4])
        self.assertEqual({w["sets"] for w in this_action}, {1})
        self.assertEqual(len({w["setGroup"] for w in this_action}), 1)
        self.assertEqual(sum(w["volume"] for w in this_action), 1080)
        self.assertEqual(len([w for w in saved if w["exerciseId"] == 2]), 1)

    def test_history_ignores_unfinished_or_later_records_and_retains_per_set_weights(self):
        previous = self.preview(self.yesterday)
        self.store_rows(self.payload(previous, [row(w) for w in (20, 60, 100, 100, 90)]))
        future = (date.today() + timedelta(days=1)).isoformat()
        planned = self.legacy(date=future, done=False, weight=120)
        proposal = self.preview()
        self.assertEqual(proposal["source"], "history")
        self.assertEqual(proposal["sourceDate"], self.yesterday)
        self.assertEqual([w["weight"] for w in proposal["rows"]], [20, 60, 100, 100, 90])
        self.assertTrue(all("id" not in w for w in proposal["rows"]))
        with self.assertRaisesRegex(ValueError, "未来"):
            self.legacy(date=future, done=True, weight=150)
        # Simulate an invalid record left by an older client. The current
        # writer must refuse it and the history reader must still ignore it.
        with self.db:
            self.db.execute("""UPDATE workouts SET data=json_set(data,'$.done',json('true'),
                '$.completedSets',3,'$.weight',150) WHERE id=? AND user_id=2""", (planned,))
        later_plan = (date.today() + timedelta(days=2)).isoformat()
        self.assertEqual(self.preview(day=later_plan, kind="plan")["sourceDate"], self.yesterday)

    def test_legacy_edit_keeps_original_identity_and_completed_status_per_set(self):
        old = self.legacy(completedSets=2, minutes=20)
        untouched = self.legacy(exerciseId=2)
        preview = self.preview(day=self.yesterday, edit=old)
        self.assertEqual(preview["source"], "record")
        self.assertEqual([w["done"] for w in preview["rows"]], [True, True, False])
        self.assertEqual(preview["rows"][0]["id"], old)
        ids = self.store_rows(self.payload(preview, preview["rows"], edit=old))["ids"]
        self.assertEqual(ids[0], old)
        updates = self.store.records(self.db, 2, "workouts", self.yesterday, self.yesterday)
        self.assertEqual(sum(w["completedSets"] for w in updates), 2)
        self.assertEqual(sum(w["minutes"] or 0 for w in updates), 20)
        self.assertTrue(all(w["date"] == self.yesterday for w in updates))
        self.assertEqual(self.store.records(self.db, 2, "workouts", self.today, self.today)[0]["id"], untouched)

    def test_stale_updates_and_rows_from_other_actions_cannot_overwrite_records(self):
        plan_id = self.legacy()
        proposal = self.preview()
        unrelated = self.legacy(exerciseId=2)
        foreign = [dict(proposal["rows"][0], id=unrelated)]
        with self.assertRaisesRegex(ValueError, "当前档案"):
            self.store_rows(self.payload(proposal, foreign))
        with self.db:
            self.store.write(self.db, 2, "workouts", "PUT", plan_id, {"weight": 92})
        with self.assertRaises(workout_sets.StaleWorkout):
            self.store_rows(self.payload(proposal, proposal["rows"]))
        self.assertEqual(len(self.store.records(self.db, 2, "workouts")), 2)
        with self.assertRaises(Missing):
            workout_sets.preview(self.store, self.db, 1, self.today, 1, "record", plan_id)

    def test_invalid_multi_set_request_never_writes_a_partial_exercise(self):
        preview = self.preview()
        malformed = [row(60), {"weight": 60, "measure": "seconds", "done": True}]
        with self.assertRaisesRegex(ValueError, "每组秒数"):
            self.store_rows(self.payload(preview, malformed))
        self.assertEqual(self.store.records(self.db, 2, "workouts"), [])

    def test_new_plan_is_pending_and_matches_actual_form_on_the_same_day(self):
        plan = self.preview(kind="plan")
        pending = [dict(w, done=False) for w in plan["rows"]]
        ids = self.store_rows(self.payload(plan, pending, kind="plan"))["ids"]
        actual = self.preview()
        self.assertEqual(actual["source"], "plan")
        self.assertEqual([w["id"] for w in actual["rows"]], ids)
        self.assertTrue(all(not w["done"] for w in self.store.records(self.db, 2, "workouts")))

    def test_http_accepts_a_full_editor_and_returns_conflict_for_stale_revisions(self):
        class QuietHandler(Handler):
            def log_message(self, *args):
                pass

        handler = partial(QuietHandler, store=self.store)
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        def call(method, path, body=None):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=4)) as connection:
                connection.request(method, "/api/workout-sets?mode=personal" + path, body=body,
                                   headers={"Content-Type": "application/json"})
                response = connection.getresponse()
                return response.status, json.loads(response.read())

        status, snapshot = call("GET", f"&exerciseId=1&date={self.today}")
        self.assertEqual(status, 200)
        rows = [row(60, notes="练" * 499, pain="测" * 239) for _ in range(100)]
        payload = self.payload(snapshot, rows, request_id="full-editor-request")
        large = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.assertGreater(len(large), 160_000)
        status, saved = call("POST", "", large)
        self.assertEqual(status, 200)
        self.assertEqual(len(saved["ids"]), 100)
        payload["requestId"] = "different-full-editor"
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.assertEqual(call("POST", "", body)[0], 409)
