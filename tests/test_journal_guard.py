"""Local-only consent and legacy writer tests, with separate synthetic profiles."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend import diary_guard as guard, meal_changes as meals, meal_plans, metric_changes as metrics, store
from server import Handler


DAY, NEXT = "2024-06-04", "2024-06-05"
UID = 2


class JournalGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(TemporaryDirectory())
        cls.store = store.Store(Path(root) / "guard.sqlite3")
        cls.seed = cls.enterClassContext(closing(cls.store.connect()))

    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.seed.backup(self.db)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")

    def bind(self, uid=UID):
        self.db.execute("INSERT INTO diary_consent VALUES(?,?,?,?)",
                        (uid, "local", "first-profile", "first-grant"))
        self.db.execute("INSERT INTO diary_auto(user_id,device,first,scopes) VALUES(?,?,?,?)",
                        (uid, "sample-local", DAY, '["meals","recovery"]'))

    def version(self):
        return guard.journal_version(self.db, UID)

    def meal(self, method, rec, data, uid=UID):
        return meals.change(self.store, self.db, uid, method, rec, data)

    def metric(self, method, rec, data, uid=UID):
        return metrics.change(self.store, self.db, uid, method, rec, data)

    def old(self, method, rec, data, uid=UID):
        return metrics.legacy(self.store, self.db, uid, method, rec, data)

    def dish(self, **fields):
        return {**dict(date=DAY, name="午餐", items=[dict(foodId=1, grams=150)],
                       requestId="local-create", journalVersion=self.version()), **fields}

    def body(self):
        return dict(date=DAY, changes=dict(weight=63), requestId="metric-create",
                    journalVersion=self.version())

    def row(self):
        records = self.store.records(self.db, UID, "metrics")
        return metrics.decorate(self.db, UID, records)[0]

    def switch(self):
        self.db.execute("UPDATE diary_consent SET account='second-profile' WHERE user_id=?", (UID,))

    def test_local_forms_are_profile_specific_before_and_after_connect(self):
        meal, body = self.dish(), self.body()
        self.assertNotEqual(self.version(), guard.journal_version(self.db, 1))
        with self.assertRaises(meals.StaleMeal):
            self.meal("POST", None, meal, uid=1)
        with self.assertRaises(metrics.StaleMetric):
            self.metric("POST", None, body, uid=1)
        self.bind()
        for missing in (False, True):
            if missing:
                meal.pop("journalVersion")
                body.pop("journalVersion")
            with self.assertRaises(meals.StaleMeal):
                self.meal("POST", None, meal)
            with self.assertRaises(metrics.StaleMetric):
                self.metric("POST", None, body)
        self.assertFalse(self.store.records(self.db, UID, "metrics"))
        self.assertFalse(self.store.records(self.db, UID, "meals"))

    def test_unchanged_sync_and_other_profiles_do_not_invalidate_active_forms(self):
        self.bind()
        old = self.version()
        meal, body = self.dish(), self.body()
        self.db.execute("""UPDATE diary_auto SET revision=revision+1,generation=generation+1,
                            checked=?,device=device,first=first,scopes=scopes WHERE user_id=?""", (NEXT, UID))
        self.db.execute("UPDATE diary_consent SET account=account WHERE user_id=?", (UID,))
        self.bind(1)
        self.db.executescript(guard.SCHEMA)
        self.assertEqual(old, self.version())
        self.meal("POST", None, meal)
        self.metric("POST", None, body)
        self.assertTrue(self.meal("POST", None, meal)["replayed"])
        self.assertTrue(self.metric("POST", None, body)["repeated"])
        self.assertEqual(old, self.version())

    def test_grant_roundtrip_invalidates_retries_even_with_current_form_version(self):
        self.bind()
        meal, body = self.dish(), self.body()
        self.meal("POST", None, meal)
        self.metric("POST", None, body)
        self.switch()
        self.db.execute("UPDATE diary_consent SET account='first-profile' WHERE user_id=?", (UID,))
        self.assertNotEqual(self.version(), meal["journalVersion"])
        for marker in (meal["journalVersion"], self.version()):
            with self.assertRaises(meals.StaleMeal):
                self.meal("POST", None, dict(meal, journalVersion=marker))
            with self.assertRaises(metrics.StaleMetric):
                self.metric("POST", None, dict(body, journalVersion=marker))
            with self.assertRaises(meals.StaleMeal):
                meals.check_receipt(self.db, UID, dict(requestId=meal["requestId"], journalVersion=marker))
        self.assertEqual(len(self.store.records(self.db, UID, "meals")), 1)
        self.assertEqual(len(self.store.records(self.db, UID, "metrics")), 1)

    def test_revoked_grant_and_new_grant_block_old_edits_and_deletions(self):
        self.bind()
        meal = self.meal("POST", None, self.dish())
        self.metric("POST", None, self.body())
        row = self.row()
        version = self.version()
        edit = self.dish(requestId="meal-edit", revision=meal["revision"], name="晚餐")
        base = {k: row[k] for k in ("date", "metricIdentity", "metricVersion")}
        base["journalVersion"] = version
        self.db.execute("DELETE FROM diary_consent WHERE user_id=?", (UID,))
        for rebound in (False, True):
            if rebound:
                self.bind()
            self.assertNotEqual(version, self.version())
            with self.assertRaises(meals.StaleMeal):
                self.meal("PUT", meal["id"], edit)
            with self.assertRaises(meals.StaleMeal):
                self.meal("DELETE", meal["id"], dict(requestId="meal-delete", journalVersion=version,
                                                    revision=meal["revision"]))
            with self.assertRaises(metrics.StaleMetric):
                self.metric("PUT", row["id"], dict(base, changes={"weight": 60}, before={"weight": 63}))
            with self.assertRaises(metrics.StaleMetric):
                self.metric("DELETE", row["id"], base)
            with self.assertRaises(metrics.StaleMetric):
                self.old("POST", None, {"date": DAY, "sleep": 6})
        self.assertEqual(self.row()["weight"], 63)
        self.assertEqual(self.store.records(self.db, UID, "meals")[0]["name"], "午餐")

    def test_scope_edit_pauses_undo_and_date_moves_but_allows_local_daily_notes(self):
        self.bind()
        meal = self.meal("POST", None, self.dish())
        saved = self.meal("PUT", meal["id"], self.dish(revision=meal["revision"], requestId="meal-edit",
                                                        name="加餐"))
        self.metric("POST", None, self.body())
        row = self.row()
        stamp = self.version()
        snapshot = meals.snapshot(self.db, UID)
        day_revision = meals.day_revision(self.db, UID, DAY)
        self.db.execute("INSERT INTO diary_policy VALUES(?,?,?)", (UID, NEXT, '["training"]'))
        self.assertNotEqual(self.version(), stamp)
        self.assertNotEqual(snapshot, meals.snapshot(self.db, UID))
        self.assertNotEqual(day_revision, meals.day_revision(self.db, UID, DAY))
        undo = dict(requestId="meal-back", undo=saved["undo"], confirm=True)
        with self.assertRaises(meals.StaleMeal):
            self.meal("UNDO", None, dict(undo, journalVersion=self.version()))
        with self.assertRaises(meals.StaleMeal):
            self.meal("PUT", meal["id"], self.dish(requestId="meal-move", date=NEXT, revision=saved["revision"]))
        with self.assertRaises(metrics.StaleMetric):
            self.metric("PUT", row["id"], dict(date=DAY, metricIdentity=row["metricIdentity"],
                        metricVersion=row["metricVersion"], before=dict(date=DAY), changes=dict(date=NEXT),
                        journalVersion=self.version()))
        other = self.meal("PUT", meal["id"], self.dish(requestId="meal-this", revision=saved["revision"]))
        self.assertTrue(other["undoUnavailable"])
        self.db.execute("DELETE FROM diary_policy WHERE user_id=?", (UID,))
        with self.assertRaises(meals.StaleMeal):
            self.meal("UNDO", None, dict(undo, journalVersion=self.version()))
        self.meal("PUT", meal["id"], self.dish(requestId="meal-move", date=NEXT, revision=other["revision"]))
        self.assertEqual(self.store.records(self.db, UID, "meals")[0]["date"], NEXT)

    def test_aba_device_switch_cannot_restore_previously_deleted_food(self):
        self.bind()
        meal = self.meal("POST", None, self.dish())
        saved = self.meal("DELETE", meal["id"], dict(requestId="meal-drop", revision=meal["revision"],
                                                       journalVersion=self.version()))
        for device in ("other", "sample-local"):
            self.db.execute("UPDATE diary_auto SET device=? WHERE user_id=?", (device, UID))
        with self.assertRaises(meals.StaleMeal):
            self.meal("UNDO", None, dict(requestId="meal-back", journalVersion=self.version(),
                                         undo=saved["undo"], confirm=True))
        self.assertFalse(self.store.records(self.db, UID, "meals"))

    def test_linked_or_queued_meal_cannot_move_across_dates(self):
        self.bind()
        meal = self.meal("POST", None, self.dish())
        rec = meal["id"]
        move = self.dish(requestId="meal-move", date=NEXT, revision=meal["revision"])
        for stmt, args in (
            ("INSERT INTO diary_identity VALUES(?,?,?,?)", (UID, "meal", str(rec), "synthetic")),
            ("INSERT INTO diary_outbox VALUES(?,?,?,?)", (UID, "batch", DAY, "{}")),
            ("INSERT INTO diary_decision VALUES(?,?,?,?,?)", (UID, NEXT, "check", "{}", "queued")),
        ):
            self.db.execute("SAVEPOINT moving")
            self.db.execute(stmt, args)
            with self.assertRaises(meals.StaleMeal):
                self.meal("PUT", rec, move)
            self.db.execute("ROLLBACK TO moving")
            self.db.execute("RELEASE moving")
        self.meal("PUT", rec, move)
        self.assertEqual(self.store.records(self.db, UID, "meals")[0]["date"], NEXT)

    def test_legacy_local_add_merge_and_delete_work_without_overwrite(self):
        rid = self.old("POST", None, {"date": DAY, "weight": 63})["id"]
        self.assertEqual(rid, self.old("POST", None, {"date": DAY, "weight": 63, "steps": 0})["id"])
        with self.assertRaises(metrics.StaleMetric):
            self.old("POST", None, {"date": DAY, "steps": 20, "fatigue": 3})
        self.assertIsNone(self.row()["fatigue"])
        self.assertEqual(self.row()["steps"], 0)
        self.old("PUT", rid, {"weight": 62.8})
        self.assertEqual(self.row()["weight"], 62.8)
        for method, data in (("DELETE", {}), ("PUT", {"weight": 50})):
            with self.assertRaises(store.Missing):
                self.old(method, rid, data, uid=1)
        self.old("DELETE", rid, {})
        self.assertFalse(self.store.records(self.db, UID, "metrics"))

    def test_legacy_bare_ids_cannot_edit_or_delete_a_replacement(self):
        rid = self.old("POST", None, {"date": DAY, "weight": 60})["id"]
        self.db.execute("DELETE FROM body_metrics WHERE id=? AND user_id=?", (rid, UID))
        self.assertEqual(self.old("POST", None, {"date": NEXT, "weight": 65})["id"], rid)
        with self.assertRaises(metrics.StaleMetric):
            self.old("PUT", rid, {"weight": 70})
        with self.assertRaises(metrics.StaleMetric):
            self.old("DELETE", rid, {})
        self.assertEqual((self.row()["weight"], self.row()["date"]), (65, NEXT))

    def test_legacy_metrics_do_not_allow_future_readings(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            self.old("POST", None, {"date": tomorrow, "weight": 69})
        rid = self.old("POST", None, {"date": DAY, "weight": 63})["id"]
        with self.assertRaises(ValueError):
            self.old("PUT", rid, {"date": tomorrow})
        self.assertEqual(self.row()["date"], DAY)

    def test_meal_legacy_edits_preserve_date_and_cannot_follow_a_reused_id(self):
        plain = dict(name="午餐", items=[dict(foodId=1, grams=140)])
        mid = self.meal("POST", None, dict(plain, date=DAY))["id"]
        self.meal("PUT", mid, plain)
        self.assertEqual(self.store.records(self.db, UID, "meals")[0]["date"], DAY)
        self.db.execute("DELETE FROM meals WHERE user_id=? AND id=?", (UID, mid))
        self.assertEqual(self.meal("POST", None, dict(plain, date=NEXT))["id"], mid)
        with self.assertRaises(meals.StaleMeal):
            self.meal("DELETE", mid, {})
        with self.assertRaises(meals.StaleMeal):
            self.meal("PUT", mid, plain)
        row = self.store.records(self.db, UID, "meals")[0]
        self.meal("PUT", mid, dict(plain, requestId="fresh-edit", journalVersion=self.version(),
                                    revision=row["revision"]))
        self.assertEqual(self.store.records(self.db, UID, "meals")[0]["date"], NEXT)

    def test_receipts_before_first_grant_do_not_migrate_to_a_new_account(self):
        meal = self.dish()
        body = self.body()
        self.meal("POST", None, meal)
        self.metric("POST", None, body)
        self.bind()
        with self.assertRaises(meals.StaleMeal):
            meals.check_receipt(self.db, UID, dict(requestId=meal["requestId"], journalVersion=self.version()))
        with self.assertRaises(meals.StaleMeal):
            self.meal("POST", None, dict(meal, journalVersion=self.version()))
        with self.assertRaises(metrics.StaleMetric):
            self.metric("POST", None, dict(body, journalVersion=self.version()))
        with self.assertRaises(ValueError):
            self.meal("POST", None, {k: v for k, v in self.dish().items() if k != "requestId"})
        self.assertEqual(len(self.store.records(self.db, UID, "meals")), 1)

    def test_no_legacy_downgrade_for_managed_or_wearable_rows(self):
        data = self.body()
        data.pop("requestId")
        rec = self.metric("POST", None, data)["id"]
        device = self.old("POST", None, {"date": NEXT, "steps": 20})["id"]
        self.db.execute("INSERT INTO device_readings VALUES(?,?,?,?,?,?)",
                        (UID, device, "steps", "本地", NEXT, NEXT))
        for rid, selected in ((rec, DAY), (device, NEXT)):
            with self.assertRaises(metrics.StaleMetric):
                self.old("POST", None, {"date": selected, "weight": 70})
            with self.assertRaises(metrics.StaleMetric):
                self.old("PUT", rid, {"steps": 100})
            with self.assertRaises(metrics.StaleMetric):
                self.old("DELETE", rid, {})
        self.assertEqual(len(self.store.records(self.db, UID, "metrics")), 2)

    def test_versions_are_not_measurements_or_edit_metadata(self):
        self.bind()
        self.metric("POST", None, self.body())
        meal = self.meal("POST", None, self.dish())
        receipt = meals.check_receipt(self.db, UID, dict(requestId="local-create", journalVersion=self.version()))
        self.assertEqual(receipt["id"], meal["id"])
        rows = [self.store.records(self.db, UID, key) for key in ("metrics", "meals")]
        rows.append([r[0] for r in self.db.execute("SELECT fields FROM edits WHERE user_id=?", (UID,))])
        encoded = json.dumps(rows)
        for fragment in ("journalVersion", self.version(), "first-profile", "first-grant", "sample-local"):
            self.assertNotIn(fragment, encoded)

    def test_plan_creation_and_completion_retries_expire_with_authority(self):
        self.bind()
        common = dict(date=DAY, key="lunch", confirm=True)
        create = dict(common, action="add", items=[dict(foodId=1, grams=110)],
                      requestId=str(uuid4()), journalVersion=self.version())
        def apply(data):
            return meal_plans.change(self.store, self.db, UID, data)
        with self.assertRaises(ValueError):
            apply({k: v for k, v in create.items() if k != "journalVersion"})
        apply(create)
        token = meal_plans.display(self.db, UID)[0]["token"]
        eat = dict(common, token=token, action="eat")
        result = apply(eat)
        self.assertTrue(apply(create)["replayed"])
        self.assertEqual(apply(eat)["id"], result["id"])
        self.switch()
        for request in (create, dict(create, journalVersion=self.version()), eat):
            with self.assertRaises(ValueError):
                apply(request)
        self.assertEqual(len(self.store.records(self.db, UID, "meals")), 1)

    def test_http_day_confirmation_must_be_current_after_grant(self):
        # Invoke the same handler as the local desktop without binding a socket.
        tmp = self.enterContext(TemporaryDirectory())
        web_store = store.Store(Path(tmp) / "web.sqlite3")
        self.db = self.enterContext(closing(web_store.connect()))
        self.bind()
        self.meal("POST", None, self.dish())
        self.db.commit()

        def call(path, body=None, status=200):
            handler = Handler.__new__(Handler)
            handler.headers = {"Host": "localhost"}
            handler.command = "PUT" if body else "GET"
            handler.path = f"/api/{path}?mode=personal&date={DAY}"
            handler.store = web_store
            handler.data = lambda: body
            result = []
            handler.json_out = lambda code, reply, *args: result.append((code, reply))
            handler.run()
            self.assertEqual(result[0][0], status)
            return result[0][1]

        baseline = call("state")
        self.assertEqual(baseline["journalVersion"], self.version())
        self.assertNotIn("journalVersion", call("export"))
        first = call("energy")["items"][-1]
        self.assertFalse(first["completed"])
        save = dict(date=DAY, completed=True)
        call("nutrition-day", save, 409)
        call("nutrition-day", dict(save, dayRevision=first["revision"]))
        active = call("energy")["items"][-1]
        self.assertTrue(active["completed"])
        self.switch()
        self.db.commit()
        remove = dict(date=DAY, completed=False)
        call("nutrition-day", dict(remove, dayRevision=active["revision"]), 409)
        fresh = call("energy")["items"][-1]
        self.assertTrue(fresh["completed"])
        call("nutrition-day", dict(remove, dayRevision=fresh["revision"]))
        self.assertFalse(call("energy")["items"][-1]["completed"])
